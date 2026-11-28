from __future__ import annotations

import pytest

from coolnet.catalog.factory_data import (
    MAT_CU_DHP,
    MAT_CUFE2P_K65,
    MAT_PPR,
    MAT_STEEL_CARBON,
)
from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import ChemicalIncompatibilityError, PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.pipe_solver import (
    SECANT_PRESSURE_TOL_PA,
    AcousticChokingError,
    BoundaryStateInputSI,
    CalculationDirection,
    FlashGasError,
    PipeSegmentRunInputSI,
    PipeSolverError,
    SecondaryFluidSpecSI,
    solve_pipe_segment_si,
)
from coolnet.core.secondary_fluids import SecondaryFluidType
from coolnet.core.thermo import PhaseRegion


def _pick_pipe_snapshot(
    repo: CatalogRepository, material_id: str, d_min_m: float, d_max_m: float
) -> PipeSnapshotSI:
    candidates = [
        p
        for p in repo.list_pipes(material_id=material_id)
        if d_min_m <= p.inner_diameter_m <= d_max_m
    ]
    assert candidates, f"No factory pipe for {material_id} in [{d_min_m}, {d_max_m}] m."
    return repo.snapshot_pipe(candidates[0].pipe_id)


def test_subcooled_liquid_forward_and_hydrostatic_recovery() -> None:
    repo = CatalogRepository()
    pipe = _pick_pipe_snapshot(repo, MAT_CU_DHP, 0.015, 0.030)
    fittings = (InstalledFittingSI(repo.snapshot_fitting(repo.list_fittings()[0].fitting_id), 2),)

    res = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe,
            length_m=15.0,
            mass_flow_kg_s=0.15,
            boundary=BoundaryStateInputSI(p_abs_pa=1_200_000.0, subcooling_k=8.0),
            fluid_name="R134a",
            elevation_change_m=-8.0,
            fittings=fittings,
        )
    )
    assert res.num_segments == 1
    assert res.is_compressible is False
    assert res.inlet.phase is PhaseRegion.SUBCOOLED_LIQUID
    assert res.inlet.mach_number is None
    assert res.mach_max is None
    assert res.inlet.p_abs_pa - res.outlet.p_abs_pa == pytest.approx(res.delta_p_tot_pa, rel=1e-12)
    assert res.delta_p_stat_pa < 0.0
    assert res.delta_p_tot_pa < 0.0
    assert res.outlet.p_abs_pa > res.inlet.p_abs_pa


def test_flash_gas_detection_in_rising_liquid_line() -> None:
    repo = CatalogRepository()
    pipe = _pick_pipe_snapshot(repo, MAT_CU_DHP, 0.015, 0.030)

    with pytest.raises(FlashGasError):
        solve_pipe_segment_si(
            PipeSegmentRunInputSI(
                pipe=pipe,
                length_m=20.0,
                mass_flow_kg_s=0.1,
                boundary=BoundaryStateInputSI(p_abs_pa=1_000_000.0, subcooling_k=0.5),
                fluid_name="R134a",
                elevation_change_m=15.0,
            )
        )


def test_long_gas_line_discretization_and_acceleration_drop() -> None:
    repo = CatalogRepository()
    pipe = _pick_pipe_snapshot(repo, MAT_STEEL_CARBON, 0.018, 0.030)

    res = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe,
            length_m=60.0,
            mass_flow_kg_s=0.18,
            boundary=BoundaryStateInputSI(p_abs_pa=800_000.0, superheat_k=10.0),
            fluid_name="R410A",
        )
    )
    assert res.is_compressible is True
    assert res.num_segments >= 5
    assert res.delta_p_acc_pa > 0.0
    assert res.outlet.velocity_m_s > res.inlet.velocity_m_s
    assert res.v_max_m_s >= res.outlet.velocity_m_s
    assert res.mach_max is not None and 0.0 < res.mach_max <= 0.8
    assert res.inlet.p_abs_pa - res.outlet.p_abs_pa == pytest.approx(res.delta_p_tot_pa, rel=1e-10)


def test_supercritical_co2_in_k65_pipe() -> None:
    repo = CatalogRepository()
    pipe = _pick_pipe_snapshot(repo, MAT_CUFE2P_K65, 0.010, 0.030)

    res = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe,
            length_m=10.0,
            mass_flow_kg_s=0.2,
            boundary=BoundaryStateInputSI(p_abs_pa=9_000_000.0, t_k=310.0),
            fluid_name="R744",
        )
    )
    assert res.is_compressible is True
    assert res.inlet.phase is PhaseRegion.SUPERCRITICAL
    assert res.outlet.phase is PhaseRegion.SUPERCRITICAL
    assert res.delta_p_tot_pa > 0.0


def test_backward_direction_roundtrip_liquid_and_discretized_gas() -> None:
    repo = CatalogRepository()
    pipe_liq = _pick_pipe_snapshot(repo, MAT_CU_DHP, 0.015, 0.030)
    p_out_liq = 1_100_000.0
    res_back_liq = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_liq,
            length_m=25.0,
            mass_flow_kg_s=0.2,
            boundary=BoundaryStateInputSI(p_abs_pa=p_out_liq, subcooling_k=6.0),
            direction=CalculationDirection.BACKWARD,
            fluid_name="R134a",
            elevation_change_m=4.0,
        )
    )
    res_fwd_liq = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_liq,
            length_m=25.0,
            mass_flow_kg_s=0.2,
            boundary=BoundaryStateInputSI(
                p_abs_pa=res_back_liq.inlet.p_abs_pa, enthalpy_j_kg=res_back_liq.inlet.h_j_kg
            ),
            direction=CalculationDirection.FORWARD,
            fluid_name="R134a",
            elevation_change_m=4.0,
        )
    )
    assert abs(res_fwd_liq.outlet.p_abs_pa - p_out_liq) <= SECANT_PRESSURE_TOL_PA

    pipe_gas = _pick_pipe_snapshot(repo, MAT_STEEL_CARBON, 0.018, 0.030)
    p_out_gas = 650_000.0
    res_back_gas = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_gas,
            length_m=55.0,
            mass_flow_kg_s=0.16,
            boundary=BoundaryStateInputSI(p_abs_pa=p_out_gas, superheat_k=10.0),
            direction=CalculationDirection.BACKWARD,
            fluid_name="R410A",
        )
    )
    assert res_back_gas.num_segments >= 5
    res_fwd_gas = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_gas,
            length_m=55.0,
            mass_flow_kg_s=0.16,
            boundary=BoundaryStateInputSI(
                p_abs_pa=res_back_gas.inlet.p_abs_pa, enthalpy_j_kg=res_back_gas.inlet.h_j_kg
            ),
            direction=CalculationDirection.FORWARD,
            fluid_name="R410A",
        )
    )
    assert abs(res_fwd_gas.outlet.p_abs_pa - p_out_gas) <= SECANT_PRESSURE_TOL_PA


def test_secondary_fluids_freeze_warning_and_boiling_error() -> None:
    repo = CatalogRepository()
    pipe = _pick_pipe_snapshot(repo, MAT_PPR, 0.015, 0.040)

    # MPG 35% blisko punktu zamarzania -> ostrzeżenie o małym marginesie zamarzania
    res_mpg = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe,
            length_m=20.0,
            mass_flow_kg_s=0.3,
            boundary=BoundaryStateInputSI(p_abs_pa=300_000.0, t_k=259.15),
            secondary_fluid=SecondaryFluidSpecSI(
                carrier=SecondaryFluidType.PROPYLENE_GLYCOL, mass_fraction=0.35
            ),
        )
    )
    assert res_mpg.is_compressible is False
    assert res_mpg.num_segments == 1
    assert res_mpg.delta_p_tot_pa > 0.0
    assert any(w.code == "fluid_warning" for w in res_mpg.warnings)

    # Gorąca woda w pionie wznoszącym przekracza temperaturę wrzenia po spadku ciśnienia
    with pytest.raises(FlashGasError):
        solve_pipe_segment_si(
            PipeSegmentRunInputSI(
                pipe=pipe,
                length_m=10.0,
                mass_flow_kg_s=0.2,
                boundary=BoundaryStateInputSI(p_abs_pa=110_000.0, t_k=374.15),
                secondary_fluid=SecondaryFluidSpecSI(carrier=SecondaryFluidType.WATER),
                elevation_change_m=3.0,
            )
        )


def test_safety_guards_incompatibility_pressure_warning_and_choking() -> None:
    repo = CatalogRepository()
    cu_pipe = _pick_pipe_snapshot(repo, MAT_CU_DHP, 0.015, 0.030)

    # Miedź + R717 -> ChemicalIncompatibilityError
    with pytest.raises(ChemicalIncompatibilityError):
        solve_pipe_segment_si(
            PipeSegmentRunInputSI(
                pipe=cu_pipe,
                length_m=10.0,
                mass_flow_kg_s=0.1,
                boundary=BoundaryStateInputSI(p_abs_pa=800_000.0, superheat_k=10.0),
                fluid_name="R717",
            )
        )

    # Przekroczenie max_pressure_pa rury -> ostrzeżenie
    ppr_pipe = _pick_pipe_snapshot(repo, MAT_PPR, 0.015, 0.040)
    res_over = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=ppr_pipe,
            length_m=5.0,
            mass_flow_kg_s=0.2,
            boundary=BoundaryStateInputSI(
                p_abs_pa=ppr_pipe.max_pressure_pa + 500_000.0, t_k=293.15
            ),
            secondary_fluid=SecondaryFluidSpecSI(carrier=SecondaryFluidType.WATER),
        )
    )
    assert any(
        "pressure" in w.code.lower() or w.field == "max_pressure_pa"
        for w in res_over.warnings
    )

    # Zbyt ciasna rura gazowa -> Ma > 0.8 -> AcousticChokingError
    small_cu = _pick_pipe_snapshot(repo, MAT_CU_DHP, 0.004, 0.012)
    with pytest.raises(AcousticChokingError):
        solve_pipe_segment_si(
            PipeSegmentRunInputSI(
                pipe=small_cu,
                length_m=5.0,
                mass_flow_kg_s=0.5,
                boundary=BoundaryStateInputSI(p_abs_pa=800_000.0, superheat_k=10.0),
                fluid_name="R410A",
            )
        )


def test_invalid_boundary_and_run_inputs() -> None:
    repo = CatalogRepository()
    pipe = _pick_pipe_snapshot(repo, MAT_CU_DHP, 0.015, 0.030)

    with pytest.raises(PipeSolverError):
        BoundaryStateInputSI(p_abs_pa=500_000.0)
    with pytest.raises(PipeSolverError):
        BoundaryStateInputSI(p_abs_pa=500_000.0, t_k=300.0, superheat_k=5.0)
    with pytest.raises(PipeSolverError):
        PipeSegmentRunInputSI(
            pipe=pipe,
            length_m=10.0,
            mass_flow_kg_s=0.1,
            boundary=BoundaryStateInputSI(p_abs_pa=500_000.0, t_k=300.0),
        )