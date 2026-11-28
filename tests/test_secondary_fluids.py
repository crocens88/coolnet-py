"""Testy jednostkowe dla modułu coolnet.core.secondary_fluids."""

import math

import pytest

from coolnet.core.secondary_fluids import (
    FREEZE_MARGIN_WARN_K,
    GLYCOL_MASS_FRACTION_MAX,
    RHO_MEG_20C_KG_M3,
    RHO_MPG_20C_KG_M3,
    RHO_WATER_20C_KG_M3,
    WATER_CRIT_PRESSURE_PA,
    WATER_FREEZE_TEMP_K,
    SecondaryFluidError,
    SecondaryFluidType,
    clear_secondary_fluid_cache,
    glycol_volume_to_mass_fraction,
    mass_flow_from_heat_power_si,
    resolve_secondary_fluid_type,
    secondary_fluid_state_si,
)


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    clear_secondary_fluid_cache()


class TestResolveSecondaryFluidType:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (SecondaryFluidType.WATER, SecondaryFluidType.WATER),
            ("water", SecondaryFluidType.WATER),
            (" Woda ", SecondaryFluidType.WATER),
            ("H2O", SecondaryFluidType.WATER),
            ("R718", SecondaryFluidType.WATER),
            ("MEG", SecondaryFluidType.ETHYLENE_GLYCOL),
            ("eg", SecondaryFluidType.ETHYLENE_GLYCOL),
            ("ethylene_glycol", SecondaryFluidType.ETHYLENE_GLYCOL),
            ("glikol_etylenowy", SecondaryFluidType.ETHYLENE_GLYCOL),
            ("MPG", SecondaryFluidType.PROPYLENE_GLYCOL),
            ("pg", SecondaryFluidType.PROPYLENE_GLYCOL),
            ("propylene_glycol", SecondaryFluidType.PROPYLENE_GLYCOL),
            ("glikol_propylenowy", SecondaryFluidType.PROPYLENE_GLYCOL),
        ],
    )
    def test_valid_aliases(
        self, raw: SecondaryFluidType | str, expected: SecondaryFluidType
    ) -> None:
        assert resolve_secondary_fluid_type(raw) is expected

    @pytest.mark.parametrize("invalid", ["", "brine", "CaCl2", "R410A", "123"])
    def test_invalid_aliases(self, invalid: str) -> None:
        with pytest.raises(SecondaryFluidError):
            resolve_secondary_fluid_type(invalid)


class TestWaterState:
    @pytest.mark.parametrize("alias", ["water", "woda", "R718"])
    def test_water_properties_at_20c_1atm(self, alias: str) -> None:
        state = secondary_fluid_state_si(alias, p_abs_pa=101_325.0, t_k=293.15)
        assert state.carrier is SecondaryFluidType.WATER
        assert state.mass_fraction == 0.0
        assert state.rho_kg_m3 == pytest.approx(998.2, rel=1e-3)
        assert state.mu_pa_s == pytest.approx(1.002e-3, rel=1e-2)
        assert state.cp_j_kg_k == pytest.approx(4184.0, rel=1e-2)
        assert state.t_freeze_k == WATER_FREEZE_TEMP_K
        assert state.freeze_margin_k == pytest.approx(20.0, abs=1e-3)
        assert state.t_boil_k == pytest.approx(373.12, abs=0.1)
        assert state.warnings == ()

    def test_water_rejects_nonzero_mass_fraction(self) -> None:
        with pytest.raises(SecondaryFluidError):
            secondary_fluid_state_si("water", p_abs_pa=101_325.0, t_k=293.15, mass_fraction=0.1)

    @pytest.mark.parametrize("t_k", [273.15, 270.0])
    def test_water_freezing_error(self, t_k: float) -> None:
        with pytest.raises(SecondaryFluidError):
            secondary_fluid_state_si("water", p_abs_pa=101_325.0, t_k=t_k)

    def test_water_low_freeze_margin_warning(self) -> None:
        state = secondary_fluid_state_si("water", p_abs_pa=101_325.0, t_k=275.15)
        assert 0.0 < state.freeze_margin_k < FREEZE_MARGIN_WARN_K
        assert len(state.warnings) == 1

    def test_water_boiling_at_1atm_and_liquid_at_3bar(self) -> None:
        with pytest.raises(SecondaryFluidError):
            secondary_fluid_state_si("water", p_abs_pa=101_325.0, t_k=374.15)

        pressurized = secondary_fluid_state_si("water", p_abs_pa=300_000.0, t_k=388.15)
        assert pressurized.t_boil_k is not None
        assert pressurized.t_boil_k > 388.15
        assert pressurized.rho_kg_m3 > 900.0

    def test_water_supercritical_pressure_handling(self) -> None:
        state = secondary_fluid_state_si("water", p_abs_pa=WATER_CRIT_PRESSURE_PA, t_k=350.0)
        assert state.t_boil_k is None

        with pytest.raises(SecondaryFluidError):
            secondary_fluid_state_si("water", p_abs_pa=WATER_CRIT_PRESSURE_PA, t_k=647.1)


class TestGlycolStates:
    @pytest.mark.parametrize(
        "carrier",
        [SecondaryFluidType.ETHYLENE_GLYCOL, SecondaryFluidType.PROPYLENE_GLYCOL],
    )
    def test_glycol_negative_temperature_properties(self, carrier: SecondaryFluidType) -> None:
        state = secondary_fluid_state_si(
            carrier,
            p_abs_pa=200_000.0,
            t_k=263.15,
            mass_fraction=0.35,
        )
        assert state.carrier is carrier
        assert state.mass_fraction == pytest.approx(0.35)
        assert state.rho_kg_m3 > 1000.0
        assert state.mu_pa_s > 1e-3
        assert state.cp_j_kg_k > 3000.0
        assert state.t_freeze_k < 263.15
        assert state.freeze_margin_k > 0.0

    @pytest.mark.parametrize(
        "carrier",
        [SecondaryFluidType.ETHYLENE_GLYCOL, SecondaryFluidType.PROPYLENE_GLYCOL],
    )
    @pytest.mark.parametrize("w_g", [-0.1, 0.0, 0.6001, 0.75])
    def test_glycol_invalid_mass_fraction(
        self,
        carrier: SecondaryFluidType,
        w_g: float,
    ) -> None:
        with pytest.raises(SecondaryFluidError):
            secondary_fluid_state_si(carrier, p_abs_pa=200_000.0, t_k=293.15, mass_fraction=w_g)

    @pytest.mark.parametrize(
        "carrier",
        [SecondaryFluidType.ETHYLENE_GLYCOL, SecondaryFluidType.PROPYLENE_GLYCOL],
    )
    def test_glycol_accepts_max_mass_fraction_boundary(
        self,
        carrier: SecondaryFluidType,
    ) -> None:
        state = secondary_fluid_state_si(
            carrier,
            p_abs_pa=200_000.0,
            t_k=273.15,
            mass_fraction=GLYCOL_MASS_FRACTION_MAX,
        )
        assert state.mass_fraction == pytest.approx(GLYCOL_MASS_FRACTION_MAX)

    @pytest.mark.parametrize(
        "carrier",
        [SecondaryFluidType.ETHYLENE_GLYCOL, SecondaryFluidType.PROPYLENE_GLYCOL],
    )
    def test_glycol_freezing_error_and_low_margin_warning(
        self,
        carrier: SecondaryFluidType,
    ) -> None:
        ref = secondary_fluid_state_si(
            carrier,
            p_abs_pa=200_000.0,
            t_k=293.15,
            mass_fraction=0.35,
        )
        with pytest.raises(SecondaryFluidError):
            secondary_fluid_state_si(
                carrier,
                p_abs_pa=200_000.0,
                t_k=ref.t_freeze_k,
                mass_fraction=0.35,
            )

        near_freeze = secondary_fluid_state_si(
            carrier,
            p_abs_pa=200_000.0,
            t_k=ref.t_freeze_k + 2.0,
            mass_fraction=0.35,
        )
        assert 0.0 < near_freeze.freeze_margin_k < FREEZE_MARGIN_WARN_K
        assert len(near_freeze.warnings) == 1

    @pytest.mark.parametrize(
        "carrier",
        [SecondaryFluidType.ETHYLENE_GLYCOL, SecondaryFluidType.PROPYLENE_GLYCOL],
    )
    def test_glycol_raoult_boiling_pressure_dependence(
        self,
        carrier: SecondaryFluidType,
    ) -> None:
        t_92c_k = 365.15
        with pytest.raises(SecondaryFluidError):
            secondary_fluid_state_si(
                carrier,
                p_abs_pa=50_000.0,
                t_k=t_92c_k,
                mass_fraction=0.35,
            )

        ok_state = secondary_fluid_state_si(
            carrier,
            p_abs_pa=300_000.0,
            t_k=t_92c_k,
            mass_fraction=0.35,
        )
        assert ok_state.t_boil_k is not None
        assert ok_state.t_boil_k > t_92c_k


class TestVolumeToMassFraction:
    @pytest.mark.parametrize(
        ("carrier", "rho_g"),
        [
            (SecondaryFluidType.ETHYLENE_GLYCOL, RHO_MEG_20C_KG_M3),
            (SecondaryFluidType.PROPYLENE_GLYCOL, RHO_MPG_20C_KG_M3),
        ],
    )
    def test_volume_to_mass_fraction_values(
        self,
        carrier: SecondaryFluidType,
        rho_g: float,
    ) -> None:
        phi = 0.35
        expected = (phi * rho_g) / (phi * rho_g + (1.0 - phi) * RHO_WATER_20C_KG_M3)
        result = glycol_volume_to_mass_fraction(carrier, phi)
        assert result == pytest.approx(expected, rel=1e-12)
        assert result > phi

    def test_volume_to_mass_fraction_rejects_water_and_bounds(self) -> None:
        with pytest.raises(SecondaryFluidError):
            glycol_volume_to_mass_fraction("water", 0.30)

        for bad_phi in (0.0, -0.2, 1.0, 1.2, math.nan, math.inf, True):
            with pytest.raises(SecondaryFluidError):
                glycol_volume_to_mass_fraction("MEG", bad_phi)

        # Dla MEG przy phi=0.58 ułamek masowy przekracza 0.60
        with pytest.raises(SecondaryFluidError):
            glycol_volume_to_mass_fraction("MEG", 0.58)


class TestMassFlowFromHeatPower:
    def test_formula_and_zero_power(self) -> None:
        m_dot = mass_flow_from_heat_power_si(
            heat_power_w=20_920.0,
            cp_j_kg_k=4184.0,
            temp_delta_k=5.0,
        )
        assert m_dot == pytest.approx(1.0, rel=1e-12)
        assert mass_flow_from_heat_power_si(0.0, 4184.0, 5.0) == 0.0

    @pytest.mark.parametrize(
        ("q_w", "cp", "dt"),
        [
            (-100.0, 4184.0, 5.0),
            (1000.0, 0.0, 5.0),
            (1000.0, -4184.0, 5.0),
            (1000.0, 4184.0, 0.0),
            (1000.0, 4184.0, -2.0),
            (math.nan, 4184.0, 5.0),
            (1000.0, math.inf, 5.0),
            (True, 4184.0, 5.0),
        ],
    )
    def test_invalid_inputs(self, q_w: float, cp: float, dt: float) -> None:
        with pytest.raises(SecondaryFluidError):
            mass_flow_from_heat_power_si(q_w, cp, dt)


class TestSessionCacheAndValidation:
    def test_cache_hit_after_discretization_and_clear(self) -> None:
        state_1 = secondary_fluid_state_si("water", p_abs_pa=101_325.01, t_k=293.15001)
        state_2 = secondary_fluid_state_si("woda", p_abs_pa=101_325.04, t_k=293.15004)
        assert state_1 is state_2

        clear_secondary_fluid_cache()
        state_3 = secondary_fluid_state_si("water", p_abs_pa=101_325.01, t_k=293.15001)
        assert state_3 is not state_1
        assert state_3 == state_1

    @pytest.mark.parametrize(
        ("p_pa", "t_k"),
        [
            (0.0, 293.15),
            (-1000.0, 293.15),
            (math.nan, 293.15),
            (101_325.0, math.inf),
            (True, 293.15),
        ],
    )
    def test_invalid_pressure_or_temperature(self, p_pa: float, t_k: float) -> None:
        with pytest.raises(SecondaryFluidError):
            secondary_fluid_state_si("water", p_abs_pa=p_pa, t_k=t_k)
