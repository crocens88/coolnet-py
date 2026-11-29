from __future__ import annotations

# [M4.6] Extended test_cli imports with json, Path, project_report_to_display_dict,
# format_project_report, and coolnet.project helpers to verify the new network CLI
# modes while keeping every single-pipe CLI regression test untouched.
import io
import json
from pathlib import Path

import pytest

# [FIX] Ruff reported I001 due to unsorted coolnet.* imports and F401 for the unused
# save_project_file symbol in tests/test_cli.py. All local package imports are now
# grouped in one unbroken alphabetical block and the unused symbol has been removed.
# Existing single-pipe and project CLI test assertions remain completely unchanged.
from coolnet.catalog.factory_data import MAT_CU_DHP, MAT_PPR
from coolnet.catalog.repository import CatalogRepository
from coolnet.cli import (
    EXIT_DOMAIN_ERROR,
    EXIT_OK,
    format_project_report,
    format_run_report,
    parse_fitting_token,
    project_report_to_display_dict,
    run_cli,
    run_result_to_display_dict,
)
from coolnet.core.network_topology import NodeRole
from coolnet.core.pipe_solver import (
    BoundaryStateInputSI,
    PipeSegmentRunInputSI,
    solve_pipe_segment_si,
)
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.project import (
    ProjectNodeSI,
    ProjectZoneSI,
    add_project_zone,
    create_project_from_template_si,
    evaluate_project_si,
)


def _pick_pipe_id(material_id: str, d_min_m: float, d_max_m: float) -> str:
    repo = CatalogRepository()
    pipes = [
        p
        for p in repo.list_pipes(material_id=material_id)
        if d_min_m <= p.inner_diameter_m <= d_max_m
    ]
    assert pipes
    return pipes[0].pipe_id


def test_cli_pipes_and_fittings_listing() -> None:
    out_pipes = io.StringIO()
    err_pipes = io.StringIO()
    code_p = run_cli(["pipes", "--material", MAT_CU_DHP], stdout=out_pipes, stderr=err_pipes)
    assert code_p == EXIT_OK
    assert err_pipes.getvalue() == ""
    assert MAT_CU_DHP in out_pipes.getvalue()

    out_fit = io.StringIO()
    err_fit = io.StringIO()
    code_f = run_cli(["fittings"], stdout=out_fit, stderr=err_fit)
    assert code_f == EXIT_OK
    assert err_fit.getvalue() == ""
    assert len(out_fit.getvalue().strip().splitlines()) >= 1


def test_parse_fitting_token_valid_and_invalid() -> None:
    assert parse_fitting_token("elbow_90_lr") == ("elbow_90_lr", 1)
    assert parse_fitting_token("valve_ball:2") == ("valve_ball", 2)

    for bad in ("", "   ", "bad:0", "bad:-3", "bad:abc", "a:b:c", ":2"):
        with pytest.raises(ValueError):
            parse_fitting_token(bad)


def test_cli_calc_r134a_forward_and_mpg() -> None:
    cu_id = _pick_pipe_id(MAT_CU_DHP, 0.015, 0.030)
    fit_id = CatalogRepository().list_fittings()[0].fitting_id

    out_r = io.StringIO()
    err_r = io.StringIO()
    code_r = run_cli(
        [
            "calc",
            "--pipe", cu_id,
            "--fluid", "R134a",
            "--p-in", "12.0",
            "--subcooling", "8.0",
            "--length", "15.0",
            "--flow", "540.0",
            "--fitting", f"{fit_id}:2",
        ],
        stdout=out_r,
        stderr=err_r,
    )
    assert code_r == EXIT_OK
    assert err_r.getvalue() == ""
    report_r = out_r.getvalue()
    assert "R134a" in report_r
    assert "TOT=" in report_r
    assert "segmenty=1" in report_r

    ppr_id = _pick_pipe_id(MAT_PPR, 0.015, 0.040)
    out_g = io.StringIO()
    err_g = io.StringIO()
    code_g = run_cli(
        [
            "calc",
            "--pipe", ppr_id,
            "--secondary", "MPG",
            "--glycol-mass-frac", "35",
            "--p-in", "3.0",
            "--t-in", "5.0",
            "--length", "20.0",
            "--flow", "1080.0",
        ],
        stdout=out_g,
        stderr=err_g,
    )
    assert code_g == EXIT_OK
    assert err_g.getvalue() == ""
    assert "MPG (35.0%)" in out_g.getvalue()


def test_cli_domain_errors_without_traceback() -> None:
    cu_id = _pick_pipe_id(MAT_CU_DHP, 0.015, 0.030)
    small_cu_id = _pick_pipe_id(MAT_CU_DHP, 0.004, 0.012)

    cases = [
        # ChemicalIncompatibilityError: miedź + R717
        [
            "calc", "--pipe", cu_id, "--fluid", "R717", "--p-in", "8.0",
            "--superheat", "10.0", "--length", "10.0", "--flow", "360.0",
        ],
        # Nieznany czynnik
        [
            "calc", "--pipe", cu_id, "--fluid", "NOT_A_FLUID_XYZ", "--p-in", "8.0",
            "--t-in", "20.0", "--length", "10.0", "--flow", "360.0",
        ],
        # Zła jednostka ciśnienia
        [
            "calc", "--pipe", cu_id, "--fluid", "R134a", "--p-in", "8.0",
            "--p-unit", "psi_invalid", "--t-in", "20.0", "--length", "10.0", "--flow", "360.0",
        ],
        # AcousticChokingError: Ma > 0.8 w zbyt ciasnej rurze gazowej
        [
            "calc", "--pipe", small_cu_id, "--fluid", "R410A", "--p-in", "8.0",
            "--superheat", "10.0", "--length", "5.0", "--flow", "1800.0",
        ],
    ]

    for argv in cases:
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(argv, stdout=out, stderr=err)
        assert code == EXIT_DOMAIN_ERROR
        assert err.getvalue().strip() != ""
        assert "Traceback" not in err.getvalue()


def test_display_dict_and_format_run_report() -> None:
    repo = CatalogRepository()
    pipe_id = _pick_pipe_id(MAT_CU_DHP, 0.015, 0.030)
    pipe_snap = repo.snapshot_pipe(pipe_id)
    res = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_snap,
            length_m=10.0,
            mass_flow_kg_s=0.1,
            boundary=BoundaryStateInputSI(p_abs_pa=1_200_000.0, subcooling_k=8.0),
            fluid_name="R134a",
        )
    )
    payload = run_result_to_display_dict(
        res,
        pipe_id=pipe_snap.pipe_id,
        pipe_label=pipe_snap.label,
        inner_diameter_m=pipe_snap.inner_diameter_m,
        length_m=10.0,
        elevation_change_m=0.0,
        p_unit="bar(a)",
        dp_unit="kPa",
        t_unit="°C",
        flow_unit="kg/h",
    )
    assert payload["p_in"] == pytest.approx(12.0)
    assert payload["mass_flow"] == pytest.approx(360.0)
    assert payload["delta_p_tot"] == pytest.approx(res.delta_p_tot_pa / 1000.0)

    report = format_run_report(payload)
    assert pipe_snap.pipe_id in report
    assert "R134a" in report
    assert "bar(a)" in report
    assert "kPa" in report


def test_cli_project_templates_init_and_eval(tmp_path: Path) -> None:
    out_tpl = io.StringIO()
    err_tpl = io.StringIO()
    assert run_cli(["--list-templates"], stdout=out_tpl, stderr=err_tpl) == EXIT_OK
    assert err_tpl.getvalue() == ""
    assert "dx_three_zone_system" in out_tpl.getvalue()

    proj_file = tmp_path / "demo.coolnet.json"
    out_init = io.StringIO()
    err_init = io.StringIO()
    code_init = run_cli(
        [
            "--init-template",
            "dx_suction_branched",
            "--project-out",
            str(proj_file),
        ],
        stdout=out_init,
        stderr=err_init,
    )
    assert code_init == EXIT_OK
    assert proj_file.is_file()

    out_eval = io.StringIO()
    err_eval = io.StringIO()
    code_eval = run_cli(["--project", str(proj_file)], stdout=out_eval, stderr=err_eval)
    assert code_eval == EXIT_OK
    assert "RAPORT PROJEKTU SIECIOWEGO" in out_eval.getvalue()
    assert "Z-SUCTION" in out_eval.getvalue()
    assert "Sciezka krytyczna:" in out_eval.getvalue()

    out_json = io.StringIO()
    code_json = run_cli(["--project", str(proj_file), "--json"], stdout=out_json)
    assert code_json == EXIT_OK
    parsed = json.loads(out_json.getvalue())
    assert parsed["solved_count"] == 1
    assert parsed["failed_count"] == 0

    # Niepoprawny szablon oraz brakujacy plik projektu zwracaja EXIT_DOMAIN_ERROR
    err_bad_tpl = io.StringIO()
    assert (
        run_cli(
            ["--init-template", "unknown_tpl", "--project-out", str(tmp_path / "x.json")],
            stdout=io.StringIO(),
            stderr=err_bad_tpl,
        )
        == EXIT_DOMAIN_ERROR
    )
    assert "Traceback" not in err_bad_tpl.getvalue()

    err_missing = io.StringIO()
    assert (
        run_cli(
            ["--project", str(tmp_path / "missing.coolnet.json")],
            stdout=io.StringIO(),
            stderr=err_missing,
        )
        == EXIT_DOMAIN_ERROR
    )
    assert "Traceback" not in err_missing.getvalue()


def test_project_report_display_with_not_ready_zone() -> None:
    base = create_project_from_template_si("dx_liquid_branched")
    draft_zone = ProjectZoneSI(
        zone_id="Z-DRAFT",
        name="Incomplete Draft",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R134a",
        nodes=(ProjectNodeSI(node_id="N1", role=NodeRole.SOURCE),),
    )
    mixed = add_project_zone(base, draft_zone)
    rep = evaluate_project_si(mixed)
    assert rep.solved_count == 1
    assert rep.not_ready_count == 1

    disp = project_report_to_display_dict(mixed, rep)
    text = format_project_report(disp)
    assert "NOT_READY=1" in text
    assert "Z-DRAFT" in text
    assert "missing_nodes" in text
    save_path_check = disp["zones"][0]["critical_path"]
    assert save_path_check is not None


def test_cli_gui_subcommand_parses_and_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    import coolnet.ui.main_window as mw

    calls: list[tuple[str | None, str | None]] = []

    def fake_launch(*, project_path=None, template_id=None) -> None:
        calls.append((project_path, template_id))

    monkeypatch.setattr(mw, "launch_main_window", fake_launch)

    out = io.StringIO()
    err = io.StringIO()
    code = run_cli(
        ["gui", "--template", "dx_suction_branched"],
        stdout=out,
        stderr=err,
    )
    assert code == EXIT_OK
    assert err.getvalue() == ""
    assert calls == [(None, "dx_suction_branched")]

    code2 = run_cli(
        ["gui", "--project", "demo.coolnet.json"],
        stdout=out,
        stderr=err,
    )
    assert code2 == EXIT_OK
    assert calls[-1] == ("demo.coolnet.json", None)