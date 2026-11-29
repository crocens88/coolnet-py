from __future__ import annotations

import contextlib
import gc
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path
from tkinter import ttk

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.core.thermal_insulation import get_insulation_presets_si
from coolnet.project.element_params import (
    CompressorDischargeMode,
    EdgeEngineeringParamsSI,
    EdgeHeatGainMode,
    EvaporatorCapacityMode,
    JunctionFittingKind,
    NodeDeviceKind,
    NodeEngineeringParamsSI,
    RiserConfigurationMode,
    ValveFunctionKind,
    ValveNodeLossMode,
    ZoneEngineeringParamsSI,
    default_node_params_for_kind,
)
from coolnet.project.models import DisplayPreferencesSI
from coolnet.ui.engineering_cards import EngineeringCardsError, EngineeringCardsSection


@pytest.fixture(scope="module")
def local_tk_root() -> Iterator[tk.Tk]:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    try:
        yield root
    finally:
        with contextlib.suppress(tk.TclError):
            root.destroy()
        gc.collect()


def _assert_widget_tree_ascii(widget: tk.Misc) -> None:
    for child in widget.winfo_children():
        with contextlib.suppress(tk.TclError):
            txt = str(child.cget("text"))
            assert all(ord(ch) < 128 for ch in txt), f"Non-ASCII widget text: {txt!r}"
        if isinstance(child, ttk.Combobox):
            for val in child["values"]:
                s_val = str(val)
                assert all(ord(ch) < 128 for ch in s_val), f"Non-ASCII combo option: {s_val!r}"
        _assert_widget_tree_ascii(child)


def test_source_files_are_pure_ascii() -> None:
    for rel in ("src/coolnet/ui/engineering_cards.py", "tests/test_engineering_cards.py"):
        content = Path(rel).read_text(encoding="utf-8")
        assert all(ord(ch) < 128 for ch in content), f"Non-ASCII character in {rel}"


def test_zone_roundtrip_celsius_to_kelvin_and_preserve_unedited(local_tk_root: tk.Tk) -> None:
    section = EngineeringCardsSection(local_tk_root)
    try:
        prefs_c = DisplayPreferencesSI(temperature_unit="\u00b0C", temp_delta_unit="K")
        base = ZoneEngineeringParamsSI(
            ambient_temp_k=295.15,
            ambient_rh=0.55,
            ambient_air_velocity_m_s=0.2,
            simultaneity_factor=0.9,
            liquid_supply_t_cond_sat_k=310.15,
            liquid_supply_subcooling_k=3.0,
            room_volume_m3=275.5,
            equipment_extra_charge_kg=4.25,
            has_leak_detection=True,
        )
        section.bind_zone(base, prefs_c)
        assert section.layout_key == ("zone", "")
        _assert_widget_tree_ascii(section)

        section.set_field_value("ambient_temp_k", "32.0")
        section.set_field_value("ambient_rh", "0.72")
        section.set_field_value("ambient_air_velocity_m_s", "1.5")
        section.set_field_value("simultaneity_factor", "0.80")
        section.set_field_value("liquid_supply_t_cond_sat_k", "42.0")
        section.set_field_value("liquid_supply_subcooling_k", "5.5")

        built = section.build_zone_params(base, prefs_c)
        assert built.ambient_temp_k == pytest.approx(305.15)
        assert built.ambient_rh == pytest.approx(0.72)
        assert built.ambient_air_velocity_m_s == pytest.approx(1.5)
        assert built.simultaneity_factor == pytest.approx(0.80)
        assert built.liquid_supply_t_cond_sat_k == pytest.approx(315.15)
        assert built.liquid_supply_subcooling_k == pytest.approx(5.5)
        assert built.room_volume_m3 == pytest.approx(275.5)
        assert built.equipment_extra_charge_kg == pytest.approx(4.25)
        assert built.has_leak_detection is True

        section.set_field_value("liquid_supply_t_cond_sat_k", "")
        built_opt = section.build_zone_params(base, prefs_c)
        assert built_opt.liquid_supply_t_cond_sat_k is None
    finally:
        section.destroy()


def test_node_switching_all_five_device_kinds_and_build(local_tk_root: tk.Tk) -> None:
    structure_events: list[tuple[str, str]] = []
    section = EngineeringCardsSection(
        local_tk_root,
        on_structure_changed=lambda: structure_events.append(section.layout_key),
    )
    try:
        prefs = DisplayPreferencesSI(temperature_unit="\u00b0C", power_unit="kW")
        section.bind_node(default_node_params_for_kind(NodeDeviceKind.NONE), prefs)
        assert section.layout_key == ("node", "none")
        built_none = section.build_node_params(None, prefs)
        assert built_none.device_kind == NodeDeviceKind.NONE

        section.set_field_value("device_kind", "evaporator")
        assert section.layout_key == ("node", "evaporator")
        assert structure_events[-1] == ("node", "evaporator")
        section.set_field_value("is_enabled", False)
        section.set_field_value("capacity_mode", "direct_mass_flow")
        section.set_field_value("cooling_capacity_w", "12.5")
        section.set_field_value("t_evap_sat_k", "-8.0")
        section.set_field_value("useful_superheat_k", "7.0")
        section.set_field_value("min_load_fraction", "0.4")
        ev_res = section.build_node_params(None, prefs)
        assert ev_res.device_kind == NodeDeviceKind.EVAPORATOR
        assert ev_res.evaporator is not None
        assert ev_res.evaporator.is_enabled is False
        assert ev_res.evaporator.capacity_mode == EvaporatorCapacityMode.DIRECT_MASS_FLOW
        assert ev_res.evaporator.cooling_capacity_w == pytest.approx(12_500.0)
        assert ev_res.evaporator.t_evap_sat_k == pytest.approx(265.15)
        assert ev_res.evaporator.useful_superheat_k == pytest.approx(7.0)
        assert ev_res.evaporator.min_load_fraction == pytest.approx(0.4)
        _assert_widget_tree_ascii(section)

        section.set_field_value("device_kind", "compressor")
        assert section.layout_key == ("node", "compressor")
        section.set_field_value("discharge_mode", "direct_temp")
        section.set_field_value("discharge_temp_k", "90.0")
        section.set_field_value("isentropic_efficiency", "0.74")
        section.set_field_value("min_capacity_fraction", "0.25")
        cp_res = section.build_node_params(None, prefs)
        assert cp_res.device_kind == NodeDeviceKind.COMPRESSOR
        assert cp_res.compressor is not None
        assert cp_res.compressor.discharge_mode == CompressorDischargeMode.DIRECT_TEMP
        assert cp_res.compressor.discharge_temp_k == pytest.approx(363.15)
        assert cp_res.compressor.isentropic_efficiency == pytest.approx(0.74)
        assert cp_res.compressor.min_capacity_fraction == pytest.approx(0.25)
        _assert_widget_tree_ascii(section)

        section.set_field_value("device_kind", "condenser")
        assert section.layout_key == ("node", "condenser")
        section.set_field_value("is_transcritical_gas_cooler", True)
        section.set_field_value("t_cond_sat_k", "38.0")
        section.set_field_value("subcooling_k", "3.5")
        section.set_field_value("outlet_temp_k", "34.0")
        cd_res = section.build_node_params(None, prefs)
        assert cd_res.device_kind == NodeDeviceKind.CONDENSER
        assert cd_res.condenser is not None
        assert cd_res.condenser.is_transcritical_gas_cooler is True
        assert cd_res.condenser.t_cond_sat_k == pytest.approx(311.15)
        assert cd_res.condenser.subcooling_k == pytest.approx(3.5)
        assert cd_res.condenser.outlet_temp_k == pytest.approx(307.15)
        _assert_widget_tree_ascii(section)

        section.set_field_value("device_kind", "junction")
        assert section.layout_key == ("node", "junction")
        section.set_field_value("junction_kind", "tee_reducing")
        section.set_field_value("reducer_cone_angle_deg", "45.0")
        section.set_field_value("auto_area_change_loss", False)
        section.set_field_value("extra_zeta", "0.85")
        jn_res = section.build_node_params(None, prefs)
        assert jn_res.device_kind == NodeDeviceKind.JUNCTION
        assert jn_res.junction is not None
        assert jn_res.junction.junction_kind == JunctionFittingKind.TEE_REDUCING
        assert jn_res.junction.reducer_cone_angle_deg == pytest.approx(45.0)
        assert jn_res.junction.auto_area_change_loss is False
        assert jn_res.junction.extra_zeta == pytest.approx(0.85)
        _assert_widget_tree_ascii(section)

        section.set_field_value("device_kind", "valve")
        assert section.layout_key == ("node", "valve")
        section.set_field_value("valve_function", "solenoid")
        section.set_field_value("loss_mode", "zeta")
        section.set_field_value("kv_m3_h", "6.4")
        section.set_field_value("zeta", "3.2")
        section.set_field_value("leq_over_d", "42.0")
        section.set_field_value("is_open", True)
        vl_res = section.build_node_params(None, prefs)
        assert vl_res.device_kind == NodeDeviceKind.VALVE
        assert vl_res.valve is not None
        assert vl_res.valve.valve_function == ValveFunctionKind.SOLENOID
        assert vl_res.valve.loss_mode == ValveNodeLossMode.ZETA
        assert vl_res.valve.kv_m3_h == pytest.approx(6.4)
        assert vl_res.valve.zeta == pytest.approx(3.2)
        assert vl_res.valve.leq_over_d == pytest.approx(42.0)
        assert vl_res.valve.is_open is True
        _assert_widget_tree_ascii(section)
    finally:
        section.destroy()


def test_edge_lock_riser_insulation_mm_to_m_and_presets(local_tk_root: tk.Tk) -> None:
    section = EngineeringCardsSection(local_tk_root)
    try:
        prefs_mm = DisplayPreferencesSI(diameter_unit="mm")
        base_edge = EdgeEngineeringParamsSI(ambient_temp_k_override=301.15)
        section.bind_edge(base_edge, prefs_mm)
        assert section.layout_key == ("edge", "")
        _assert_widget_tree_ascii(section)

        presets = get_insulation_presets_si()
        pir_preset = next(p for p in presets if p.preset_id == "pir_pur_foam")

        section.set_field_value("lock_diameter", True)
        section.set_field_value("riser_mode", "double_riser")
        section.set_field_value("heat_gain_mode", "insulation_calc")
        section.set_field_value("insulation_preset_id", pir_preset.preset_id)
        section.set_field_value("insulation_thickness_m", "32.0")

        built = section.build_edge_params(base_edge, prefs_mm)
        assert built.lock_diameter is True
        assert built.riser_mode == RiserConfigurationMode.DOUBLE_RISER
        assert built.heat_gain_mode == EdgeHeatGainMode.INSULATION_CALC
        assert built.insulation_preset_id == "pir_pur_foam"
        assert built.insulation_thickness_m == pytest.approx(0.032)
        assert built.insulation_conductivity_w_m_k == pytest.approx(
            pir_preset.thermal_conductivity_w_m_k
        )
        assert built.ambient_temp_k_override == pytest.approx(301.15)
    finally:
        section.destroy()


def test_in_place_widget_identity_across_rebind_and_preferences_changed(
    local_tk_root: tk.Tk,
) -> None:
    section = EngineeringCardsSection(local_tk_root)
    try:
        prefs_c = DisplayPreferencesSI(
            temperature_unit="\u00b0C",
            power_unit="kW",
            diameter_unit="mm",
        )
        prefs_k = DisplayPreferencesSI(
            temperature_unit="K",
            power_unit="W",
            diameter_unit="m",
        )

        section.bind_zone(ZoneEngineeringParamsSI(ambient_temp_k=298.15), prefs_c)
        zone_ids_before = {k: id(w) for k, w in section.field_widgets.items()}
        assert len(zone_ids_before) == 6
        section.bind_zone(ZoneEngineeringParamsSI(ambient_temp_k=303.15, ambient_rh=0.75), prefs_c)
        assert {k: id(w) for k, w in section.field_widgets.items()} == zone_ids_before
        section.on_preferences_changed(prefs_c, prefs_k)
        assert {k: id(w) for k, w in section.field_widgets.items()} == zone_ids_before
        assert section.quantity_buffers["ambient_temp_k"].unit_symbol == "K"

        evap_a = default_node_params_for_kind(NodeDeviceKind.EVAPORATOR)
        assert evap_a.evaporator is not None
        evap_b = NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.EVAPORATOR,
            evaporator=evap_a.evaporator.__class__(cooling_capacity_w=8200.0),
        )
        section.bind_node(evap_a, prefs_c)
        node_ids_before = {k: id(w) for k, w in section.field_widgets.items()}
        section.bind_node(evap_b, prefs_c)
        assert {k: id(w) for k, w in section.field_widgets.items()} == node_ids_before
        section.on_preferences_changed(prefs_c, prefs_k)
        assert {k: id(w) for k, w in section.field_widgets.items()} == node_ids_before
        assert section.quantity_buffers["cooling_capacity_w"].unit_symbol == "W"

        section.bind_edge(EdgeEngineeringParamsSI(insulation_thickness_m=0.019), prefs_c)
        edge_ids_before = {k: id(w) for k, w in section.field_widgets.items()}
        section.bind_edge(
            EdgeEngineeringParamsSI(lock_diameter=True, insulation_thickness_m=0.025),
            prefs_c,
        )
        assert {k: id(w) for k, w in section.field_widgets.items()} == edge_ids_before
        section.on_preferences_changed(prefs_c, prefs_k)
        assert {k: id(w) for k, w in section.field_widgets.items()} == edge_ids_before
        assert section.quantity_buffers["insulation_thickness_m"].unit_symbol == "m"
    finally:
        section.destroy()


def test_invalid_inputs_raise_engineering_cards_error_ascii(local_tk_root: tk.Tk) -> None:
    section = EngineeringCardsSection(local_tk_root)
    try:
        prefs = DisplayPreferencesSI()
        section.bind_zone(None, prefs)
        section.set_field_value("ambient_rh", "1.5")
        with pytest.raises(EngineeringCardsError) as exc_rh:
            section.build_zone_params(None, prefs)
        assert all(ord(ch) < 128 for ch in str(exc_rh.value))

        section.set_field_value("ambient_rh", "0.0")
        with pytest.raises(EngineeringCardsError):
            section.build_zone_params(None, prefs)

        section.bind_zone(None, prefs)
        section.set_field_value("ambient_temp_k", "abc_nie_liczba")
        with pytest.raises(EngineeringCardsError) as exc_txt:
            section.build_zone_params(None, prefs)
        assert all(ord(ch) < 128 for ch in str(exc_txt.value))

        section.bind_node(default_node_params_for_kind(NodeDeviceKind.COMPRESSOR), prefs)
        section.set_field_value("isentropic_efficiency", "0.1")
        with pytest.raises(EngineeringCardsError) as exc_eta:
            section.build_node_params(None, prefs)
        assert all(ord(ch) < 128 for ch in str(exc_eta.value))

        with pytest.raises(EngineeringCardsError):
            section.set_field_value("nieistniejace_pole", "123")
    finally:
        section.destroy()


@settings(max_examples=25, deadline=None)
@given(
    thick_mm=st.floats(min_value=0.0, max_value=200.0, allow_nan=False, allow_infinity=False),
    lam=st.floats(min_value=0.015, max_value=0.20, allow_nan=False, allow_infinity=False),
)
def test_edge_insulation_zero_drift_property(
    local_tk_root: tk.Tk,
    thick_mm: float,
    lam: float,
) -> None:
    section = EngineeringCardsSection(local_tk_root)
    try:
        prefs_mm = DisplayPreferencesSI(diameter_unit="mm")
        prefs_m = DisplayPreferencesSI(diameter_unit="m")
        exact_thick_m = thick_mm / 1000.0
        base = EdgeEngineeringParamsSI(
            insulation_thickness_m=exact_thick_m,
            insulation_conductivity_w_m_k=lam,
        )
        section.bind_edge(base, prefs_mm)
        section.on_preferences_changed(prefs_mm, prefs_m)
        built = section.build_edge_params(base, prefs_m)
        assert built.insulation_thickness_m == exact_thick_m
        assert built.insulation_conductivity_w_m_k == lam
    finally:
        section.destroy()