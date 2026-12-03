from __future__ import annotations

import tkinter as tk
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace

import pytest

from coolnet.project.element_params import (
    EdgeEngineeringParamsSI,
    EvaporatorParamsSI,
    NodeDeviceKind,
    NodeEngineeringParamsSI,
    RiserConfigurationMode,
    ZoneEngineeringParamsSI,
)
from coolnet.project.models import DisplayPreferencesSI
from coolnet.ui import engineering_cards as cards_mod
from coolnet.ui.engineering_cards import EngineeringCardsSection


@contextmanager
def _headless_root() -> Iterator[tk.Tk]:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Brak srodowiska Tk: {exc}")
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()


def test_zone_card_clean_fields_and_roundtrip() -> None:
    prefs = DisplayPreferencesSI()
    with _headless_root() as root:
        section = EngineeringCardsSection(root)
        section.bind_zone(ZoneEngineeringParamsSI(), prefs)

        widget_keys = set(section.field_widgets.keys())
        assert not any(k.startswith("ambient_") for k in widget_keys)
        assert not any(k.startswith("room_volume_") for k in widget_keys)
        assert widget_keys == {
            "simultaneity_factor",
            "liquid_supply_p_high_pa",
            "liquid_supply_t_cond_sat_k",
            "liquid_supply_subcooling_k",
            "liquid_supply_t_k",
        }

        alt_prefs = replace(prefs, temperature_unit="K", pressure_unit="kPa(a)")
        section.on_preferences_changed(prefs, alt_prefs)
        assert section.quantity_buffers["liquid_supply_p_high_pa"].unit_symbol == "kPa(a)"
        assert section.quantity_buffers["liquid_supply_t_k"].unit_symbol == "K"
        built_empty = section.build_zone_params(None, alt_prefs)
        assert built_empty.liquid_supply_p_high_pa is None
        assert built_empty.liquid_supply_t_k is None
        section.on_preferences_changed(alt_prefs, prefs)
        assert section.quantity_buffers["liquid_supply_p_high_pa"].unit_symbol == "bar(a)"

        section.set_field_value("simultaneity_factor", "0.85")
        section.set_field_value("liquid_supply_p_high_pa", "15.0")
        section.set_field_value("liquid_supply_t_cond_sat_k", "42.0")
        section.set_field_value("liquid_supply_subcooling_k", "4.0")
        section.set_field_value("liquid_supply_t_k", "38.0")

        built = section.build_zone_params(None, prefs)
        assert built.simultaneity_factor == pytest.approx(0.85)
        assert built.liquid_supply_p_high_pa is not None
        assert built.liquid_supply_p_high_pa > 0.0
        assert built.liquid_supply_t_cond_sat_k == pytest.approx(315.15, abs=0.05)
        assert built.liquid_supply_subcooling_k == pytest.approx(4.0, abs=0.05)
        assert built.liquid_supply_t_k == pytest.approx(311.15, abs=0.05)

        section.bind_zone(built, prefs)
        rebuilt = section.build_zone_params(built, prefs)
        assert rebuilt.simultaneity_factor == pytest.approx(0.85)
        assert rebuilt.liquid_supply_p_high_pa == pytest.approx(built.liquid_supply_p_high_pa)
        assert rebuilt.liquid_supply_t_cond_sat_k == pytest.approx(
            built.liquid_supply_t_cond_sat_k
        )
        assert rebuilt.liquid_supply_subcooling_k == pytest.approx(
            built.liquid_supply_subcooling_k
        )
        assert rebuilt.liquid_supply_t_k == pytest.approx(built.liquid_supply_t_k)


def test_edge_card_clean_fields_and_roundtrip() -> None:
    prefs = DisplayPreferencesSI()
    with _headless_root() as root:
        section = EngineeringCardsSection(root)
        seed = EdgeEngineeringParamsSI(
            lock_diameter=False,
            riser_mode=RiserConfigurationMode.SINGLE,
            auxiliary_riser_pipe=None,
        )
        section.bind_edge(seed, prefs)

        widget_keys = set(section.field_widgets.keys())
        assert not any(k.startswith("insulation_") for k in widget_keys)
        assert "heat_gain_mode" not in widget_keys
        assert widget_keys == {"lock_diameter", "riser_mode"}

        section.set_field_value("lock_diameter", True)
        section.set_field_value("riser_mode", RiserConfigurationMode.DOUBLE_RISER.value)

        built = section.build_edge_params(seed, prefs)
        assert built.lock_diameter is True
        assert built.riser_mode == RiserConfigurationMode.DOUBLE_RISER
        assert built.auxiliary_riser_pipe == seed.auxiliary_riser_pipe

        section.bind_edge(built, prefs)
        rebuilt = section.build_edge_params(built, prefs)
        assert rebuilt.lock_diameter is True
        assert rebuilt.riser_mode == RiserConfigurationMode.DOUBLE_RISER


def test_node_card_evaporator_roundtrip() -> None:
    prefs = DisplayPreferencesSI()
    with _headless_root() as root:
        section = EngineeringCardsSection(root)
        seed = NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.EVAPORATOR,
            evaporator=EvaporatorParamsSI(),
        )
        section.bind_node(seed, prefs)
        built = section.build_node_params(seed, prefs)
        assert built.device_kind == NodeDeviceKind.EVAPORATOR
        assert built.evaporator is not None


def test_no_thermal_insulation_symbols_in_module() -> None:
    assert not hasattr(cards_mod, "get_insulation_presets_si")
    assert not hasattr(cards_mod, "InsulationMaterialPresetSI")
    assert not hasattr(cards_mod, "EdgeHeatGainMode")