"""Przekrojowe testy odbiorcze (End-to-End) zamykające Etap M1 projektu COOLNET-PY."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import (
    CatalogSource,
    ChemicalIncompatibilityError,
    FittingSpecSI,
    LossModelType,
    create_fitting_snapshot,
    fitting_snapshot_from_dict,
    fitting_snapshot_to_dict,
    pipe_snapshot_from_dict,
    pipe_snapshot_to_dict,
)
from coolnet.catalog.repository import CatalogRepository
from coolnet.cli.main import EXIT_DOMAIN_ERROR, EXIT_OK, run_cli
from coolnet.core.offline_tables import (
    OfflineFluidTableSI,
    OfflineTableError,
    SaturationTable1DSI,
    SinglePhaseGrid2DSI,
    offline_saturation_from_pressure_si,
    offline_state_from_p_subcooling_si,
    offline_state_from_p_superheat_si,
)
from coolnet.core.pipe_solver import (
    AcousticChokingError,
    BoundaryStateInputSI,
    CalculationDirection,
    FlashGasError,
    PipeSegmentRunInputSI,
    PipeSolverError,
    SecondaryFluidSpecSI,
    solve_pipe_segment_si,
)
from coolnet.core.secondary_fluids import (
    SecondaryFluidType,
    mass_flow_from_heat_power_si,
    secondary_fluid_state_si,
)
from coolnet.core.thermo import (
    PhaseRegion,
    saturation_from_pressure_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
)
from coolnet.core.units import (
    STANDARD_ATMOSPHERE_PA,
    pressure_state_from_si,
    pressure_state_to_si,
    temp_delta_to_si,
)
from coolnet.core.validation import ValidationSeverity


def _build_r134a_offline_table() -> OfflineFluidTableSI:
    """Buduje referencyjną tablicę offline dla R134a na bazie coolnet.core.thermo."""
    p_nodes = tuple(float(p) for p in range(200_000, 1_200_001, 100_000))
    dt_nodes = (0.0, 2.0, 5.0, 10.0, 15.0, 20.0)

    sats = [saturation_from_pressure_si("R134a", p) for p in p_nodes]
    sat_table = SaturationTable1DSI(
        p_pa=p_nodes,
        t_bubble_k=tuple(s.t_bubble_k for s in sats),
        t_dew_k=tuple(s.t_dew_k for s in sats),
        rho_liq_kg_m3=tuple(s.rho_liq_kg_m3 for s in sats),
        rho_vap_kg_m3=tuple(s.rho_vap_kg_m3 for s in sats),
        mu_liq_pa_s=tuple(s.mu_liq_pa_s for s in sats),
        mu_vap_pa_s=tuple(s.mu_vap_pa_s for s in sats),
        h_liq_j_kg=tuple(s.h_liq_j_kg for s in sats),
        h_vap_j_kg=tuple(s.h_vap_j_kg for s in sats),
        surface_tension_n_m=tuple(
            0.0 if s.surface_tension_n_m is None else s.surface_tension_n_m for s in sats
        ),
    )

    def _build_grid(is_vapor: bool) -> SinglePhaseGrid2DSI:
        rho_rows: list[tuple[float, ...]] = []
        mu_rows: list[tuple[float, ...]] = []
        h_rows: list[tuple[float, ...]] = []
        s_rows: list[tuple[float, ...]] = []
        for p in p_nodes:
            r_row: list[float] = []
            m_row: list[float] = []
            h_row: list[float] = []
            s_row: list[float] = []
            for dt in dt_nodes:
                st = (
                    state_from_p_superheat_si("R134a", p, dt)
                    if is_vapor
                    else state_from_p_subcooling_si("R134a", p, dt)
                )
                assert st.mu_pa_s is not None
                r_row.append(st.rho_kg_m3)
                m_row.append(st.mu_pa_s)
                h_row.append(st.h_j_kg)
                s_row.append(st.s_j_kg_k)
            rho_rows.append(tuple(r_row))
            mu_rows.append(tuple(m_row))
            h_rows.append(tuple(h_row))
            s_rows.append(tuple(s_row))
        return SinglePhaseGrid2DSI(
            p_pa=p_nodes,
            delta_t_k=dt_nodes,
            rho_kg_m3=tuple(rho_rows),
            mu_pa_s=tuple(mu_rows),
            h_j_kg=tuple(h_rows),
            s_j_kg_k=tuple(s_rows),
        )

    return OfflineFluidTableSI(
        fluid="R134a",
        saturation=sat_table,
        subcooled_liquid=_build_grid(is_vapor=False),
        superheated_vapor=_build_grid(is_vapor=True),
    )


# ---------------------------------------------------------------------------
# Scenariusz A: Spójność bar(a) vs bar(g) oraz delta T w silniku i CLI
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("p_atm_pa", [STANDARD_ATMOSPHERE_PA, 95_000.0])
def test_scenario_a_pressure_bara_vs_barg_and_temp_delta_consistency(p_atm_pa: float) -> None:
    repo = CatalogRepository()
    pipe_snap = repo.snapshot_pipe("cu_imp_7_8")

    p_abs_bar = 4.2
    p_abs_pa = pressure_state_to_si(p_abs_bar, "bar(a)", p_atm_pa=p_atm_pa)
    p_gauge_bar = pressure_state_from_si(p_abs_pa, "bar(g)", p_atm_pa=p_atm_pa)
    p_abs_from_gauge_pa = pressure_state_to_si(p_gauge_bar, "bar(g)", p_atm_pa=p_atm_pa)

    assert p_abs_from_gauge_pa == pytest.approx(p_abs_pa, rel=1e-12)
    assert temp_delta_to_si(8.0, "°C") == pytest.approx(8.0)
    assert temp_delta_to_si(8.0, "K") == pytest.approx(8.0)

    res_abs = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_snap,
            length_m=18.0,
            mass_flow_kg_s=0.04,
            boundary=BoundaryStateInputSI(
                p_abs_pa=p_abs_pa,
                superheat_k=temp_delta_to_si(8.0, "°C"),
            ),
            fluid_name="R134a",
            elevation_change_m=2.0,
        )
    )
    res_gauge = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_snap,
            length_m=18.0,
            mass_flow_kg_s=0.04,
            boundary=BoundaryStateInputSI(
                p_abs_pa=p_abs_from_gauge_pa,
                superheat_k=temp_delta_to_si(8.0, "K"),
            ),
            fluid_name="R134a",
            elevation_change_m=2.0,
        )
    )

    assert res_gauge.delta_p_tot_pa == pytest.approx(res_abs.delta_p_tot_pa, rel=1e-12)
    assert res_gauge.inlet.velocity_m_s == pytest.approx(res_abs.inlet.velocity_m_s, rel=1e-12)
    assert res_gauge.outlet.velocity_m_s == pytest.approx(res_abs.outlet.velocity_m_s, rel=1e-12)
    assert res_gauge.inlet.rho_kg_m3 == pytest.approx(res_abs.inlet.rho_kg_m3, rel=1e-12)
    assert res_gauge.outlet.rho_kg_m3 == pytest.approx(res_abs.outlet.rho_kg_m3, rel=1e-12)

    # Weryfikacja identyczności raportu CLI dla bar(a) vs bar(g) oraz °C vs K dla superheat
    out_a, err_a = io.StringIO(), io.StringIO()
    code_a = run_cli(
        [
            "calc",
            "--pipe", "cu_imp_7_8",
            "--fluid", "R134a",
            "--p-in", f"{p_abs_bar:.10f}",
            "--p-unit", "bar(a)",
            "--p-atm", str(p_atm_pa),
            "--t-unit", "°C",
            "--superheat", "8.0",
            "--length", "18.0",
            "--dz", "2.0",
            "--flow", "144.0",
            "--out-p-unit", "bar(a)",
            "--out-t-unit", "°C",
        ],
        stdout=out_a,
        stderr=err_a,
    )
    out_g, err_g = io.StringIO(), io.StringIO()
    code_g = run_cli(
        [
            "calc",
            "--pipe", "cu_imp_7_8",
            "--fluid", "R134a",
            "--p-in", f"{p_gauge_bar:.10f}",
            "--p-unit", "bar(g)",
            "--p-atm", str(p_atm_pa),
            "--t-unit", "K",
            "--superheat", "8.0",
            "--length", "18.0",
            "--dz", "2.0",
            "--flow", "144.0",
            "--out-p-unit", "bar(a)",
            "--out-t-unit", "°C",
        ],
        stdout=out_g,
        stderr=err_g,
    )

    assert code_a == EXIT_OK
    assert code_g == EXIT_OK
    assert err_a.getvalue() == ""
    assert err_g.getvalue() == ""
    assert out_a.getvalue() == out_g.getvalue()


# ---------------------------------------------------------------------------
# Scenariusz B: Izolacja snapshotu projektowego i dwuwarstwowość katalogu
# ---------------------------------------------------------------------------


def test_scenario_b_snapshot_isolation_and_user_catalog_persistence(tmp_path: Path) -> None:
    repo = CatalogRepository()
    repo.clone_pipe_to_user(
        "cu_imp_7_8",
        "user_cu_7_8_proj",
        label="Cu 7/8 Projekt",
        max_pressure_pa=5_000_000.0,
    )
    repo.clone_fitting_to_user(
        "valve_ball_full",
        "user_valve_proj",
        name="Zawór kulowy projektowy",
        parameter_value=4.0,
    )

    json_path = tmp_path / "user_catalog.json"
    repo.save_user_layer_json(json_path)

    reloaded = CatalogRepository.load_user_layer_json(json_path, missing_ok=False)
    pipe_snap = reloaded.snapshot_pipe("user_cu_7_8_proj")
    fit_snap = reloaded.snapshot_fitting("user_valve_proj")

    # Round-trip serializacji snapshotów projektowych
    pipe_snap_rt = pipe_snapshot_from_dict(pipe_snapshot_to_dict(pipe_snap))
    fit_snap_rt = fitting_snapshot_from_dict(fitting_snapshot_to_dict(fit_snap))

    run_input = PipeSegmentRunInputSI(
        pipe=pipe_snap_rt,
        length_m=15.0,
        mass_flow_kg_s=0.05,
        boundary=BoundaryStateInputSI(p_abs_pa=400_000.0, superheat_k=10.0),
        fluid_name="R134a",
        elevation_change_m=1.5,
        fittings=(InstalledFittingSI(fitting=fit_snap_rt, count=2),),
    )
    result_before_delete = solve_pipe_segment_si(run_input)

    # Usunięcie elementów użytkownika z repozytorium nie może wpłynąć na obliczenia ze snapshotu
    reloaded.delete_pipe("user_cu_7_8_proj")
    reloaded.delete_fitting("user_valve_proj")

    result_after_delete = solve_pipe_segment_si(run_input)
    assert result_after_delete == result_before_delete


# ---------------------------------------------------------------------------
# Scenariusz C: Pętla domknięta FORWARD <-> BACKWARD i bilans składowych dp
# ---------------------------------------------------------------------------


def test_scenario_c_forward_backward_closed_loop_and_dp_balance() -> None:
    repo = CatalogRepository()
    pipe_snap = repo.snapshot_pipe("cu_imp_7_8")
    fittings = (
        InstalledFittingSI(fitting=repo.snapshot_fitting("elbow_90_long"), count=4),
        InstalledFittingSI(fitting=repo.snapshot_fitting("valve_ball_full"), count=1),
    )

    p_in_target = 450_000.0
    res_fwd = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_snap,
            length_m=30.0,
            mass_flow_kg_s=0.05,
            boundary=BoundaryStateInputSI(p_abs_pa=p_in_target, superheat_k=10.0),
            direction=CalculationDirection.FORWARD,
            fluid_name="R134a",
            elevation_change_m=5.0,
            fittings=fittings,
        )
    )

    res_back = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_snap,
            length_m=30.0,
            mass_flow_kg_s=0.05,
            boundary=BoundaryStateInputSI(
                p_abs_pa=res_fwd.outlet.p_abs_pa,
                enthalpy_j_kg=res_fwd.outlet.h_j_kg,
            ),
            direction=CalculationDirection.BACKWARD,
            fluid_name="R134a",
            elevation_change_m=5.0,
            fittings=fittings,
        )
    )

    assert abs(res_back.inlet.p_abs_pa - p_in_target) <= 0.1
    assert res_fwd.inlet.h_j_kg == pytest.approx(res_fwd.outlet.h_j_kg, rel=1e-12)
    assert res_back.inlet.h_j_kg == pytest.approx(res_back.outlet.h_j_kg, rel=1e-12)

    for res in (res_fwd, res_back):
        dp_sum = (
            res.delta_p_lin_pa + res.delta_p_loc_pa + res.delta_p_stat_pa + res.delta_p_acc_pa
        )
        assert res.delta_p_tot_pa == pytest.approx(dp_sum, rel=1e-12)


# ---------------------------------------------------------------------------
# Scenariusz D: Dyskretyzacja długiego rurociągu gazowego
# ---------------------------------------------------------------------------


def test_scenario_d_long_gas_pipe_discretization() -> None:
    repo = CatalogRepository()
    pipe_snap = repo.snapshot_pipe("cu_imp_7_8")

    res = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_snap,
            length_m=120.0,
            mass_flow_kg_s=0.06,
            boundary=BoundaryStateInputSI(p_abs_pa=300_000.0, superheat_k=10.0),
            fluid_name="R134a",
            elevation_change_m=0.0,
        )
    )

    assert res.is_compressible is True
    assert res.delta_p_tot_pa / res.inlet.p_abs_pa > 0.02
    assert 5 <= res.num_segments <= 100
    assert res.outlet.rho_kg_m3 < res.inlet.rho_kg_m3
    assert res.outlet.velocity_m_s > res.inlet.velocity_m_s
    assert res.delta_p_acc_pa > 0.0


# ---------------------------------------------------------------------------
# Scenariusz E: 4 Benchmarki inżynierskie dla realnych instalacji
# ---------------------------------------------------------------------------


def test_scenario_e1_suction_line_r448a_zeotropic_with_kv_valve() -> None:
    repo = CatalogRepository()
    pipe_snap = repo.snapshot_pipe("cu_imp_7_8")
    kv_valve = create_fitting_snapshot(
        FittingSpecSI(
            fitting_id="valve_suction_kv65",
            name="Zawór regulacyjny ssawny Kv=6.5",
            category="valve",
            model_type=LossModelType.KV,
            parameter_value=6.5,
            source=CatalogSource.USER,
        )
    )
    fittings = (
        InstalledFittingSI(fitting=repo.snapshot_fitting("elbow_90_long"), count=4),
        InstalledFittingSI(fitting=kv_valve, count=1),
    )

    res = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_snap,
            length_m=25.0,
            mass_flow_kg_s=0.045,
            boundary=BoundaryStateInputSI(p_abs_pa=350_000.0, superheat_k=8.0),
            fluid_name="R448A",
            elevation_change_m=4.0,
            fittings=fittings,
        )
    )

    assert res.inlet.phase is PhaseRegion.SUPERHEATED_VAPOR
    assert res.outlet.phase is PhaseRegion.SUPERHEATED_VAPOR
    assert 2.0 < res.inlet.velocity_m_s < 25.0
    assert res.inlet.reynolds > 4000.0
    assert res.delta_p_lin_pa > 0.0
    assert res.delta_p_loc_pa > 0.0
    assert res.delta_p_stat_pa > 0.0


def test_scenario_e2_liquid_line_r134a_and_flash_gas_detection() -> None:
    repo = CatalogRepository()
    pipe_snap = repo.snapshot_pipe("cu_imp_1_2")

    # Umiarkowany wznios -> poprawny przepływ cieczy dochłodzonej
    res_ok = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe_snap,
            length_m=10.0,
            mass_flow_kg_s=0.12,
            boundary=BoundaryStateInputSI(p_abs_pa=1_000_000.0, subcooling_k=4.0),
            fluid_name="R134a",
            elevation_change_m=2.0,
        )
    )
    assert res_ok.inlet.phase is PhaseRegion.SUBCOOLED_LIQUID
    assert res_ok.outlet.phase is PhaseRegion.SUBCOOLED_LIQUID
    assert res_ok.delta_p_stat_pa > 0.0

    # Duży pion wznoszący + opory miejscowe -> twardy wyjątek FlashGasError
    heavy_fittings = (
        InstalledFittingSI(fitting=repo.snapshot_fitting("filter_drier"), count=2),
        InstalledFittingSI(fitting=repo.snapshot_fitting("valve_globe_straight"), count=1),
    )
    with pytest.raises(FlashGasError):
        solve_pipe_segment_si(
            PipeSegmentRunInputSI(
                pipe=pipe_snap,
                length_m=30.0,
                mass_flow_kg_s=0.12,
                boundary=BoundaryStateInputSI(p_abs_pa=1_000_000.0, subcooling_k=4.0),
                fluid_name="R134a",
                elevation_change_m=18.0,
                fittings=heavy_fittings,
            )
        )


def test_scenario_e3_transcritical_co2_k65_vs_standard_copper() -> None:
    repo = CatalogRepository()
    k65_snap = repo.snapshot_pipe("k65_pn120_7_8")
    cu_snap = repo.snapshot_pipe("cu_imp_7_8")

    boundary = BoundaryStateInputSI(p_abs_pa=9_000_000.0, t_k=311.15)  # 90 bar(a), 38 °C

    res_k65 = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=k65_snap,
            length_m=15.0,
            mass_flow_kg_s=0.25,
            boundary=boundary,
            fluid_name="R744",
        )
    )
    assert res_k65.inlet.phase is PhaseRegion.SUPERCRITICAL
    assert res_k65.outlet.phase is PhaseRegion.SUPERCRITICAL
    assert not any(w.code == "PIPE_PRESSURE_LIMIT_EXCEEDED" for w in res_k65.warnings)

    res_cu = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=cu_snap,
            length_m=15.0,
            mass_flow_kg_s=0.25,
            boundary=boundary,
            fluid_name="R744",
        )
    )
    assert res_cu.inlet.phase is PhaseRegion.SUPERCRITICAL
    assert any(
        w.code == "PIPE_PRESSURE_LIMIT_EXCEEDED" and w.severity is ValidationSeverity.ERROR
        for w in res_cu.warnings
    )


def test_scenario_e4_secondary_mpg_heat_power_and_freeze_guards() -> None:
    repo = CatalogRepository()
    ppr_snap = repo.snapshot_pipe("ppr_sdr11_32")

    p_pa = 350_000.0
    t_op_k = 269.15  # -4 °C
    w_mpg = 0.35

    sec_state = secondary_fluid_state_si(
        SecondaryFluidType.PROPYLENE_GLYCOL, p_pa, t_op_k, mass_fraction=w_mpg
    )
    m_dot = mass_flow_from_heat_power_si(12_000.0, sec_state.cp_j_kg_k, 5.0)
    assert m_dot > 0.0

    spec = SecondaryFluidSpecSI(carrier=SecondaryFluidType.PROPYLENE_GLYCOL, mass_fraction=w_mpg)
    res_op = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=ppr_snap,
            length_m=25.0,
            mass_flow_kg_s=m_dot,
            boundary=BoundaryStateInputSI(p_abs_pa=p_pa, t_k=t_op_k),
            secondary_fluid=spec,
            elevation_change_m=3.0,
        )
    )
    assert res_op.delta_p_lin_pa > 0.0
    assert res_op.delta_p_stat_pa > 0.0
    assert not any(w.code == "fluid_warning" for w in res_op.warnings)

    # Zbliżenie do temperatury krzepnięcia (zapas 2 K < 5 K) -> ostrzeżenie
    res_near_freeze = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=ppr_snap,
            length_m=25.0,
            mass_flow_kg_s=m_dot,
            boundary=BoundaryStateInputSI(p_abs_pa=p_pa, t_k=sec_state.t_freeze_k + 2.0),
            secondary_fluid=spec,
        )
    )
    assert any(
        w.code == "fluid_warning" and w.severity is ValidationSeverity.WARNING
        for w in res_near_freeze.warnings
    )

    # Poniżej temperatury krzepnięcia -> twardy błąd domenowy
    with pytest.raises(PipeSolverError):
        solve_pipe_segment_si(
            PipeSegmentRunInputSI(
                pipe=ppr_snap,
                length_m=25.0,
                mass_flow_kg_s=m_dot,
                boundary=BoundaryStateInputSI(p_abs_pa=p_pa, t_k=sec_state.t_freeze_k - 1.0),
                secondary_fluid=spec,
            )
        )


# ---------------------------------------------------------------------------
# Scenariusz F: Bramki bezpieczeństwa, spoczynek i spójność tablic offline
# ---------------------------------------------------------------------------


def test_scenario_f_safety_guards_cli_resilience_and_stagnation() -> None:
    repo = CatalogRepository()
    cu_snap = repo.snapshot_pipe("cu_imp_7_8")
    tiny_cu_snap = repo.snapshot_pipe("cu_met_6x1")

    # 1. Miedź + R717 (NH3) -> ChemicalIncompatibilityError + CLI EXIT_DOMAIN_ERROR == 2
    with pytest.raises(ChemicalIncompatibilityError):
        solve_pipe_segment_si(
            PipeSegmentRunInputSI(
                pipe=cu_snap,
                length_m=10.0,
                mass_flow_kg_s=0.05,
                boundary=BoundaryStateInputSI(p_abs_pa=500_000.0, superheat_k=8.0),
                fluid_name="R717",
            )
        )

    out_nh3, err_nh3 = io.StringIO(), io.StringIO()
    code_nh3 = run_cli(
        [
            "calc",
            "--pipe", "cu_imp_7_8",
            "--fluid", "R717",
            "--p-in", "5.0",
            "--superheat", "8.0",
            "--length", "10.0",
            "--flow", "180.0",
        ],
        stdout=out_nh3,
        stderr=err_nh3,
    )
    assert code_nh3 == EXIT_DOMAIN_ERROR
    assert "ChemicalIncompatibilityError" in err_nh3.getvalue()
    assert "Traceback" not in err_nh3.getvalue()

    # 2. Zdławienie akustyczne (Ma > 0.8) -> AcousticChokingError + CLI EXIT_DOMAIN_ERROR == 2
    with pytest.raises(AcousticChokingError):
        solve_pipe_segment_si(
            PipeSegmentRunInputSI(
                pipe=tiny_cu_snap,
                length_m=5.0,
                mass_flow_kg_s=0.5,
                boundary=BoundaryStateInputSI(p_abs_pa=800_000.0, superheat_k=10.0),
                fluid_name="R410A",
            )
        )

    out_choke, err_choke = io.StringIO(), io.StringIO()
    code_choke = run_cli(
        [
            "calc",
            "--pipe", "cu_met_6x1",
            "--fluid", "R410A",
            "--p-in", "8.0",
            "--superheat", "10.0",
            "--length", "5.0",
            "--flow", "1800.0",
        ],
        stdout=out_choke,
        stderr=err_choke,
    )
    assert code_choke == EXIT_DOMAIN_ERROR
    assert "AcousticChokingError" in err_choke.getvalue()
    assert "Traceback" not in err_choke.getvalue()

    # 3. Stan spoczynkowy (mass_flow = 0) -> zerowe tarcie, dp_tot == dp_stat
    res_rest = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=cu_snap,
            length_m=20.0,
            mass_flow_kg_s=0.0,
            boundary=BoundaryStateInputSI(p_abs_pa=1_000_000.0, subcooling_k=6.0),
            fluid_name="R134a",
            elevation_change_m=5.0,
            fittings=(InstalledFittingSI(fitting=repo.snapshot_fitting("elbow_90_std"), count=3),),
        )
    )
    assert res_rest.delta_p_lin_pa == 0.0
    assert res_rest.delta_p_loc_pa == 0.0
    assert res_rest.delta_p_friction_pa == 0.0
    assert res_rest.delta_p_acc_pa == 0.0
    assert res_rest.delta_p_stat_pa > 0.0
    assert res_rest.delta_p_tot_pa == pytest.approx(res_rest.delta_p_stat_pa, rel=1e-12)


def test_scenario_f_offline_table_consistency_with_thermo_r134a() -> None:
    table = _build_r134a_offline_table()

    # Punkt nasycenia pomiędzy węzłami siatki
    p_mid = 550_000.0
    sat_ref = saturation_from_pressure_si("R134a", p_mid)
    sat_off = offline_saturation_from_pressure_si(table, p_mid)
    assert sat_off.t_dew_k == pytest.approx(sat_ref.t_dew_k, rel=2e-3)
    assert sat_off.rho_liq_kg_m3 == pytest.approx(sat_ref.rho_liq_kg_m3, rel=2e-3)
    assert sat_off.rho_vap_kg_m3 == pytest.approx(sat_ref.rho_vap_kg_m3, rel=2e-3)

    # Para przegrzana (poza węzłami siatki 2D)
    vap_ref = state_from_p_superheat_si("R134a", 450_000.0, 7.5)
    vap_off = offline_state_from_p_superheat_si(table, 450_000.0, 7.5)
    assert vap_off.rho_kg_m3 == pytest.approx(vap_ref.rho_kg_m3, rel=2e-3)
    assert vap_off.mu_pa_s == pytest.approx(vap_ref.mu_pa_s, rel=2e-3)
    assert vap_off.h_j_kg == pytest.approx(vap_ref.h_j_kg, rel=2e-3)

    # Ciecz dochłodzona (poza węzłami siatki 2D)
    liq_ref = state_from_p_subcooling_si("R134a", 950_000.0, 6.5)
    liq_off = offline_state_from_p_subcooling_si(table, 950_000.0, 6.5)
    assert liq_off.rho_kg_m3 == pytest.approx(liq_ref.rho_kg_m3, rel=2e-3)
    assert liq_off.mu_pa_s == pytest.approx(liq_ref.mu_pa_s, rel=2e-3)
    assert liq_off.h_j_kg == pytest.approx(liq_ref.h_j_kg, rel=2e-3)

    # Zakaz ekstrapolacji poza zakres tablicy -> OfflineTableError
    with pytest.raises(OfflineTableError):
        offline_saturation_from_pressure_si(table, 150_000.0)
    with pytest.raises(OfflineTableError):
        offline_state_from_p_superheat_si(table, 450_000.0, 30.0)
    with pytest.raises(OfflineTableError):
        offline_state_from_p_subcooling_si(table, 1_500_000.0, 5.0)