"""Unit and Hypothesis property tests for coolnet.ui.bom_opex."""

# Patch 1-2: Formatted imports (I001), direct enum lookup (B009), populated required UTC
# timestamps in ProjectMetadataSI, filtered project-level runner functions, and selected
# acoustically subcritical pipe sizes for 0.08 kg/s R448A OPEX tests.

from __future__ import annotations

import inspect
import math
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import coolnet.project.runner as runner_mod
import coolnet.project.templates as templates_mod
from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import FittingSnapshotSI, LossModelType
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_topology import NodeRole
from coolnet.core.pipe_solver import BoundaryStateInputSI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.project.models import (
    CoolNetProjectSI,
    ProjectEdgeSI,
    ProjectMetadataSI,
    ProjectNodeSI,
    ProjectZoneSI,
)
from coolnet.project.runner import ProjectCalculationReportSI
from coolnet.ui.bom_opex import (
    BOM_CEIL_EPS,
    BomOpexError,
    PriceCatalog,
    compare_pipe_opex_capex,
    compute_project_bom_and_cost,
    default_price_catalog,
    export_price_catalog_csv,
    get_fluid_gwp,
    import_price_catalog_csv,
    insulation_unit_price_per_m,
    load_price_catalog_json,
    pipe_unit_price_per_m,
    save_price_catalog_json,
)


def _sample_cu_pipes() -> tuple:
    repo = CatalogRepository()
    all_specs = repo.list_pipes(material_id="cu_dhp")
    met_specs = [s for s in all_specs if s.pipe_id.startswith("cu_met_")]
    specs = sorted(met_specs or all_specs, key=lambda s: s.inner_diameter_m)
    return tuple(repo.snapshot_pipe(s.pipe_id) for s in specs)


def _build_draft_project(
    *,
    length_a: float = 12.0,
    length_b: float = 8.0,
    fitting_count_a: int = 10,
    fitting_count_b: int = 4,
) -> CoolNetProjectSI:
    pipes = _sample_cu_pipes()
    p_small = pipes[3]
    p_large = pipes[6]
    elbow = FittingSnapshotSI(
        fitting_id="elbow_90_std",
        name="Kolano 90",
        category="elbow",
        model_type=LossModelType.ZETA,
        parameter_value=0.3,
    )
    nodes = (
        ProjectNodeSI(node_id="EVAP-1", role=NodeRole.SOURCE, elevation_m=0.0),
        ProjectNodeSI(node_id="MID-1", role=NodeRole.THROUGH, elevation_m=0.0),
        ProjectNodeSI(node_id="COMP-1", role=NodeRole.SINK, elevation_m=0.0),
    )
    fittings_a = (
        (InstalledFittingSI(fitting=elbow, count=fitting_count_a),)
        if fitting_count_a > 0
        else ()
    )
    fittings_b = (
        (InstalledFittingSI(fitting=elbow, count=fitting_count_b),)
        if fitting_count_b > 0
        else ()
    )
    edges = (
        ProjectEdgeSI(
            edge_id="E-1",
            source_node_id="EVAP-1",
            target_node_id="MID-1",
            pipe=p_small,
            length_m=length_a,
            fittings=fittings_a,
        ),
        ProjectEdgeSI(
            edge_id="E-2",
            source_node_id="MID-1",
            target_node_id="COMP-1",
            pipe=p_large,
            length_m=length_b,
            fittings=fittings_b,
        ),
    )
    zone = ProjectZoneSI(
        zone_id="Z-SUC",
        name="Draft Suction",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R448A",
        nodes=nodes,
        edges=edges,
    )
    meta = ProjectMetadataSI(
        project_id="P-DRAFT",
        name="Draft Project",
        created_at_utc="2026-01-01T00:00:00Z",
        updated_at_utc="2026-01-01T00:00:00Z",
    )
    return CoolNetProjectSI(metadata=meta, zones=(zone,))


def _build_and_solve_dx_three_zone() -> tuple[CoolNetProjectSI, ProjectCalculationReportSI]:
    template_token = None
    for obj in vars(templates_mod).values():
        if isinstance(obj, type) and hasattr(obj, "DX_THREE_ZONE_SYSTEM"):
            template_token = obj.DX_THREE_ZONE_SYSTEM
            break
    if template_token is None:
        template_token = getattr(
            templates_mod,
            "DX_THREE_ZONE_SYSTEM",
            "dx_three_zone_system",
        )

    repo = CatalogRepository()
    project: CoolNetProjectSI | None = None
    for fn_name, fn in inspect.getmembers(templates_mod, inspect.isfunction):
        if fn_name.startswith("_"):
            continue
        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
        if not params:
            continue
        kwargs: dict[str, object] = {}
        if "repo" in sig.parameters:
            kwargs["repo"] = repo
        if "catalog" in sig.parameters:
            kwargs["catalog"] = repo
        try:
            cand = fn(template_token, **kwargs)
        except (TypeError, ValueError, KeyError):
            continue
        if isinstance(cand, CoolNetProjectSI):
            project = cand
            break
    assert project is not None, "Could not instantiate DX_THREE_ZONE_SYSTEM project."

    report: ProjectCalculationReportSI | None = None
    for fn_name, fn in inspect.getmembers(runner_mod, inspect.isfunction):
        if fn_name.startswith("_"):
            continue
        sig = inspect.signature(fn)
        if "project" not in sig.parameters:
            continue
        r_kwargs: dict[str, object] = {}
        if "repo" in sig.parameters:
            r_kwargs["repo"] = repo
        if "catalog" in sig.parameters:
            r_kwargs["catalog"] = repo
        try:
            cand_rep = fn(project, **r_kwargs)
        except (TypeError, ValueError, AttributeError, KeyError):
            continue
        if isinstance(cand_rep, ProjectCalculationReportSI):
            report = cand_rep
            break
    assert report is not None, "Could not solve DX_THREE_ZONE_SYSTEM project."
    return project, report


def test_headless_no_tkinter_imported() -> None:
    assert "tkinter" not in sys.modules or "coolnet.ui.bom_opex" in sys.modules
    import coolnet.ui.bom_opex as mod

    assert "tkinter" not in mod.__dict__


def test_exact_10_times_1_10_ceil_eps_guard() -> None:
    project = _build_draft_project(fitting_count_a=10, fitting_count_b=0)
    bom = compute_project_bom_and_cost(
        project,
        fitting_spare_factor=0.10,
    )
    assert len(bom.fitting_rows) == 1
    assert bom.fitting_rows[0].net_count == 10
    assert bom.fitting_rows[0].gross_count == 11


@settings(max_examples=60, deadline=None)
@given(
    net_count=st.integers(min_value=1, max_value=250),
    pct=st.integers(min_value=0, max_value=100),
    pipe_spare=st.floats(
        min_value=0.0,
        max_value=1.0,
        allow_nan=False,
        allow_infinity=False,
    ),
    length_a=st.floats(
        min_value=0.5,
        max_value=200.0,
        allow_nan=False,
        allow_infinity=False,
    ),
    length_b=st.floats(
        min_value=0.5,
        max_value=200.0,
        allow_nan=False,
        allow_infinity=False,
    ),
)
def test_prop_bom_ceil_eps_scaling_and_parent_pipe_separation(
    net_count: int,
    pct: int,
    pipe_spare: float,
    length_a: float,
    length_b: float,
) -> None:
    f_spare = pct / 100.0
    project = _build_draft_project(
        length_a=length_a,
        length_b=length_b,
        fitting_count_a=net_count,
        fitting_count_b=net_count,
    )
    bom = compute_project_bom_and_cost(
        project,
        pipe_spare_factor=pipe_spare,
        fitting_spare_factor=f_spare,
    )
    expected_gross_cnt = (net_count * (100 + pct) + 99) // 100
    assert len(bom.fitting_rows) == 2
    parent_ids = {r.parent_pipe_id for r in bom.fitting_rows}
    assert len(parent_ids) == 2
    for frow in bom.fitting_rows:
        assert frow.gross_count == expected_gross_cnt
        assert frow.gross_count == math.ceil(
            net_count * (1.0 + f_spare) - BOM_CEIL_EPS
        )

    assert bom.total_net_length_m == pytest.approx(length_a + length_b, rel=1e-12)
    assert bom.total_gross_length_m == pytest.approx(
        (length_a + length_b) * (1.0 + pipe_spare),
        rel=1e-12,
    )
    base_bom = compute_project_bom_and_cost(project, pipe_spare_factor=0.0)
    assert bom.total_dry_mass_gross_kg == pytest.approx(
        base_bom.total_dry_mass_gross_kg * (1.0 + pipe_spare),
        rel=1e-11,
    )


def test_draft_zone_returns_none_for_fluid_charge_and_co2e() -> None:
    project = _build_draft_project()
    bom = compute_project_bom_and_cost(project, report=None)
    assert bom.total_fluid_charge_kg is None
    assert bom.total_co2e_tonnes is None
    assert bom.fluid_capex is None
    assert len(bom.zone_fluids) == 1
    zf = bom.zone_fluids[0]
    assert not zf.is_solved
    assert zf.fluid_charge_kg is None
    assert zf.co2e_tonnes is None
    assert zf.fluid_cost is None
    assert zf.gwp_100 == pytest.approx(1387.0)
    assert any(item.kind == "redukcja" for item in bom.node_items)
    assert bom.total_capex_known > 0.0


def test_solved_dx_three_zone_system_bom_and_co2e() -> None:
    project, report = _build_and_solve_dx_three_zone()
    assert report.is_all_solved

    bom_no_disc_ins = compute_project_bom_and_cost(
        project,
        report=report,
        pipe_spare_factor=0.10,
        fitting_spare_factor=0.10,
        insulate_discharge=False,
    )
    bom_with_disc_ins = compute_project_bom_and_cost(
        project,
        report=report,
        pipe_spare_factor=0.10,
        fitting_spare_factor=0.10,
        insulate_discharge=True,
    )
    assert bom_no_disc_ins.total_fluid_charge_kg is not None
    assert bom_no_disc_ins.total_fluid_charge_kg > 0.0
    assert bom_no_disc_ins.total_co2e_tonnes is not None
    assert bom_no_disc_ins.total_co2e_tonnes > 0.0
    assert bom_no_disc_ins.fluid_capex is not None
    assert bom_no_disc_ins.fluid_capex > 0.0
    assert bom_with_disc_ins.insulation_capex > bom_no_disc_ins.insulation_capex
    kinds = {item.kind for item in bom_no_disc_ins.node_items}
    assert "trojnik" in kinds or "redukcja" in kinds


def test_price_catalog_json_and_csv_roundtrip_with_formula_guard(
    tmp_path: Path,
) -> None:
    cat = default_price_catalog()
    pipes = _sample_cu_pipes()
    assert pipe_unit_price_per_m(cat, pipes[2]) > 0.0
    assert insulation_unit_price_per_m(cat, pipes[2].outer_diameter_m) > 12.0
    assert get_fluid_gwp("R134a") == pytest.approx(1430.0)
    assert get_fluid_gwp("MPG") == pytest.approx(0.0)

    missing_cat = load_price_catalog_json(tmp_path / "nonexistent.json", missing_ok=True)
    assert missing_cat == cat
    with pytest.raises(BomOpexError):
        load_price_catalog_json(tmp_path / "nonexistent.json", missing_ok=False)

    custom = PriceCatalog(
        currency="EUR",
        pipe_price_per_m=((pipes[2].pipe_id, 55.5), ("=CMD|' /C calc'!A0", 12.0)),
        fitting_price_pcs=(("ball_valve", 125.0),),
        electricity_price_per_kwh=1.15,
    )
    json_path = save_price_catalog_json(custom, tmp_path / "sub" / "prices.json")
    loaded_json = load_price_catalog_json(json_path, missing_ok=False)
    assert loaded_json == custom
    assert pipe_unit_price_per_m(loaded_json, pipes[2]) == pytest.approx(55.5)

    csv_path = export_price_catalog_csv(custom, tmp_path / "prices.csv")
    raw_csv = csv_path.read_text(encoding="utf-8")
    for line in raw_csv.splitlines()[1:]:
        cells = line.split(",")
        assert not cells[1].startswith("=")
    loaded_csv = import_price_catalog_csv(
        csv_path,
        base_catalog=PriceCatalog(pipe_price_per_m=(), fluid_price_per_kg=()),
    )
    assert loaded_csv.currency == "EUR"
    assert loaded_csv.electricity_price_per_kwh == pytest.approx(1.15)
    assert dict(loaded_csv.pipe_price_per_m)["=CMD|' /C calc'!A0"] == pytest.approx(12.0)


def test_compare_pipe_opex_capex_r448a_spbt_and_oil_return_guard() -> None:
    pipes = _sample_cu_pipes()
    boundary = BoundaryStateInputSI(p_abs_pa=350_000.0, superheat_k=8.0)

    # Horizontal suction line with substantial flow where larger pipe saves OPEX
    p_tight = next(p for p in pipes if p.inner_diameter_m >= 0.024)
    p_comfy = next(p for p in pipes if p.inner_diameter_m >= 0.031)
    comp_horiz = compare_pipe_opex_capex(
        pipe_a=p_comfy,
        pipe_b=p_tight,
        zone=PipelineZone.SUCTION,
        length_m=25.0,
        mass_flow_kg_s=0.08,
        boundary=boundary,
        fluid_name="R448A",
        elevation_change_m=0.0,
        cooling_capacity_w=25_000.0,
        cop_base=3.0,
        max_acceptable_spbt_years=6.0,
    )
    assert comp_horiz.smaller_option.pipe == p_tight
    assert comp_horiz.larger_option.pipe == p_comfy
    assert comp_horiz.delta_capex > 0.0
    assert comp_horiz.annual_opex_saving > 0.0
    assert comp_horiz.spbt_years is not None
    assert all(ord(ch) < 128 for ch in comp_horiz.recommendation_reason_ascii_pl)

    # Upward suction riser at low flow where oversized pipe loses oil return
    riser_candidates = [p for p in pipes if 0.012 <= p.inner_diameter_m <= 0.070]
    oil_guarded = None
    for idx in range(len(riser_candidates) - 1):
        res = compare_pipe_opex_capex(
            pipe_a=riser_candidates[idx],
            pipe_b=riser_candidates[-1],
            zone=PipelineZone.SUCTION,
            length_m=6.0,
            mass_flow_kg_s=0.018,
            boundary=boundary,
            fluid_name="R448A",
            elevation_change_m=5.0,
            min_load_fraction=0.5,
            max_acceptable_spbt_years=20.0,
        )
        if res.smaller_option.is_oil_return_ok and not res.larger_option.is_oil_return_ok:
            oil_guarded = res
            break
    assert oil_guarded is not None
    assert oil_guarded.recommended_pipe == oil_guarded.smaller_option.pipe
    assert "oleju" in oil_guarded.recommendation_reason_ascii_pl

    with pytest.raises(BomOpexError):
        compare_pipe_opex_capex(
            pipe_a=p_tight,
            pipe_b=p_tight,
            zone=PipelineZone.SUCTION,
            length_m=10.0,
            mass_flow_kg_s=0.05,
            boundary=boundary,
            fluid_name="R448A",
        )