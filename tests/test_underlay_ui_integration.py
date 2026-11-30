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


def test_underlay_e2e_save_delete_png_reopen_missing_file(tmp_path: Path) -> None:
    root = _create_tk_root()
    win1: CoolNetMainWindow | None = None
    win2: CoolNetMainWindow | None = None
    try:
        png_path = _make_sample_png(tmp_path / "hala_e2e.png", size=(320, 200))
        project_path = tmp_path / "projekt_podklad.coolnet.json"

        win1 = CoolNetMainWindow(root, enable_background_timers=False)
        win1.pack(fill=tk.BOTH, expand=True)
        root.update_idletasks()

        loaded = win1.load_zone_underlay(png_path, opacity=0.45)
        assert loaded is not None
        calibrated = replace(loaded, meters_per_world_unit=0.025)
        zone1 = _active_zone(win1)
        win1.session.apply_zone_edit(
            zone1.zone_id,
            lambda z: replace(z, underlay=calibrated),
            "Kalibracja podkladu",
        )
        win1.refresh_all_views()

        saved_path = win1.save_project_to_path(project_path)
        assert saved_path.exists()
        win1.destroy()
        win1 = None

        png_path.unlink()
        assert not png_path.exists()

        win2 = CoolNetMainWindow(root, enable_background_timers=False)
        win2.pack(fill=tk.BOTH, expand=True)
        root.update_idletasks()

        reopened = win2.open_project_path(saved_path)
        root.update_idletasks()
        assert len(reopened.zones) >= 1

        zone2 = _active_zone(win2)
        assert zone2.underlay is not None
        assert zone2.underlay.image_width_px == 320
        assert zone2.underlay.image_height_px == 200
        assert zone2.underlay.opacity == pytest.approx(0.45)
        assert zone2.underlay.meters_per_world_unit == pytest.approx(0.025)
        assert zone2.underlay.visible is True

        frame = win2.canvas_widget.last_underlay_frame
        assert frame is not None
        assert frame.status == UnderlayRenderStatus.MISSING_FILE
        assert frame.message_ascii_pl != ""
        assert win2.status_text != ""

        win2.canvas_widget.pan_by_pixels(45.0, -30.0)
        win2.canvas_widget.zoom_at_screen_point(1.25, 120.0, 90.0)

        frame_after = win2.canvas_widget.last_underlay_frame
        assert frame_after is not None
        assert frame_after.status == UnderlayRenderStatus.MISSING_FILE
    finally:
        if win1 is not None:
            win1.destroy()
        if win2 is not None:
            win2.destroy()
        root.destroy()


def _make_two_page_pdf(path: Path) -> Path:
    img1 = Image.new("RGB", (180, 120), color=(200, 70, 70))
    img2 = Image.new("RGB", (120, 180), color=(70, 90, 210))
    img1.save(path, "PDF", resolution=72.0, save_all=True, append_images=[img2])
    return path


def test_underlay_pdf_load_canvas_render_and_undo_redo(tmp_path: Path) -> None:
    root = _create_tk_root()
    win: CoolNetMainWindow | None = None
    try:
        pdf_path = _make_two_page_pdf(tmp_path / "rzut_hala.pdf")
        win = CoolNetMainWindow(root, enable_background_timers=False)
        win.pack(fill=tk.BOTH, expand=True)
        root.update_idletasks()

        loaded = win.load_zone_underlay(
            pdf_path,
            pdf_page_index=1,
            pdf_render_dpi=120.0,
        )
        root.update_idletasks()

        assert loaded is not None
        zone = _active_zone(win)
        assert zone.underlay is not None
        assert zone.underlay.pdf_page_index == 1
        assert zone.underlay.pdf_render_dpi == pytest.approx(120.0)

        frame = win.canvas_widget.last_underlay_frame
        assert frame is not None
        assert frame.status == UnderlayRenderStatus.RENDERED
        assert len(win.canvas_widget.canvas.find_withtag("underlay")) == 1

        assert win.session.undo() is not None
        win.refresh_all_views()
        root.update_idletasks()
        assert _active_zone(win).underlay is None
        assert len(win.canvas_widget.canvas.find_withtag("underlay")) == 0

        assert win.session.redo() is not None
        win.refresh_all_views()
        root.update_idletasks()
        redone = _active_zone(win).underlay
        assert redone is not None
        assert redone.pdf_page_index == 1
        assert redone.pdf_render_dpi == pytest.approx(120.0)
        assert len(win.canvas_widget.canvas.find_withtag("underlay")) == 1
    finally:
        if win is not None:
            win.destroy()
        root.destroy()