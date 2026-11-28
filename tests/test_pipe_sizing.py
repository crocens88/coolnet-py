from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.models import ChemicalIncompatibilityError, PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.pipe_sizing import (
    DOUBLE_RISER_DP_TOL_PA,
    PipeSizingError,
    PipeSizingInputSI,
    SizingStatus,
    select_pipe_from_series_si,
    solve_parallel_riser_split_si,
)
from coolnet.core.pipe_solver import BoundaryStateInputSI, SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone


def _load_pipe_series(material_id: str) -> tuple[PipeSnapshotSI, ...]:
    repo = CatalogRepository()
    specs = tuple(repo.list_pipes(material_id=material_id))
    assert specs, f"No pipes found for material '{material_id}'."

    for method_name in (
        "get_pipe_snapshot",
        "pipe_snapshot",
        "snapshot_pipe",
        "create_pipe_snapshot",
        "build_pipe_snapshot",
    ):
        method = getattr(repo, method_name, None)
        if callable(method):
            return tuple(method(spec.pipe_id) for spec in specs)

    mat = repo.get_material(material_id)
    return tuple(
        PipeSnapshotSI(
            pipe_id=spec.pipe_id,
            material_id=spec.material_id,
            material_name=getattr(mat, "name", material_id),
            label=spec.label,
            outer_diameter_m=spec.outer_diameter_m,
            wall_thickness_m=spec.wall_thickness_m,
            inner_diameter_m=getattr(
                spec,
                "inner_diameter_m",
                spec.outer_diameter_m - 2.0 * spec.wall_thickness_m,
            ),
            roughness_m=mat.roughness_m,
            material_density_kg_m3=getattr(
                mat, "density_kg_m3", getattr(mat, "material_density_kg_m3", 0.0)
            ),
            max_pressure_pa=spec.max_pressure_pa,
            incompatible_fluids=tuple(mat.incompatible_fluids),
        )
        for spec in specs
    )


CU_DHP_SERIES: tuple[PipeSnapshotSI, ...] = _load_pipe_series("cu_dhp")
CUFE2P_K65_SERIES: tuple[PipeSnapshotSI, ...] = _load_pipe_series("cufe2p_k65")
STEEL_CARBON_SERIES: tuple[PipeSnapshotSI, ...] = _load_pipe_series("steel_carbon")


def test_select_single_suction_pipe_r134a_cu_dhp() -> None:
    request = PipeSizingInputSI(
        candidates=CU_DHP_SERIES,
        zone=PipelineZone.SUCTION,
        length_m=15.0,
        mass_flow_nominal_kg_s=0.10,
        boundary=BoundaryStateInputSI(p_abs_pa=200_600.0, superheat_k=5.0),
        fluid_name="R134a",
    )
    result = select_pipe_from_series_si(request)

    assert result.status == SizingStatus.SINGLE_PIPE_SELECTED
    assert result.selected_pipe is not None
    assert result.selected_evaluation is not None
    assert result.selected_evaluation.is_feasible is True
    assert result.selected_evaluation.diagnostics is not None
    assert result.selected_evaluation.diagnostics.is_all_ok is True

    smaller_evals = [
        ev
        for ev in result.evaluations
        if ev.pipe.inner_diameter_m < result.selected_pipe.inner_diameter_m
    ]
    assert smaller_evals
    assert all(not ev.is_feasible for ev in smaller_evals)
    prev_reasons = set(smaller_evals[-1].rejection_reasons)
    assert prev_reasons.intersection(
        {"DELTA_T_SAT_EXCEEDED", "MAX_VELOCITY_EXCEEDED", "PRESSURE_CHOKING", "ACOUSTIC_CHOKING"}
    )


def test_pressure_rating_filter_transcritical_r744_k65() -> None:
    request = PipeSizingInputSI(
        candidates=CUFE2P_K65_SERIES,
        zone=PipelineZone.DISCHARGE,
        length_m=10.0,
        mass_flow_nominal_kg_s=0.25,
        boundary=BoundaryStateInputSI(p_abs_pa=9_000_000.0, t_k=320.15),
        fluid_name="R744",
    )
    result = select_pipe_from_series_si(request)

    assert result.status == SizingStatus.SINGLE_PIPE_SELECTED
    assert result.selected_pipe is not None
    assert result.selected_pipe.max_pressure_pa >= 9_000_000.0

    low_pressure_evals = [
        ev for ev in result.evaluations if ev.pipe.max_pressure_pa < 9_000_000.0
    ]
    assert low_pressure_evals
    for ev in low_pressure_evals:
        assert ev.is_feasible is False
        assert ev.run_result is None
        assert ev.rejection_reasons == ("PRESSURE_LIMIT_EXCEEDED",)


def test_chemical_incompatibility_blocks_copper_with_r717() -> None:
    request = PipeSizingInputSI(
        candidates=CU_DHP_SERIES,
        zone=PipelineZone.SUCTION,
        length_m=10.0,
        mass_flow_nominal_kg_s=0.05,
        boundary=BoundaryStateInputSI(p_abs_pa=290_000.0, superheat_k=5.0),
        fluid_name="R717",
    )
    with pytest.raises(ChemicalIncompatibilityError):
        select_pipe_from_series_si(request)


def test_hydrostatic_flash_dominated_tall_liquid_riser_r134a() -> None:
    request = PipeSizingInputSI(
        candidates=CU_DHP_SERIES,
        zone=PipelineZone.LIQUID,
        length_m=25.0,
        elevation_change_m=25.0,
        mass_flow_nominal_kg_s=0.15,
        boundary=BoundaryStateInputSI(p_abs_pa=1_016_600.0, subcooling_k=2.0),
        fluid_name="R134a",
    )
    result = select_pipe_from_series_si(request)

    assert result.status == SizingStatus.NO_SUITABLE_PIPE
    assert result.selected_pipe is None
    issue_codes = {issue.code for issue in result.issues}
    assert "HYDROSTATIC_FLASH_DOMINATED" in issue_codes


def test_double_riser_recommended_for_suction_riser_part_load() -> None:
    m_nom = 0.12
    request = PipeSizingInputSI(
        candidates=CU_DHP_SERIES,
        zone=PipelineZone.SUCTION,
        length_m=8.0,
        elevation_change_m=8.0,
        mass_flow_nominal_kg_s=m_nom,
        min_load_fraction=0.25,
        boundary=BoundaryStateInputSI(p_abs_pa=200_600.0, superheat_k=5.0),
        fluid_name="R134a",
    )
    result = select_pipe_from_series_si(request)

    assert result.status == SizingStatus.DOUBLE_RISER_RECOMMENDED
    assert result.selected_pipe is None
    assert result.double_riser is not None

    rec = result.double_riser
    assert rec.small_riser_mass_flow_nominal_kg_s + rec.auxiliary_riser_mass_flow_nominal_kg_s == (
        pytest.approx(m_nom, rel=1e-9)
    )
    dp_diff = abs(
        rec.small_riser_nominal_result.delta_p_tot_pa
        - rec.auxiliary_riser_nominal_result.delta_p_tot_pa
    )
    assert dp_diff <= DOUBLE_RISER_DP_TOL_PA
    assert rec.small_riser_part_load_diagnostics.is_all_ok is True
    assert rec.small_riser_nominal_diagnostics.is_all_ok is True
    assert rec.auxiliary_riser_nominal_diagnostics.is_all_ok is True


def test_secondary_fluid_chilled_water_unit_friction_limit() -> None:
    request = PipeSizingInputSI(
        candidates=STEEL_CARBON_SERIES,
        zone=PipelineZone.SECONDARY_FLUID,
        length_m=20.0,
        mass_flow_nominal_kg_s=1.0,
        boundary=BoundaryStateInputSI(p_abs_pa=300_000.0, t_k=280.15),
        secondary_fluid=SecondaryFluidSpecSI(carrier="water", mass_fraction=0.0),
        max_unit_friction_drop_pa_m=250.0,
    )
    result = select_pipe_from_series_si(request)

    assert result.status == SizingStatus.SINGLE_PIPE_SELECTED
    assert result.selected_evaluation is not None
    assert result.selected_evaluation.run_result is not None
    assert result.selected_evaluation.run_result.unit_friction_drop_pa_m <= 250.0


@pytest.mark.parametrize(
    "overrides",
    [
        {"candidates": ()},
        {"mass_flow_nominal_kg_s": 0.0},
        {"min_load_fraction": 0.0},
        {"min_load_fraction": 1.2},
        {"length_m": True},
        {"mass_flow_nominal_kg_s": float("nan")},
        {"elevation_change_m": float("inf")},
        {"fluid_name": None, "secondary_fluid": None},
        {
            "fluid_name": "R134a",
            "secondary_fluid": SecondaryFluidSpecSI(carrier="water", mass_fraction=0.0),
        },
    ],
)
def test_invalid_inputs_raise_pipe_sizing_error(overrides: dict[str, object]) -> None:
    base_kwargs: dict[str, object] = {
        "candidates": CU_DHP_SERIES,
        "zone": PipelineZone.SUCTION,
        "length_m": 10.0,
        "mass_flow_nominal_kg_s": 0.05,
        "boundary": BoundaryStateInputSI(p_abs_pa=200_600.0, superheat_k=5.0),
        "fluid_name": "R134a",
    }
    base_kwargs.update(overrides)
    request = PipeSizingInputSI(**base_kwargs)  # type: ignore[arg-type]

    with pytest.raises(PipeSizingError):
        select_pipe_from_series_si(request)


@settings(max_examples=20, deadline=None)
@given(
    m1=st.floats(min_value=0.02, max_value=0.25, allow_nan=False, allow_infinity=False),
    m2=st.floats(min_value=0.02, max_value=0.25, allow_nan=False, allow_infinity=False),
)
def test_property_minimality_and_diameter_monotonicity(m1: float, m2: float) -> None:
    m_low, m_high = sorted((m1, m2))
    boundary = BoundaryStateInputSI(p_abs_pa=200_600.0, superheat_k=5.0)

    res_low = select_pipe_from_series_si(
        PipeSizingInputSI(
            candidates=CU_DHP_SERIES,
            zone=PipelineZone.SUCTION,
            length_m=15.0,
            mass_flow_nominal_kg_s=m_low,
            boundary=boundary,
            fluid_name="R134a",
        )
    )
    res_high = select_pipe_from_series_si(
        PipeSizingInputSI(
            candidates=CU_DHP_SERIES,
            zone=PipelineZone.SUCTION,
            length_m=15.0,
            mass_flow_nominal_kg_s=m_high,
            boundary=boundary,
            fluid_name="R134a",
        )
    )

    for res in (res_low, res_high):
        if res.status == SizingStatus.SINGLE_PIPE_SELECTED:
            assert res.selected_pipe is not None
            assert res.selected_evaluation is not None
            assert res.selected_evaluation.diagnostics is not None
            assert res.selected_evaluation.diagnostics.is_all_ok is True
            for ev in res.evaluations:
                if ev.pipe.inner_diameter_m < res.selected_pipe.inner_diameter_m:
                    assert ev.is_feasible is False

    if (
        res_low.status == SizingStatus.SINGLE_PIPE_SELECTED
        and res_high.status == SizingStatus.SINGLE_PIPE_SELECTED
    ):
        assert res_low.selected_pipe is not None
        assert res_high.selected_pipe is not None
        assert res_high.selected_pipe.inner_diameter_m >= res_low.selected_pipe.inner_diameter_m


@settings(max_examples=20, deadline=None)
@given(
    mass_flow=st.floats(min_value=0.05, max_value=0.30, allow_nan=False, allow_infinity=False),
)
def test_property_parallel_riser_mass_balance_and_equal_dp(mass_flow: float) -> None:
    sorted_cu = sorted(CU_DHP_SERIES, key=lambda p: p.inner_diameter_m)
    small_pipe = next(p for p in sorted_cu if p.inner_diameter_m >= 0.018)
    large_pipe = next(p for p in sorted_cu if p.inner_diameter_m >= 0.030)

    request = PipeSizingInputSI(
        candidates=CU_DHP_SERIES,
        zone=PipelineZone.SUCTION,
        length_m=8.0,
        elevation_change_m=8.0,
        mass_flow_nominal_kg_s=mass_flow,
        boundary=BoundaryStateInputSI(p_abs_pa=200_600.0, superheat_k=5.0),
        fluid_name="R134a",
    )
    res_a, res_b = solve_parallel_riser_split_si(
        small_riser=small_pipe,
        auxiliary_riser=large_pipe,
        request=request,
    )

    assert res_a.mass_flow_kg_s + res_b.mass_flow_kg_s == pytest.approx(mass_flow, rel=1e-9)
    assert abs(res_a.delta_p_tot_pa - res_b.delta_p_tot_pa) <= DOUBLE_RISER_DP_TOL_PA
    assert res_b.mass_flow_kg_s >= res_a.mass_flow_kg_s