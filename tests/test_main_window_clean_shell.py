from __future__ import annotations

import tkinter as tk

import pytest

from coolnet.ui.main_window import CoolNetMainWindow, MainWindowError
from coolnet.ui.module_panels import WORKBENCH_MODULE_KEYS


def _make_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()
    return root


def test_workbench_module_keys_reduced_to_three() -> None:
    assert WORKBENCH_MODULE_KEYS == ("network", "quick_pipe", "fluid")


def test_main_window_clean_shell_defaults_and_switching() -> None:
    root = _make_root()
    try:
        win = CoolNetMainWindow(root, enable_background_timers=False)
        assert win.active_module_key == "network"

        for module_key in ("quick_pipe", "fluid", "network"):
            win.switch_module(module_key)
            assert win.active_module_key == module_key

        for removed_key in ("start", "bom", "opex", "compliance", "fittings", "unknown"):
            with pytest.raises(MainWindowError):
                win.switch_module(removed_key)

        for removed_attr in (
            "start_panel",
            "bom_panel",
            "opex_panel",
            "compliance_panel",
            "fittings_panel",
        ):
            assert not hasattr(win, removed_attr)

        for kept_attr in (
            "canvas_widget",
            "inspector_panel",
            "bottom_tables_panel",
            "quick_pipe_panel",
            "fluid_panel",
            "load_zone_underlay",
            "toggle_zone_underlay_visibility",
            "set_zone_underlay_opacity",
            "remove_zone_underlay",
            "start_underlay_calibration_tool",
            "start_measure_ruler_tool",
            "calibrate_zone_underlay_from_points",
            "apply_ruler_length_to_selected_edge",
        ):
            assert hasattr(win, kept_attr)
    finally:
        root.destroy()