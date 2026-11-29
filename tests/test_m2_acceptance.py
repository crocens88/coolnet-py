"""Przekrojowe testy odbiorcze End-to-End (QA) dla Etapu M1 + M2."""

from __future__ import annotations

import math
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies

import coolnet.cli as cli_pkg
from coolnet.catalog.factory_data import MAT_CU_DHP, MAT_CUFE2P_K65, MAT_STEEL_CARBON
from coolnet.catalog.models import ChemicalIncompatibilityError, PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.cycle_balance import CycleBalanceInputSI, CycleMode, solve_cycle_balance_si
from coolnet.core.pipe_sizing import PipeSizingInputSI, SizingStatus, select_pipe_from_series_si
from coolnet.core.pipe_solver import BoundaryStateInputSI
from coolnet.core.refrigeration_diag import PipelineZone, PipeOrientation
from coolnet.core.thermo import PhaseRegion
from coolnet.core.two_phase import (
    TwoPhaseEvolutionMode,
    TwoPhasePipeInputSI,
    solve_two_phase_pipe_si,
)
from coolnet.core.units import KELVIN_OFFSET

_REPO = CatalogRepository()
_CU_DHP_PIPES: tuple[PipeSnapshotSI, ...] = tuple(
    _REPO.snapshot_pipe(p.pipe_id) for p in _REPO.list_pipes(material_id=MAT_CU_DHP)
)
_K65_PIPES: tuple[PipeSnapshotSI, ...] = tuple(
    _REPO.snapshot_pipe(p.pipe_id) for p in _REPO.list_pipes(material_id=MAT_CUFE2P_K65)
)
_STEEL_CARBON_PIPES: tuple[PipeSnapshotSI, ...] = tuple(
    _REPO.snapshot_pipe(p.pipe_id) for p in _REPO.list_pipes(material_id=MAT_STEEL_CARBON)
)


def test_scenario_a_subcritical_dx_end_to_end() -> None:
    """Scenariusz A: kompletna instalacja podkrytyczna DX (R134a, 25 kW)."""
    cycle = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=25_000.0,
            mode=CycleMode.SUBCRITICAL_DX,
            t_evap_sat_k=KELVIN_OFFSET - 10.0,
            t_cond_sat_k=KELVIN_OFFSET + 42.0,
            subcooling_k=4.0,
            useful_superheat_k=5.0,
            line_superheat_k=2.0,
        )
    )
    assert cycle.p_high_pa is not None
    assert cycle.high_side_state is not None
    assert cycle.suction_line_end_state is not None
    assert cycle.mass_flow_kg_s > 0.0
    assert cycle.mass_flow_kg_s * cycle.specific_refrigeration_effect_j_kg == pytest.approx(
        25_000.0, rel=1e-9
    )
    assert 0.0 < cycle.evap_inlet_quality < 1.0

    # 1. Automatyczny dobor rury cieczowej (cu_dhp) - brak flash gasu, zapas dT_sc >= 2.0 K
    liq_sizing = select_pipe_from_series_si(
        PipeSizingInputSI(
            candidates=_CU_DHP_PIPES,
            zone=PipelineZone.LIQUID,
            length_m=15.0,
            elevation_change_m=0.0,
            mass_flow_nominal_kg_s=cycle.mass_flow_kg_s,
            boundary=BoundaryStateInputSI(p_abs_pa=cycle.p_high_pa, subcooling_k=4.0),
            fluid_name="R134a",
        )
    )
    assert liq_sizing.status == SizingStatus.SINGLE_PIPE_SELECTED
    assert liq_sizing.selected_pipe is not None
    assert liq_sizing.selected_evaluation is not None
    assert liq_sizing.selected_evaluation.diagnostics is not None
    liq_diag = liq_sizing.selected_evaluation.diagnostics
    assert liq_diag.is_all_ok is True
    assert liq_diag.saturation_diag.has_flash_gas is False
    assert liq_diag.saturation_diag.subcooling_out_k is not None
    assert liq_diag.saturation_diag.subcooling_out_k >= 2.0

    # 2. Odcinek dwufazowy za zaworem rozpreznym - spojnosc entalpii i wzrost suchosci
    tp_pipe = min(_CU_DHP_PIPES, key=lambda p: abs(p.inner_diameter_m - 0.028))
    tp_from_h = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R134a",
            pipe=tp_pipe,
            length_m=2.0,
            mass_flow_kg_s=cycle.mass_flow_kg_s,
            p_in_pa=cycle.p_evap_pa,
            enthalpy_in_j_kg=cycle.h_evap_in_j_kg,
            evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
        )
    )
    tp_from_x = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R134a",
            pipe=tp_pipe,
            length_m=2.0,
            mass_flow_kg_s=cycle.mass_flow_kg_s,
            p_in_pa=cycle.p_evap_pa,
            quality_in=cycle.evap_inlet_quality,
            evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
        )
    )
    assert tp_from_h.inlet.h_j_kg == pytest.approx(cycle.h_evap_in_j_kg, rel=1e-9)
    assert tp_from_h.inlet.quality == pytest.approx(cycle.evap_inlet_quality, rel=1e-6)
    assert tp_from_x.inlet.h_j_kg == pytest.approx(cycle.h_evap_in_j_kg, rel=1e-6)
    assert tp_from_h.delta_p_tot_pa == pytest.approx(tp_from_x.delta_p_tot_pa, rel=1e-6)
    assert tp_from_h.outlet.p_abs_pa < tp_from_h.inlet.p_abs_pa
    assert tp_from_h.outlet.quality > tp_from_h.inlet.quality

    # 3. Wznoszacy pion ssawny (L = 7 m, dz = 7 m) przy min_load_fraction = 0.25
    riser_sizing = select_pipe_from_series_si(
        PipeSizingInputSI(
            candidates=_CU_DHP_PIPES,
            zone=PipelineZone.SUCTION,
            length_m=7.0,
            elevation_change_m=7.0,
            mass_flow_nominal_kg_s=cycle.mass_flow_kg_s,
            boundary=BoundaryStateInputSI(p_abs_pa=cycle.p_evap_pa, superheat_k=5.0),
            fluid_name="R134a",
            min_load_fraction=0.25,
        )
    )
    assert riser_sizing.status in {
        SizingStatus.SINGLE_PIPE_SELECTED,
        SizingStatus.DOUBLE_RISER_RECOMMENDED,
    }
    if riser_sizing.status == SizingStatus.DOUBLE_RISER_RECOMMENDED:
        dr = riser_sizing.double_riser
        assert dr is not None
        assert dr.small_riser.inner_diameter_m > 0.0
        assert dr.auxiliary_riser.inner_diameter_m > 0.0
        assert dr.small_riser_part_load_diagnostics.is_all_ok is True
        assert (
            dr.small_riser_part_load_diagnostics.velocity_oil_diag.orientation
            == PipeOrientation.RISER
        )
        assert dr.small_riser_nominal_diagnostics.is_all_ok is True
        assert dr.auxiliary_riser_nominal_diagnostics.is_all_ok is True
        assert (
            dr.small_riser_mass_flow_nominal_kg_s + dr.auxiliary_riser_mass_flow_nominal_kg_s
        ) == pytest.approx(cycle.mass_flow_kg_s, rel=1e-6)
    else:
        assert riser_sizing.selected_evaluation is not None
        assert riser_sizing.selected_evaluation.diagnostics is not None
        assert riser_sizing.selected_evaluation.diagnostics.is_all_ok is True


def test_scenario_b_transcritical_r744_k65_selection() -> None:
    """Scenariusz B: uklad transkrytyczny R744 (95 bar(a), 35 C, T0 = -8 C, K65)."""
    p_gc_pa = 9_500_000.0
    t_gc_out_k = KELVIN_OFFSET + 35.0
    cycle = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R744",
            cooling_capacity_w=25_000.0,
            mode=CycleMode.TRANSCRITICAL_DX,
            t_evap_sat_k=KELVIN_OFFSET - 8.0,
            p_high_pa=p_gc_pa,
            t_liquid_k=t_gc_out_k,
            useful_superheat_k=5.0,
        )
    )
    assert cycle.high_side_state is not None
    assert cycle.high_side_state.phase == PhaseRegion.SUPERCRITICAL
    assert 0.0 < cycle.evap_inlet_quality < 1.0

    hp_sizing = select_pipe_from_series_si(
        PipeSizingInputSI(
            candidates=_K65_PIPES,
            zone=PipelineZone.LIQUID,
            length_m=12.0,
            elevation_change_m=0.0,
            mass_flow_nominal_kg_s=cycle.mass_flow_kg_s,
            boundary=BoundaryStateInputSI(p_abs_pa=p_gc_pa, t_k=t_gc_out_k),
            fluid_name="R744",
            design_pressure_pa=p_gc_pa,
        )
    )
    assert hp_sizing.status == SizingStatus.SINGLE_PIPE_SELECTED
    assert hp_sizing.selected_pipe is not None
    assert hp_sizing.selected_pipe.max_pressure_pa >= 12_000_000.0

    rejected_80_bar = [
        ev for ev in hp_sizing.evaluations if ev.pipe.max_pressure_pa <= 8_500_000.0
    ]
    assert len(rejected_80_bar) > 0
    assert all(
        not ev.is_feasible and "PRESSURE_LIMIT_EXCEEDED" in ev.rejection_reasons
        for ev in rejected_80_bar
    )

    hp_eval = hp_sizing.selected_evaluation
    assert hp_eval is not None
    assert hp_eval.run_result is not None
    assert hp_eval.diagnostics is not None
    assert hp_eval.run_result.inlet.phase == PhaseRegion.SUPERCRITICAL
    assert hp_eval.run_result.outlet.phase == PhaseRegion.SUPERCRITICAL
    assert hp_eval.diagnostics.is_all_ok is True
    assert hp_eval.diagnostics.saturation_diag.has_flash_gas is False
    assert hp_eval.diagnostics.saturation_diag.t_sat_in_k is None
    assert hp_eval.diagnostics.saturation_diag.t_sat_out_k is None


def test_scenario_c_industrial_pumped_r717_steel() -> None:
    """Scenariusz C: przemyslowy uklad pompowy R717 (T0 = -28 C, N_rec = 4.0, 80 kW)."""
    cycle = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R717",
            cooling_capacity_w=80_000.0,
            mode=CycleMode.PUMPED_RECIRCULATION,
            t_evap_sat_k=KELVIN_OFFSET - 28.0,
            recirculation_ratio=4.0,
        )
    )
    assert cycle.evap_outlet_quality is not None
    assert cycle.evap_outlet_quality == pytest.approx(0.25, abs=1e-2)
    assert cycle.mass_flow_kg_s == pytest.approx(4.0 * cycle.evaporated_mass_flow_kg_s, rel=1e-9)

    # Miedz jest niekompatybilna chemicznie z amoniakiem
    with pytest.raises(ChemicalIncompatibilityError):
        select_pipe_from_series_si(
            PipeSizingInputSI(
                candidates=_CU_DHP_PIPES,
                zone=PipelineZone.SUCTION,
                length_m=8.0,
                mass_flow_nominal_kg_s=cycle.evaporated_mass_flow_kg_s,
                boundary=BoundaryStateInputSI(p_abs_pa=cycle.p_evap_pa, superheat_k=2.0),
                fluid_name="R717",
            )
        )

    # Mokry rurociag powrotny w stali weglowej (x_in ~ 0.25)
    sorted_steel = sorted(_STEEL_CARBON_PIPES, key=lambda p: p.inner_diameter_m)
    wet_pipe = next((p for p in sorted_steel if p.inner_diameter_m >= 0.075), sorted_steel[-1])
    wet_res = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R717",
            pipe=wet_pipe,
            length_m=12.0,
            mass_flow_kg_s=cycle.mass_flow_kg_s,
            p_in_pa=cycle.p_evap_pa,
            quality_in=cycle.evap_outlet_quality,
            evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
        )
    )
    assert wet_res.delta_p_tot_pa > 0.0
    assert wet_res.outlet.p_abs_pa < wet_res.inlet.p_abs_pa
    assert 0.20 < wet_res.outlet.quality < 0.35

    # Dobor suchej rury parowej - wylaczone kryterium porywania oleju dla R717
    vap_sizing = select_pipe_from_series_si(
        PipeSizingInputSI(
            candidates=_STEEL_CARBON_PIPES,
            zone=PipelineZone.SUCTION,
            length_m=8.0,
            elevation_change_m=8.0,
            mass_flow_nominal_kg_s=cycle.evaporated_mass_flow_kg_s,
            boundary=BoundaryStateInputSI(p_abs_pa=cycle.p_evap_pa, superheat_k=2.0),
            fluid_name="R717",
            min_load_fraction=0.20,
        )
    )
    assert vap_sizing.criteria.check_oil_return is False
    assert vap_sizing.status == SizingStatus.SINGLE_PIPE_SELECTED
    assert vap_sizing.selected_evaluation is not None
    assert vap_sizing.selected_evaluation.diagnostics is not None
    assert vap_sizing.selected_evaluation.diagnostics.is_all_ok is True
    assert vap_sizing.selected_evaluation.diagnostics.velocity_oil_diag.oil_return_checked is False
    assert vap_sizing.selected_evaluation.diagnostics.velocity_oil_diag.v_min_oil_m_s is None


def test_scenario_d_cli_entrypoints_without_runtime_warning() -> None:
    """Scenariusz D: brak RuntimeWarning przy wywolaniach -m coolnet.cli i -m coolnet.cli.main."""
    expected_exports = (
        "EXIT_OK",
        "EXIT_DOMAIN_ERROR",
        "parse_fitting_token",
        "build_cli_parser",
        "run_result_to_display_dict",
        "format_run_report",
        "run_cli",
    )
    for attr_name in expected_exports:
        assert hasattr(cli_pkg, attr_name)

    repo_root = Path(__file__).resolve().parents[1]
    src_dir = str(repo_root / "src")
    env = os.environ.copy()
    existing_py_path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{existing_py_path}" if existing_py_path else src_dir

    # [PERF] Dwa niezalezne wywolania podprocesow CLI (-m coolnet.cli oraz
    # -m coolnet.cli.main) uruchamiamy rownolegle w ThreadPoolExecutor, skracajac
    # czas zimnego startu interpreterow o polowe przy identycznych asercjach.
    def _run_entry(module_name: str) -> tuple[str, subprocess.CompletedProcess[str]]:
        proc = subprocess.run(
            [sys.executable, "-W", "error", "-m", module_name, "pipes"],
            cwd=repo_root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return module_name, proc

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_run_entry, ("coolnet.cli", "coolnet.cli.main")))

    for module_name, proc in results:
        assert proc.returncode == 0, f"Blad dla {module_name}: stderr={proc.stderr!r}"
        assert proc.stderr == ""
        assert "cu_dhp" in proc.stdout


@settings(max_examples=15, deadline=None)
@given(
    cooling_capacity_w=strategies.floats(
        min_value=5_000.0,
        max_value=60_000.0,
        allow_nan=False,
        allow_infinity=False,
    )
)
def test_scenario_e_hypothesis_subcritical_dx_chain_invariants(cooling_capacity_w: float) -> None:
    """Scenariusz E: przekrojowy niezmiennik hypothesis dla lancucha M1 + M2 (R134a)."""
    cycle = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=cooling_capacity_w,
            mode=CycleMode.SUBCRITICAL_DX,
            t_evap_sat_k=KELVIN_OFFSET,
            t_cond_sat_k=KELVIN_OFFSET + 40.0,
            subcooling_k=4.0,
            useful_superheat_k=5.0,
        )
    )
    assert math.isfinite(cycle.mass_flow_kg_s) and cycle.mass_flow_kg_s > 0.0
    assert math.isfinite(cycle.h_evap_in_j_kg)
    assert math.isfinite(cycle.evap_inlet_quality)

    suction_sizing = select_pipe_from_series_si(
        PipeSizingInputSI(
            candidates=_CU_DHP_PIPES,
            zone=PipelineZone.SUCTION,
            length_m=10.0,
            elevation_change_m=0.0,
            mass_flow_nominal_kg_s=cycle.mass_flow_kg_s,
            boundary=BoundaryStateInputSI(p_abs_pa=cycle.p_evap_pa, superheat_k=5.0),
            fluid_name="R134a",
        )
    )
    assert suction_sizing.status == SizingStatus.SINGLE_PIPE_SELECTED
    assert suction_sizing.selected_pipe is not None
    assert suction_sizing.selected_evaluation is not None
    assert suction_sizing.selected_evaluation.run_result is not None
    assert suction_sizing.selected_evaluation.diagnostics is not None
    assert math.isfinite(suction_sizing.selected_evaluation.run_result.delta_p_tot_pa)
    assert suction_sizing.selected_evaluation.diagnostics.is_all_ok is True

    tp_res = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R134a",
            pipe=suction_sizing.selected_pipe,
            length_m=1.5,
            mass_flow_kg_s=cycle.mass_flow_kg_s,
            p_in_pa=cycle.p_evap_pa,
            enthalpy_in_j_kg=cycle.h_evap_in_j_kg,
            evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
        )
    )
    finite_values = (
        tp_res.delta_p_lin_pa,
        tp_res.delta_p_tot_pa,
        tp_res.inlet.quality,
        tp_res.outlet.quality,
        tp_res.outlet.p_abs_pa,
    )
    assert all(math.isfinite(val) for val in finite_values)
    assert tp_res.delta_p_tot_pa > 0.0
    assert tp_res.outlet.quality >= tp_res.inlet.quality