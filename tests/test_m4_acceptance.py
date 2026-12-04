"""Przekrojowe testy akceptacyjne End-to-End dla Etapu M4 (pakiet coolnet.project + CLI)."""

from __future__ import annotations

import copy
import io
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import coolnet.project as project_pkg
from coolnet.catalog.factory_data import MAT_CU_DHP
from coolnet.catalog.models import CatalogError
from coolnet.catalog.repository import CatalogRepository
from coolnet.cli import (
    EXIT_DOMAIN_ERROR,
    EXIT_OK,
    format_project_report,
    project_report_to_display_dict,
    run_cli,
)
from coolnet.core.network_balance import LeafFlowBoundarySI
from coolnet.core.network_solver import LeafThermalBoundarySI, ThermalBoundarySpecSI
from coolnet.core.network_topology import NodeRole
from coolnet.project import (
    CircuitEvaporatorLinkSI,
    CoolNetProjectSI,
    DisplayPreferencesSI,
    ProjectEdgeSI,
    ProjectHistoryManager,
    ProjectNodeSI,
    ProjectTemplateId,
    ZoneRunStatus,
    create_project_from_template_si,
    evaluate_project_si,
    has_autosave_file,
    load_autosave_file,
    load_project_file,
    project_from_dict,
    project_from_json,
    project_to_dict,
    project_to_json,
    remove_zone_node,
    replace_project_zone,
    save_autosave_file,
    save_project_file,
    upsert_project_circuit,
    upsert_zone_edge,
    upsert_zone_node,
)

_SHARED_REPO = CatalogRepository()
_BASE_SUCTION_PROJECT = create_project_from_template_si(
    ProjectTemplateId.DX_SUCTION_BRANCHED,
    project_id="proj-hyp-suction",
    now_utc="2026-03-01T12:00:00Z",
    repo=_SHARED_REPO,
)
_BASE_SUCTION_REPORT = evaluate_project_si(_BASE_SUCTION_PROJECT)


def test_project_package_lazy_exports_without_coolprop() -> None:
    """Weryfikacja re-eksportu __all__ w coolnet.project bez wciagania CoolProp."""
    expected_symbols = (
        "CoolNetProjectSI",
        "DisplayPreferencesSI",
        "ProjectHistoryManager",
        "ProjectTemplateId",
        "create_project_from_template_si",
        "evaluate_project_si",
        "load_project_file",
        "save_project_file",
    )
    for name in expected_symbols:
        assert name in project_pkg.__all__
        assert hasattr(project_pkg, name)

    repo_root = Path(__file__).resolve().parents[1]
    src_dir = str(repo_root / "src")
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing}" if existing else src_dir

    code_snippet = (
        "import sys; "
        "from coolnet.project import CoolNetProjectSI, ProjectHistoryManager; "
        "assert 'CoolProp' not in sys.modules"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code_snippet],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"CoolProp zaladowany przy imporcie modeli: {proc.stderr}"


@pytest.mark.parametrize(
    ("template_id", "expected_zones"),
    [
        (ProjectTemplateId.EMPTY, 0),
        (ProjectTemplateId.DX_SUCTION_BRANCHED, 1),
        (ProjectTemplateId.DX_LIQUID_BRANCHED, 1),
        (ProjectTemplateId.DX_THREE_ZONE_SYSTEM, 3),
        (ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED, 1),
    ],
)
def test_scenario_a_all_five_factory_templates_solve_in_m3(
    template_id: ProjectTemplateId,
    expected_zones: int,
) -> None:
    """Scenariusz A: kazdy z 5 szablonow fabrycznych rozwiazuje sie czysto w M3."""
    project = create_project_from_template_si(template_id, repo=_SHARED_REPO)
    report = evaluate_project_si(project)

    assert report.is_all_solved is True
    assert report.failed_count == 0
    assert report.not_ready_count == 0
    assert report.solved_count == expected_zones

    for zr in report.zone_reports:
        assert zr.status == ZoneRunStatus.SOLVED
        assert zr.solution is not None
        assert zr.diagnostics is not None
        assert zr.diagnostics.total_fluid_charge_kg > 0.0
        assert zr.diagnostics.total_internal_volume_m3 > 0.0
        assert zr.diagnostics.critical_path.total_length_m > 0.0
        assert zr.diagnostics.critical_path.delta_p_friction_pa > 0.0
        for edge_res in zr.solution.edges:
            assert edge_res.delta_p_friction_pa > 0.0


def test_scenario_b_full_project_lifecycle_history_autosave_and_roundtrip(
    tmp_path: Path,
) -> None:
    """Scenariusz B: Szablon -> Transakcja/Undo/Redo -> Autozapis -> Zapis -> Odczyt."""
    initial = create_project_from_template_si(
        ProjectTemplateId.DX_THREE_ZONE_SYSTEM,
        project_id="proj-lifecycle-m4",
        now_utc="2026-03-01T08:00:00Z",
        repo=_SHARED_REPO,
    )
    baseline_report = evaluate_project_si(initial)
    assert baseline_report.is_all_solved is True

    history = ProjectHistoryManager(initial)
    assert history.is_dirty is False

    with history.transaction("Przebudowa galezi parownika EVAP-2 na EVAP-3"):
        suction = history.current.get_zone("Z-SUCTION")
        old_pipe = suction.get_edge("E-S2").pipe
        pruned = remove_zone_node(suction, "EVAP-2")
        history.commit_state(
            replace_project_zone(
                history.current, pruned, now_utc="2026-03-01T08:05:00Z"
            ),
            "Kaskadowe usuniecie EVAP-2",
        )

        with_node = upsert_zone_node(
            pruned,
            ProjectNodeSI(node_id="EVAP-3", role=NodeRole.SOURCE, elevation_m=0.5),
        )
        with_edge = upsert_zone_edge(
            with_node,
            ProjectEdgeSI(
                edge_id="E-S3",
                source_node_id="EVAP-3",
                target_node_id="TEE-1",
                pipe=old_pipe,
                length_m=9.5,
            ),
        )
        updated_calc = replace(
            with_edge.calculation,
            leaf_flows=(
                *with_edge.calculation.leaf_flows,
                LeafFlowBoundarySI("EVAP-3", 0.040, 0.5),
            ),
            leaf_thermal_specs=(
                *with_edge.calculation.leaf_thermal_specs,
                LeafThermalBoundarySI("EVAP-3", ThermalBoundarySpecSI(superheat_k=7.5)),
            ),
        )
        rebuilt_zone = replace(with_edge, calculation=updated_calc)
        history.commit_state(
            replace_project_zone(
                history.current, rebuilt_zone, now_utc="2026-03-01T08:06:00Z"
            ),
            "Dodanie nowej galezi EVAP-3",
        )
        updated_circuit = replace(
            history.current.get_circuit("CIRC-DX-1"),
            evaporator_links=(
                CircuitEvaporatorLinkSI("EVAP-1", "TXV-1", "EVAP-1"),
                CircuitEvaporatorLinkSI("EVAP-2", "TXV-2", "EVAP-3"),
            ),
        )
        history.commit_state(
            upsert_project_circuit(
                history.current, updated_circuit, now_utc="2026-03-01T08:07:00Z"
            ),
            "Aktualizacja powiazania parownika EVAP-2 -> EVAP-3",
        )

    assert len(history.undo_entries) == 1
    assert history.is_dirty is True
    edited_project = history.current
    edited_report = evaluate_project_si(edited_project)
    assert edited_report.is_all_solved is True
    assert edited_report != baseline_report

    # Undo przywraca identyczne wyniki solvera i czysty stan zapisu
    undone_project = history.undo()
    assert history.is_dirty is False
    assert evaluate_project_si(undone_project) == baseline_report

    # Redo przywraca zmodyfikowany stan projektu
    redone_project = history.redo()
    assert history.is_dirty is True
    assert evaluate_project_si(redone_project) == edited_report

    # Autozapis nie kasuje flagi is_dirty i pozwala odzyskac projekt
    project_path = tmp_path / "lifecycle.coolnet.json"
    save_autosave_file(redone_project, project_path)
    assert has_autosave_file(project_path) is True
    assert history.is_dirty is True
    recovered = load_autosave_file(project_path)
    assert recovered == redone_project

    # Zapis glowny czysci autozapis, a mark_saved zeruje is_dirty
    save_project_file(redone_project, project_path)
    history.mark_saved()
    assert has_autosave_file(project_path) is False
    assert history.is_dirty is False

    # Odczyt z dysku daje identyczne co do bita wyniki evaluate_project_si
    reloaded = load_project_file(project_path)
    reloaded_report = evaluate_project_si(reloaded)
    assert reloaded_report == edited_report


def test_scenario_c_self_contained_project_survives_user_pipe_deletion(
    tmp_path: Path,
) -> None:
    """Scenariusz C (Zelazna Zasada nr 3): zamrozony PipeSnapshotSI uniezaleznia plik."""
    repo = CatalogRepository()
    base_cu = repo.list_pipes(material_id=MAT_CU_DHP)[0]
    custom_spec = repo.clone_pipe_to_user(
        base_cu.pipe_id,
        "user_cu_custom_24x1_2",
        label="Custom Cu 24 x 1.2 mm",
        outer_diameter_m=0.024,
        wall_thickness_m=0.0012,
    )
    custom_snapshot = repo.snapshot_pipe(custom_spec.pipe_id)

    project = create_project_from_template_si(
        ProjectTemplateId.DX_SUCTION_BRANCHED,
        repo=repo,
    )
    zone = project.get_zone("Z-SUCTION")
    edge_s1 = replace(zone.get_edge("E-S1"), pipe=custom_snapshot)
    updated_zone = upsert_zone_edge(zone, edge_s1)
    custom_project = replace_project_zone(project, updated_zone)

    report_before = evaluate_project_si(custom_project)
    assert report_before.is_all_solved is True

    file_path = tmp_path / "self_contained.coolnet.json"
    save_project_file(custom_project, file_path)

    # Usuniecie rury uzytkownika z repozytorium katalogowego
    repo.delete_pipe(custom_spec.pipe_id)
    with pytest.raises(CatalogError):
        repo.get_pipe(custom_spec.pipe_id)

    # Wczytany projekt liczy sie identycznie dzieki zamrozonemu PipeSnapshotSI
    reloaded = load_project_file(file_path)
    assert reloaded.get_zone("Z-SUCTION").get_edge("E-S1").pipe == custom_snapshot
    report_after = evaluate_project_si(reloaded)
    assert report_after == report_before


def test_scenario_d_v0_migration_and_cli_network_plus_single_pipe(
    tmp_path: Path,
) -> None:
    """Scenariusz D: migracja v0->v1 do pelnego M3 oraz tryby CLI sieci i odcinka."""
    v1_proj = create_project_from_template_si(
        ProjectTemplateId.DX_SUCTION_BRANCHED,
        repo=_SHARED_REPO,
    )
    v1_report = evaluate_project_si(v1_proj)

    v0_dict = copy.deepcopy(project_to_dict(v1_proj))
    v0_dict["schema_version"] = 0
    del v0_dict["preferences"]
    for z_dict in v0_dict["zones"]:
        for n_dict in z_dict["nodes"]:
            del n_dict["canvas_pos"]
        for e_dict in z_dict["edges"]:
            del e_dict["waypoints"]

    migrated_proj = project_from_dict(v0_dict)
    migrated_report = evaluate_project_si(migrated_proj)
    assert migrated_report.is_all_solved is True
    assert migrated_report == v1_report

    # 1. CLI --list-templates
    out_list = io.StringIO()
    assert run_cli(["--list-templates"], stdout=out_list) == EXIT_OK
    for tpl in ProjectTemplateId:
        assert tpl.value in out_list.getvalue()

    # 2. CLI --init-template dx_three_zone_system --project-out ...
    proj_path = tmp_path / "three_zone_cli.coolnet.json"
    out_init = io.StringIO()
    assert (
        run_cli(
            [
                "--init-template",
                ProjectTemplateId.DX_THREE_ZONE_SYSTEM.value,
                "--project-out",
                str(proj_path),
            ],
            stdout=out_init,
        )
        == EXIT_OK
    )
    assert proj_path.is_file()

    # 3. CLI --project (raport tabelaryczny oraz --json)
    out_table = io.StringIO()
    assert run_cli(["--project", str(proj_path)], stdout=out_table) == EXIT_OK
    table_text = out_table.getvalue()
    assert "=== RAPORT PROJEKTU SIECIOWEGO (CoolNet-Py) ===" in table_text
    assert "Z-SUCTION" in table_text
    assert "Z-DISCHARGE" in table_text
    assert "Z-LIQUID" in table_text

    out_json = io.StringIO()
    assert run_cli(["--project", str(proj_path), "--json"], stdout=out_json) == EXIT_OK
    json_payload = json.loads(out_json.getvalue())
    assert json_payload["solved_count"] == 3
    assert json_payload["failed_count"] == 0
    assert len(json_payload["zones"]) == 3

    # 4. CLI dla uszkodzonego pliku projektu -> EXIT_DOMAIN_ERROR bez Tracebacku
    corrupted_path = tmp_path / "corrupted.coolnet.json"
    corrupted_path.write_text("{broken_json: true", encoding="utf-8")
    err_corrupt = io.StringIO()
    assert (
        run_cli(["--project", str(corrupted_path)], stdout=io.StringIO(), stderr=err_corrupt)
        == EXIT_DOMAIN_ERROR
    )
    assert err_corrupt.getvalue().strip() != ""
    assert "Traceback" not in err_corrupt.getvalue()

    # 5. Stary tryb pojedynczej rury dziala nienaruszony obok trybu projektu
    cu_pipe_id = _SHARED_REPO.list_pipes(material_id=MAT_CU_DHP)[4].pipe_id
    out_single = io.StringIO()
    err_single = io.StringIO()
    code_single = run_cli(
        [
            "calc",
            "--pipe",
            cu_pipe_id,
            "--fluid",
            "R134a",
            "--p-in",
            "11.0",
            "--subcooling",
            "6.0",
            "--length",
            "10.0",
            "--flow",
            "360.0",
        ],
        stdout=out_single,
        stderr=err_single,
    )
    assert code_single == EXIT_OK
    assert err_single.getvalue() == ""
    assert "=== RAPORT HYDRAULICZNY ODCINKA (CoolNet-Py) ===" in out_single.getvalue()


@settings(max_examples=20, deadline=None)
@given(
    p_atm_pa=st.floats(
        min_value=70_000.0,
        max_value=108_000.0,
        allow_nan=False,
        allow_infinity=False,
    ),
    pressure_unit=st.sampled_from(["bar(a)", "bar(g)"]),
    pressure_drop_unit=st.sampled_from(["kPa", "Pa", "bar"]),
    temperature_unit=st.sampled_from(["\u00b0C", "K"]),
    length_unit=st.sampled_from(["m", "mm"]),
    mass_flow_unit=st.sampled_from(["kg/h", "kg/s"]),
)
def test_scenario_e_hypothesis_preferences_si_invariance_and_gauge_conversion(
    p_atm_pa: float,
    pressure_unit: str,
    pressure_drop_unit: str,
    temperature_unit: str,
    length_unit: str,
    mass_flow_unit: str,
) -> None:
    """Scenariusz E: niezmiennosc wynikow SI i dokladnosc bar(a) vs bar(g) po round-trip."""
    prefs_selected = DisplayPreferencesSI(
        p_atm_pa=p_atm_pa,
        pressure_unit=pressure_unit,
        pressure_drop_unit=pressure_drop_unit,
        temperature_unit=temperature_unit,
        temp_delta_unit="K",
        length_unit=length_unit,
        diameter_unit="mm",
        mass_flow_unit=mass_flow_unit,
        power_unit="kW",
    )
    edited = replace(_BASE_SUCTION_PROJECT, preferences=prefs_selected)
    reloaded: CoolNetProjectSI = project_from_json(project_to_json(edited))
    assert reloaded.preferences == prefs_selected

    report_si = evaluate_project_si(reloaded)
    assert report_si == _BASE_SUCTION_REPORT

    disp_selected = project_report_to_display_dict(reloaded, report_si)
    text_report = format_project_report(disp_selected)
    assert pressure_unit in text_report

    prefs_abs = replace(prefs_selected, pressure_unit="bar(a)")
    prefs_gauge = replace(prefs_selected, pressure_unit="bar(g)")
    disp_abs = project_report_to_display_dict(
        replace(reloaded, preferences=prefs_abs), report_si
    )
    disp_gauge = project_report_to_display_dict(
        replace(reloaded, preferences=prefs_gauge), report_si
    )

    solved_nodes_si = report_si.zone_reports[0].solution
    assert solved_nodes_si is not None
    nodes_abs = disp_abs["zones"][0]["nodes"]
    nodes_gauge = disp_gauge["zones"][0]["nodes"]

    offset_bar = p_atm_pa / 1e5
    for n_si, n_abs, n_gauge in zip(
        solved_nodes_si.nodes, nodes_abs, nodes_gauge, strict=True
    ):
        assert n_abs["pressure"] == pytest.approx(n_si.p_abs_pa / 1e5, rel=1e-12, abs=1e-12)
        assert n_gauge["pressure"] == pytest.approx(
            (n_si.p_abs_pa - p_atm_pa) / 1e5, rel=1e-12, abs=1e-12
        )
        assert (n_abs["pressure"] - n_gauge["pressure"]) == pytest.approx(
            offset_bar, rel=1e-12, abs=1e-12
        )