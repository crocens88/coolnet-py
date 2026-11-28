"""Testy jednostkowe dla modułu coolnet.core.offline_tables."""

import json
import math
from dataclasses import replace

import pytest

from coolnet.core.offline_tables import (
    SATURATION_GUARD_K,
    OfflineFluidTableSI,
    OfflineTableError,
    SaturationTable1DSI,
    SinglePhaseGrid2DSI,
    offline_saturation_from_pressure_si,
    offline_saturation_from_temperature_si,
    offline_state_from_p_subcooling_si,
    offline_state_from_p_superheat_si,
    offline_state_from_pt_si,
    offline_table_from_dict,
    offline_table_to_dict,
)
from coolnet.core.thermo import (
    ExpectedPhase,
    PhaseRegion,
    SaturationReference,
    saturation_from_pressure_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
)


def _build_offline_table(fluid: str) -> OfflineFluidTableSI:
    p_nodes = tuple(200_000.0 + i * 70_000.0 for i in range(15))
    dt_nodes = tuple(i * 2.5 for i in range(13))
    sats = [saturation_from_pressure_si(fluid, p) for p in p_nodes]
    has_sigma = all(s.surface_tension_n_m is not None for s in sats)
    sat_table = SaturationTable1DSI(
        p_pa=p_nodes,
        t_bubble_k=tuple(s.t_bubble_k for s in sats),
        t_dew_k=tuple(s.t_dew_k for s in sats),
        rho_liq_kg_m3=tuple(s.rho_liq_kg_m3 for s in sats),
        rho_vap_kg_m3=tuple(s.rho_vap_kg_m3 for s in sats),
        mu_liq_pa_s=tuple(float(s.mu_liq_pa_s) for s in sats),
        mu_vap_pa_s=tuple(float(s.mu_vap_pa_s) for s in sats),
        h_liq_j_kg=tuple(s.h_liq_j_kg for s in sats),
        h_vap_j_kg=tuple(s.h_vap_j_kg for s in sats),
        surface_tension_n_m=(
            tuple(float(s.surface_tension_n_m) for s in sats) if has_sigma else None
        ),
    )

    def _build_grid(is_liquid: bool) -> SinglePhaseGrid2DSI:
        rho_rows, mu_rows, h_rows, s_rows = [], [], [], []
        for p in p_nodes:
            r_row, m_row, h_row, s_row = [], [], [], []
            for dt in dt_nodes:
                st = (
                    state_from_p_subcooling_si(fluid, p, dt)
                    if is_liquid
                    else state_from_p_superheat_si(fluid, p, dt)
                )
                r_row.append(st.rho_kg_m3)
                m_row.append(float(st.mu_pa_s))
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
        fluid=fluid,
        saturation=sat_table,
        subcooled_liquid=_build_grid(is_liquid=True),
        superheated_vapor=_build_grid(is_liquid=False),
    )


@pytest.fixture(scope="module")
def r134a_table() -> OfflineFluidTableSI:
    return _build_offline_table("R134a")


@pytest.fixture(scope="module")
def r407c_table() -> OfflineFluidTableSI:
    return _build_offline_table("R407C")


def _rel_err(actual: float, expected: float) -> float:
    return abs(actual - expected) / max(1.0, abs(expected))


class TestAccuracy1DAnd2D:
    @pytest.mark.parametrize("p_test", [235_000.0, 445_000.0, 725_000.0, 1_075_000.0])
    def test_r134a_saturation_1d_accuracy(
        self, r134a_table: OfflineFluidTableSI, p_test: float
    ) -> None:
        ref = saturation_from_pressure_si("R134a", p_test)
        got = offline_saturation_from_pressure_si(r134a_table, p_test)
        assert _rel_err(got.t_bubble_k, ref.t_bubble_k) <= 0.002
        assert _rel_err(got.t_dew_k, ref.t_dew_k) <= 0.002
        assert _rel_err(got.rho_liq_kg_m3, ref.rho_liq_kg_m3) <= 0.002
        assert _rel_err(got.rho_vap_kg_m3, ref.rho_vap_kg_m3) <= 0.002
        assert _rel_err(float(got.mu_liq_pa_s), float(ref.mu_liq_pa_s)) <= 0.002
        assert _rel_err(float(got.mu_vap_pa_s), float(ref.mu_vap_pa_s)) <= 0.002
        assert _rel_err(got.h_liq_j_kg, ref.h_liq_j_kg) <= 0.002
        assert _rel_err(got.h_vap_j_kg, ref.h_vap_j_kg) <= 0.002
        assert got.is_supercritical is False

    @pytest.mark.parametrize(
        "ref_mode",
        [SaturationReference.DEW, SaturationReference.BUBBLE, SaturationReference.MIDPOINT],
    )
    def test_saturation_from_temperature_bisection(
        self, r407c_table: OfflineFluidTableSI, ref_mode: SaturationReference
    ) -> None:
        target_sat = offline_saturation_from_pressure_si(r407c_table, 650_000.0)
        if ref_mode is SaturationReference.DEW:
            t_in = target_sat.t_dew_k
        elif ref_mode is SaturationReference.BUBBLE:
            t_in = target_sat.t_bubble_k
        else:
            t_in = 0.5 * (target_sat.t_bubble_k + target_sat.t_dew_k)
        got = offline_saturation_from_temperature_si(r407c_table, t_in, reference=ref_mode)
        assert _rel_err(got.p_sat_pa, target_sat.p_sat_pa) <= 0.002

    @pytest.mark.parametrize("p_test", [305_000.0, 655_000.0, 1_005_000.0])
    @pytest.mark.parametrize("dt_test", [1.25, 6.25, 16.25, 26.25])
    def test_r134a_single_phase_2d_accuracy(
        self, r134a_table: OfflineFluidTableSI, p_test: float, dt_test: float
    ) -> None:
        ref_liq = state_from_p_subcooling_si("R134a", p_test, dt_test)
        got_liq = offline_state_from_p_subcooling_si(r134a_table, p_test, dt_test)
        assert got_liq.phase is PhaseRegion.SUBCOOLED_LIQUID
        assert got_liq.quality is None
        assert _rel_err(got_liq.rho_kg_m3, ref_liq.rho_kg_m3) <= 0.002
        assert _rel_err(float(got_liq.mu_pa_s), float(ref_liq.mu_pa_s)) <= 0.002
        assert _rel_err(got_liq.h_j_kg, ref_liq.h_j_kg) <= 0.002

        ref_vap = state_from_p_superheat_si("R134a", p_test, dt_test)
        got_vap = offline_state_from_p_superheat_si(r134a_table, p_test, dt_test)
        assert got_vap.phase is PhaseRegion.SUPERHEATED_VAPOR
        assert got_vap.quality is None
        assert _rel_err(got_vap.rho_kg_m3, ref_vap.rho_kg_m3) <= 0.002
        assert _rel_err(float(got_vap.mu_pa_s), float(ref_vap.mu_pa_s)) <= 0.002
        assert _rel_err(got_vap.h_j_kg, ref_vap.h_j_kg) <= 0.002


class TestMonotonicityAndBounds:
    def test_pchip_no_overshoot_on_steep_step(self) -> None:
        p = (100_000.0, 200_000.0, 300_000.0, 400_000.0, 500_000.0)
        # Skokowy profil temperatur (płasko -> stromo -> płasko)
        t_step = (250.0, 250.0, 300.0, 300.0, 300.0)
        sat = SaturationTable1DSI(
            p_pa=p,
            t_bubble_k=t_step,
            t_dew_k=t_step,
            rho_liq_kg_m3=(1000.0,) * 5,
            rho_vap_kg_m3=(20.0,) * 5,
            mu_liq_pa_s=(2e-4,) * 5,
            mu_vap_pa_s=(1e-5,) * 5,
            h_liq_j_kg=(200_000.0,) * 5,
            h_vap_j_kg=(400_000.0,) * 5,
        )
        grid = SinglePhaseGrid2DSI(
            p_pa=p,
            delta_t_k=(0.0, 10.0),
            rho_kg_m3=((1000.0, 1000.0),) * 5,
            mu_pa_s=((2e-4, 2e-4),) * 5,
            h_j_kg=((200_000.0, 210_000.0),) * 5,
            s_j_kg_k=((1000.0, 1050.0),) * 5,
        )
        tbl = OfflineFluidTableSI("STEP", sat, grid, grid)
        prev = 250.0
        for p_eval in [100_000.0 + k * 20_000.0 for k in range(21)]:
            val = offline_saturation_from_pressure_si(tbl, p_eval).t_bubble_k
            assert 250.0 - 1e-12 <= val <= 300.0 + 1e-12
            assert val >= prev - 1e-12
            prev = val

    def test_extrapolation_raises_error(self, r134a_table: OfflineFluidTableSI) -> None:
        p_min, p_max = r134a_table.saturation.p_pa[0], r134a_table.saturation.p_pa[-1]
        t_min, t_max = r134a_table.saturation.t_dew_k[0], r134a_table.saturation.t_dew_k[-1]

        with pytest.raises(OfflineTableError):
            offline_saturation_from_pressure_si(r134a_table, p_min - 10.0)
        with pytest.raises(OfflineTableError):
            offline_saturation_from_pressure_si(r134a_table, p_max + 10.0)
        with pytest.raises(OfflineTableError):
            offline_saturation_from_temperature_si(r134a_table, t_min - 0.5)
        with pytest.raises(OfflineTableError):
            offline_saturation_from_temperature_si(r134a_table, t_max + 0.5)
        with pytest.raises(OfflineTableError):
            offline_state_from_p_subcooling_si(r134a_table, 500_000.0, -0.1)
        with pytest.raises(OfflineTableError):
            offline_state_from_p_subcooling_si(r134a_table, 500_000.0, 35.0)
        with pytest.raises(OfflineTableError):
            offline_state_from_p_superheat_si(r134a_table, 500_000.0, -0.1)
        with pytest.raises(OfflineTableError):
            offline_state_from_p_superheat_si(r134a_table, 500_000.0, 35.0)

    def test_table_validation_rejects_invalid_data(self, r134a_table: OfflineFluidTableSI) -> None:
        with pytest.raises(OfflineTableError):
            replace(r134a_table, fluid="   ")

        bad_sat = replace(r134a_table.saturation, rho_liq_kg_m3=(0.0,) * 15)
        with pytest.raises(OfflineTableError):
            replace(r134a_table, saturation=bad_sat)

        bad_dt = replace(
            r134a_table.subcooled_liquid,
            delta_t_k=(1.0, *r134a_table.subcooled_liquid.delta_t_k[1:]),
        )
        with pytest.raises(OfflineTableError):
            replace(r134a_table, subcooled_liquid=bad_dt)

        bad_nan = replace(
            r134a_table.saturation,
            h_vap_j_kg=(math.nan, *r134a_table.saturation.h_vap_j_kg[1:]),
        )
        with pytest.raises(OfflineTableError):
            replace(r134a_table, saturation=bad_nan)


class TestPhaseGuardTwoPhaseAndSerialization:
    def test_r134a_saturation_guard_band(self, r134a_table: OfflineFluidTableSI) -> None:
        p = 600_000.0
        sat = offline_saturation_from_pressure_si(r134a_table, p)
        t_near = sat.t_dew_k + 0.005

        with pytest.raises(OfflineTableError):
            offline_state_from_pt_si(r134a_table, p, t_near)

        liq = offline_state_from_pt_si(r134a_table, p, t_near, expected_phase=ExpectedPhase.LIQUID)
        assert liq.phase is PhaseRegion.SUBCOOLED_LIQUID
        assert liq.t_k == pytest.approx(sat.t_bubble_k - SATURATION_GUARD_K)
        assert len(liq.warnings) == 1

        vap = offline_state_from_pt_si(r134a_table, p, t_near, expected_phase=ExpectedPhase.VAPOR)
        assert vap.phase is PhaseRegion.SUPERHEATED_VAPOR
        assert vap.t_k == pytest.approx(sat.t_dew_k + SATURATION_GUARD_K)
        assert len(vap.warnings) == 1

    def test_r407c_two_phase_inside_glide(self, r407c_table: OfflineFluidTableSI) -> None:
        p = 600_000.0
        sat = offline_saturation_from_pressure_si(r407c_table, p)
        assert sat.glide_k > 1.0
        t_mid = sat.t_bubble_k + 0.4 * sat.glide_k

        st = offline_state_from_pt_si(r407c_table, p, t_mid)
        assert st.phase is PhaseRegion.TWO_PHASE
        assert st.quality == pytest.approx(0.4, abs=1e-9)
        assert st.mu_pa_s is None
        expected_rho = 1.0 / (0.6 / sat.rho_liq_kg_m3 + 0.4 / sat.rho_vap_kg_m3)
        assert st.rho_kg_m3 == pytest.approx(expected_rho, rel=1e-12)
        assert st.h_j_kg == pytest.approx(0.6 * sat.h_liq_j_kg + 0.4 * sat.h_vap_j_kg, rel=1e-12)

    def test_json_round_trip_and_invalid_payload(self, r134a_table: OfflineFluidTableSI) -> None:
        raw_json = json.dumps(offline_table_to_dict(r134a_table))
        restored = offline_table_from_dict(json.loads(raw_json))
        assert restored == r134a_table

        with pytest.raises(OfflineTableError):
            offline_table_from_dict({"fluid": "R134a"})
        with pytest.raises(OfflineTableError):
            offline_table_from_dict("not-a-dict")  # type: ignore[arg-type]