from __future__ import annotations

import tkinter as tk
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from coolnet.project.models import ProjectUnderlaySI
from coolnet.ui.main_window import CoolNetMainWindow
from coolnet.ui.underlay_renderer import UnderlayRenderStatus


def _create_tk_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Brak ekranu Tk: {exc}")
    root.withdraw()
    return root


def _make_sample_png(path: Path, size: tuple[int, int] = (240, 160)) -> Path:
    img = Image.new("RGB", size, color=(60, 120, 180))
    img.save(path, format="PNG")
    return path


def _active_zone(win: CoolNetMainWindow):
    zone_id = win.session.active_zone_id
    assert zone_id is not None
    for zone in win.session.project.zones:
        if zone.zone_id == zone_id:
            return zone
    raise AssertionError("Brak aktywnej strefy w projekcie.")


def test_underlay_load_visibility_opacity_remove_and_undo_redo(tmp_path: Path) -> None:
    root = _create_tk_root()
    win: CoolNetMainWindow | None = None
    try:
        png_path = _make_sample_png(tmp_path / "plan_hali.png")
        win = CoolNetMainWindow(root, enable_background_timers=False)
        win.pack(fill=tk.BOTH, expand=True)
        root.update_idletasks()

        loaded = win.load_zone_underlay(png_path, opacity=0.55)
        assert loaded is not None
        zone = _active_zone(win)
        assert zone.underlay is not None
        assert zone.underlay.image_width_px == 240
        assert zone.underlay.image_height_px == 160

        canvas = win.canvas_widget.canvas
        underlay_items = canvas.find_withtag("underlay")
        assert len(underlay_items) == 1
        all_items = canvas.find_all()
        assert all_items[0] == underlay_items[0]

        frame = win.canvas_widget.last_underlay_frame
        assert frame is not None
        assert frame.status == UnderlayRenderStatus.RENDERED

        assert win.toggle_zone_underlay_visibility() is True
        assert _active_zone(win).underlay is not None
        assert _active_zone(win).underlay.visible is False
        frame_hidden = win.canvas_widget.last_underlay_frame
        assert frame_hidden is not None
        assert frame_hidden.status == UnderlayRenderStatus.HIDDEN_OR_OUT_OF_VIEW

        assert win.toggle_zone_underlay_visibility() is True
        assert _active_zone(win).underlay is not None
        assert _active_zone(win).underlay.visible is True
        frame_shown = win.canvas_widget.last_underlay_frame
        assert frame_shown is not None
        assert frame_shown.status == UnderlayRenderStatus.RENDERED

        assert win.set_zone_underlay_opacity(0.35) is True
        assert _active_zone(win).underlay is not None
        assert _active_zone(win).underlay.opacity == pytest.approx(0.35)

        assert win.remove_zone_underlay() is True
        assert _active_zone(win).underlay is None
        assert win.canvas_widget.last_underlay_frame is None

        win.session.undo()
        win.refresh_all_views()
        assert _active_zone(win).underlay is not None
        assert _active_zone(win).underlay.opacity == pytest.approx(0.35)

        win.session.undo()
        win.refresh_all_views()
        assert _active_zone(win).underlay is not None
        assert _active_zone(win).underlay.opacity == pytest.approx(0.55)

        win.session.undo()
        win.refresh_all_views()
        assert _active_zone(win).underlay is not None
        assert _active_zone(win).underlay.visible is False

        win.session.redo()
        win.refresh_all_views()
        assert _active_zone(win).underlay is not None
        assert _active_zone(win).underlay.visible is True

        win.session.redo()
        win.refresh_all_views()
        assert _active_zone(win).underlay is not None
        assert _active_zone(win).underlay.opacity == pytest.approx(0.35)

        win.session.redo()
        win.refresh_all_views()
        assert _active_zone(win).underlay is None
    finally:
        if win is not None:
            win.destroy()
        root.destroy()


def test_underlay_missing_file_reports_status_without_crash(tmp_path: Path) -> None:
    root = _create_tk_root()
    win: CoolNetMainWindow | None = None
    try:
        win = CoolNetMainWindow(root, enable_background_timers=False)
        win.pack(fill=tk.BOTH, expand=True)
        root.update_idletasks()

        missing_path = tmp_path / "nieistniejacy_rzut.png"
        assert win.load_zone_underlay(missing_path) is None
        assert win.status_text != ""

        missing_underlay = ProjectUnderlaySI(
            image_path=str(missing_path),
            image_width_px=300,
            image_height_px=200,
            opacity=0.55,
            visible=True,
            locked=True,
        )
        zone = _active_zone(win)
        win.session.apply_zone_edit(
            zone.zone_id,
            lambda z: replace(z, underlay=missing_underlay),
            "Podklad brakujacy",
        )
        win.refresh_all_views()

        frame = win.canvas_widget.last_underlay_frame
        assert frame is not None
        assert frame.status == UnderlayRenderStatus.MISSING_FILE
        assert frame.message_ascii_pl != ""
        assert win.status_text == frame.message_ascii_pl
    finally:
        if win is not None:
            win.destroy()
        root.destroy()