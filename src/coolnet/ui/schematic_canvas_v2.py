"""Widzet plotna schematycznego CAD v2 (tkinter/ttk, ASCII-PL) bez Inspektora i tabel."""

# Latka 1-4: siatka liczona w _draw_grid bez nieistniejacych symboli canvas_geometry,
# odczyt pol selected_node_ids/selected_edge_ids z SessionSelectionState oraz rekurencyjne
# wydobywanie ZoneCalculationReportSI z CoordinatorSnapshot przez dataclasses.fields.

from __future__ import annotations

import dataclasses
import math
import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
from tkinter import ttk
from typing import Any, Final

from coolnet.catalog.models import PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.project.models import (
    CanvasPoint2D,
    ProjectEdgeSI,
    ProjectNodeSI,
    ProjectUnderlaySI,
    ProjectZoneSI,
    upsert_zone_edge,
    upsert_zone_node,
)
from coolnet.ui.canvas_geometry import (
    DEFAULT_FIT_MARGIN_PX,
    DEFAULT_GRID_STEP,
    DEFAULT_HIT_RADIUS_PX,
    DEFAULT_NODE_RADIUS_WORLD,
    Camera2D,
    CanvasRect2D,
    HitTargetKind,
    HitTestResult,
    compute_zone_world_bounds,
    fit_camera_to_bounds,
    pan_camera,
    project_point_onto_polyline,
    screen_to_world,
    snap_point_to_grid,
    world_to_screen,
    zoom_camera_at_screen_point,
)
from coolnet.ui.canvas_widget import ZOOM_STEP_FACTOR
from coolnet.ui.graph_editing import (
    auto_layout_zone_tree,
    delete_elements,
    move_nodes,
    split_edge_with_node,
)
from coolnet.ui.session_controller import ProjectSessionController, SessionSelectionState
from coolnet.ui.underlay_geometry import (
    RulerMeasurement2D,
    UnderlaySpec2D,
    calibrate_underlay_from_two_points,
    measure_polyline_length,
)
from coolnet.ui.underlay_renderer import (
    RenderedUnderlayFrame,
    UnderlayCanvasRenderer,
    UnderlayRenderStatus,
)
from coolnet.ui.unit_presenter import ZonePresentationView
from coolnet.ui.workbench_helpers import (
    QuickFixSuggestion,
    SchematicSymbolKind,
    apply_pipe_to_edge,
    compute_edge_label_placement,
    connect_nodes_direct,
    duplicate_zone_node,
    format_two_line_edge_label,
    infer_node_symbol_kind,
    insert_palette_node,
    reverse_zone_edge,
    snap_angle_45,
    suggest_quick_fix_pipe,
)

_CANVAS_BG: Final[str] = "#F8FAFC"
_GRID_COLOR: Final[str] = "#E2E8F0"
_SELECT_COLOR: Final[str] = "#0284C7"
_LABEL_TEXT_COLOR: Final[str] = "#0F172A"
_CALIBRATION_COLOR: Final[str] = "#EA580C"
_RULER_COLOR: Final[str] = "#059669"
_ZONE_PALETTE: Final[dict[PipelineZone, str]] = {
    PipelineZone.SUCTION: "#2563EB",
    PipelineZone.DISCHARGE: "#DC2626",
    PipelineZone.LIQUID: "#D97706",
    PipelineZone.TWO_PHASE: "#7C3AED",
    PipelineZone.SECONDARY_FLUID: "#0D9488",
    PipelineZone.CONDENSATE_DRAIN: "#64748B",
}


class SchematicCanvasV2Error(ValueError):
    """Blad konfiguracji lub operacji na plotnie SchematicCanvasV2."""


class ColorSchemeMode(StrEnum):
    """Tryb kolorowania elementow schematu."""

    DIAGNOSTIC = "diagnostic"
    ZONE = "zone"


class EditorToolMode(StrEnum):
    """Aktywne narzedzie interakcji na plotnie CAD v2."""

    SELECT = "select"
    PLACE_NODE = "place_node"
    DRAW_EDGE = "draw_edge"
    CALIBRATE_UNDERLAY = "calibrate_underlay"
    MEASURE_RULER = "measure_ruler"


def _require_finite(value: float, name: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SchematicCanvasV2Error(f"Parametr {name} musi byc liczba rzeczywista.")
    fval = float(value)
    if not math.isfinite(fval):
        raise SchematicCanvasV2Error(f"Parametr {name} musi byc skonczony.")
    if positive and fval <= 0.0:
        raise SchematicCanvasV2Error(f"Parametr {name} musi byc dodatni.")
    return fval


def _extract_zone_report(
    obj: object,
    zone_id: str,
    *,
    _depth: int = 0,
    _seen: set[int] | None = None,
) -> Any:
    if obj is None or _depth > 5:
        return None
    if isinstance(obj, (str, bytes, int, float, bool, ProjectZoneSI, ZonePresentationView)):
        return None
    if isinstance(obj, SessionSelectionState):
        return None
    seen = _seen if _seen is not None else set()
    obj_id = id(obj)
    if obj_id in seen:
        return None
    seen.add(obj_id)

    getter = getattr(obj, "get_zone_report", None)
    if callable(getter):
        try:
            found = getter(zone_id)
            if found is not None:
                return found
        except (KeyError, ValueError):
            pass

    if getattr(obj, "zone_id", None) == zone_id:
        return obj

    if isinstance(obj, Mapping):
        if zone_id in obj:
            hit = _extract_zone_report(obj[zone_id], zone_id, _depth=_depth + 1, _seen=seen)
            if hit is not None:
                return hit
        for val in obj.values():
            hit = _extract_zone_report(val, zone_id, _depth=_depth + 1, _seen=seen)
            if hit is not None:
                return hit
        return None

    if isinstance(obj, Sequence):
        for item in obj:
            if isinstance(item, tuple) and len(item) == 2 and item[0] == zone_id:
                hit = _extract_zone_report(item[1], zone_id, _depth=_depth + 1, _seen=seen)
                if hit is not None:
                    return hit
            hit = _extract_zone_report(item, zone_id, _depth=_depth + 1, _seen=seen)
            if hit is not None:
                return hit
        return None

    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        for field in dataclasses.fields(obj):
            sub = getattr(obj, field.name, None)
            hit = _extract_zone_report(sub, zone_id, _depth=_depth + 1, _seen=seen)
            if hit is not None:
                return hit
    return None


def _sel_node_ids(sel: SessionSelectionState) -> tuple[str, ...]:
    return tuple(sel.selected_node_ids)


def _sel_edge_ids(sel: SessionSelectionState) -> tuple[str, ...]:
    return tuple(sel.selected_edge_ids)


def _underlay_to_spec(underlay: ProjectUnderlaySI) -> UnderlaySpec2D:
    return UnderlaySpec2D(
        image_path=underlay.image_path,
        image_width_px=underlay.image_width_px,
        image_height_px=underlay.image_height_px,
        origin_world=underlay.origin_world,
        world_units_per_image_px=underlay.world_units_per_image_px,
        meters_per_world_unit=underlay.meters_per_world_unit,
        opacity=underlay.opacity,
        visible=underlay.visible,
        locked=underlay.locked,
        pdf_page_index=underlay.pdf_page_index,
        pdf_render_dpi=underlay.pdf_render_dpi,
    )


class SchematicCanvasV2(ttk.Frame):
    """Plotno CAD v2 z rurami skosnymi, symbolami chlodniczymi 2D i menu PPM."""

    def __init__(
        self,
        master: tk.Misc,
        session: ProjectSessionController,
        catalog_repo: CatalogRepository,
        *,
        width: int = 800,
        height: int = 560,
        grid_step: float = DEFAULT_GRID_STEP,
        snap_to_grid: bool = True,
        show_grid: bool = True,
        on_selection_changed: Callable[[SessionSelectionState], None] | None = None,
        on_project_mutated: Callable[[], None] | None = None,
        on_open_in_quick_pipe: Callable[[str], None] | None = None,
        on_open_in_fittings: Callable[[str], None] | None = None,
        on_status_message: Callable[[str], None] | None = None,
        on_calibration_points_selected: (
            Callable[[CanvasPoint2D, CanvasPoint2D], None] | None
        ) = None,
        on_ruler_updated: Callable[[RulerMeasurement2D | None], None] | None = None,
    ) -> None:
        w_val = int(_require_finite(width, "width", positive=True))
        h_val = int(_require_finite(height, "height", positive=True))
        step_val = _require_finite(grid_step, "grid_step", positive=True)
        super().__init__(master)
        self._session = session
        self._catalog_repo = catalog_repo
        self._cfg_width = w_val
        self._cfg_height = h_val
        self._grid_step = step_val
        self._snap_to_grid = bool(snap_to_grid)
        self._show_grid = bool(show_grid)
        self._on_selection_changed = on_selection_changed
        self._on_project_mutated = on_project_mutated
        self._on_open_in_quick_pipe = on_open_in_quick_pipe
        self._on_open_in_fittings = on_open_in_fittings
        self._on_status_message = on_status_message
        self._on_calibration_points_selected = on_calibration_points_selected
        self._on_ruler_updated = on_ruler_updated

        self._camera = Camera2D()
        self._tool_mode = EditorToolMode.SELECT
        self._active_palette_symbol: SchematicSymbolKind | None = None
        self._color_scheme = ColorSchemeMode.DIAGNOSTIC
        self._draw_edge_source_id: str | None = None
        self._hover_world: CanvasPoint2D | None = None
        self._calibration_points_world: list[CanvasPoint2D] = []
        self._ruler_points_world: list[CanvasPoint2D] = []
        self._active_tooltip_text: str | None = None
        self._space_pressed = False

        self._underlay_renderer = UnderlayCanvasRenderer()
        self._last_underlay_frame: RenderedUnderlayFrame | None = None
        self._last_underlay_error_key: tuple[str, str] | None = None

        self._fallback_positions: dict[str, CanvasPoint2D] = {}
        self._label_offsets: dict[str, CanvasPoint2D] = {}
        self._rendered_label_rects: dict[str, CanvasRect2D] = {}

        self._drag_kind: str | None = None
        self._is_dragging = False
        self._drag_start_screen = CanvasPoint2D(0.0, 0.0)
        self._drag_last_screen = CanvasPoint2D(0.0, 0.0)
        self._drag_start_world = CanvasPoint2D(0.0, 0.0)
        self._drag_primary_node_id: str | None = None
        self._drag_node_ids: tuple[str, ...] = ()
        self._drag_origin_positions: dict[str, CanvasPoint2D] = {}
        self._drag_preview_positions: dict[str, CanvasPoint2D] = {}
        self._drag_label_edge_id: str | None = None
        self._drag_label_init_offset = CanvasPoint2D(0.0, 0.0)
        self._drag_label_preview_offset: CanvasPoint2D | None = None

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._canvas = tk.Canvas(
            self,
            width=w_val,
            height=h_val,
            bg=_CANVAS_BG,
            highlightthickness=0,
        )
        self._canvas.grid(row=0, column=0, sticky="nsew")
        self._context_menu = tk.Menu(self, tearoff=False)
        self._bind_events()

        self.ensure_active_zone_positions(record_history=False)
        if self._get_active_zone() is not None:
            self.fit_to_zone()
        else:
            self.redraw()

    @property
    def last_underlay_frame(self) -> RenderedUnderlayFrame | None:
        return self._last_underlay_frame

    def destroy(self) -> None:
        # FIX: release PhotoImage reference held by underlay renderer before Tk teardown
        self._underlay_renderer.invalidate()
        self._last_underlay_frame = None
        super().destroy()

    @property
    def canvas(self) -> tk.Canvas:
        return self._canvas

    @property
    def camera(self) -> Camera2D:
        return self._camera

    @property
    def tool_mode(self) -> EditorToolMode:
        return self._tool_mode

    @property
    def active_palette_symbol(self) -> SchematicSymbolKind | None:
        return self._active_palette_symbol

    @property
    def color_scheme(self) -> ColorSchemeMode:
        return self._color_scheme

    @property
    def show_grid(self) -> bool:
        return self._show_grid

    @property
    def snap_to_grid(self) -> bool:
        return self._snap_to_grid

    @property
    def is_dragging(self) -> bool:
        return self._is_dragging

    @property
    def active_tooltip_text(self) -> str | None:
        return self._active_tooltip_text

    @property
    def calibration_points_world(self) -> tuple[CanvasPoint2D, ...]:
        return tuple(self._calibration_points_world)

    @property
    def ruler_points_world(self) -> tuple[CanvasPoint2D, ...]:
        return tuple(self._ruler_points_world)

    @property
    def ruler_measurement(self) -> RulerMeasurement2D | None:
        if len(self._ruler_points_world) < 2:
            return None
        zone = self._get_active_zone()
        scale = (
            zone.underlay.meters_per_world_unit
            if zone is not None and zone.underlay is not None
            else None
        )
        return measure_polyline_length(
            self._ruler_points_world,
            meters_per_world_unit=scale,
        )

    def set_tool_select(self) -> None:
        self._reset_drag_state()
        self._tool_mode = EditorToolMode.SELECT
        self._active_palette_symbol = None
        self._draw_edge_source_id = None
        self._calibration_points_world.clear()
        self._hover_world = None
        self._canvas.configure(cursor="arrow")
        self._emit_status("Tryb: zaznaczanie (SELECT)")
        self.redraw()

    def set_tool_calibrate_underlay(self) -> None:
        zone = self._get_active_zone()
        if zone is None or zone.underlay is None:
            raise SchematicCanvasV2Error("Aktywna strefa nie ma podkladu.")
        self._reset_drag_state()
        self._tool_mode = EditorToolMode.CALIBRATE_UNDERLAY
        self._active_palette_symbol = None
        self._draw_edge_source_id = None
        self._calibration_points_world.clear()
        self._hover_world = None
        self._canvas.configure(cursor="crosshair")
        self._emit_status(
            "Tryb: kalibracja podkladu - wskaz 2 punkty o znanej odleglosci"
        )
        self.redraw()

    def set_tool_measure_ruler(self) -> None:
        self._reset_drag_state()
        self._tool_mode = EditorToolMode.MEASURE_RULER
        self._active_palette_symbol = None
        self._draw_edge_source_id = None
        self._calibration_points_world.clear()
        self._ruler_points_world.clear()
        self._hover_world = None
        self._canvas.configure(cursor="crosshair")
        self._emit_status(
            "Tryb: miarka - klikaj kolejne punkty pomiaru (Esc konczy)"
        )
        self._notify_ruler_updated()
        self.redraw()

    def clear_calibration_points(self) -> None:
        self._calibration_points_world.clear()
        self._hover_world = None
        self.redraw()

    def clear_ruler(self) -> None:
        self._ruler_points_world.clear()
        self._hover_world = None
        self._notify_ruler_updated()
        self.redraw()

    def apply_underlay_calibration(
        self,
        real_distance_m: float,
        *,
        p1_world: CanvasPoint2D | None = None,
        p2_world: CanvasPoint2D | None = None,
    ) -> ProjectUnderlaySI:
        zone = self._get_active_zone()
        if zone is None or zone.underlay is None:
            raise SchematicCanvasV2Error("Aktywna strefa nie ma podkladu.")
        if p1_world is None or p2_world is None:
            if len(self._calibration_points_world) < 2:
                raise SchematicCanvasV2Error(
                    "Wymagane sa 2 punkty kalibracji na podkladzie."
                )
            pt1, pt2 = (
                self._calibration_points_world[0],
                self._calibration_points_world[1],
            )
        else:
            pt1, pt2 = p1_world, p2_world
        calibrated_spec = calibrate_underlay_from_two_points(
            _underlay_to_spec(zone.underlay),
            pt1,
            pt2,
            real_distance_m,
        )
        updated_underlay = dataclasses.replace(
            zone.underlay,
            meters_per_world_unit=calibrated_spec.meters_per_world_unit,
        )
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: dataclasses.replace(z, underlay=updated_underlay),
            "Kalibracja skali podkladu",
        )
        self._calibration_points_world.clear()
        self._hover_world = None
        self._tool_mode = EditorToolMode.SELECT
        self._canvas.configure(cursor="arrow")
        self._notify_mutated()
        self._notify_ruler_updated()
        scale_val = calibrated_spec.meters_per_world_unit
        self._emit_status(f"Skalibrowano podklad: {scale_val:.6g} m/jedn.")
        self.redraw()
        return updated_underlay

    def apply_ruler_length_to_selected_edge(
        self,
        edge_id: str | None = None,
    ) -> float:
        zone = self._get_active_zone()
        if zone is None:
            raise SchematicCanvasV2Error("Brak aktywnej strefy.")
        measurement = self.ruler_measurement
        if measurement is None:
            raise SchematicCanvasV2Error(
                "Miarka wymaga co najmniej 2 punktow pomiaru."
            )
        if (
            not measurement.is_calibrated
            or measurement.total_physical_length_m is None
        ):
            raise SchematicCanvasV2Error(
                "Podklad musi byc skalibrowany przed przepisaniem dlugosci L."
            )
        length_m = measurement.total_physical_length_m
        if length_m <= 0.0:
            raise SchematicCanvasV2Error(
                "Zmierzona dlugosc miarki musi byc dodatnia."
            )
        target_id = edge_id
        if target_id is None:
            sel_edges = _sel_edge_ids(self._session.selection)
            if len(sel_edges) != 1:
                raise SchematicCanvasV2Error(
                    "Zaznacz dokladnie jeden odcinek rury."
                )
            target_id = sel_edges[0]
        if all(e.edge_id != target_id for e in zone.edges):
            raise SchematicCanvasV2Error(f"Brak odcinka: {target_id!r}")

        def _set_len_op(z: ProjectZoneSI) -> ProjectZoneSI:
            edge = z.get_edge(target_id)
            return upsert_zone_edge(
                z,
                dataclasses.replace(edge, length_m=length_m),
            )

        self._session.apply_zone_edit(
            zone.zone_id,
            _set_len_op,
            "Przepisanie dlugosci L z miarki",
        )
        self._notify_mutated()
        self._emit_status(
            f"Przepisano dlugosc L = {length_m:.3f} m na odcinek {target_id}."
        )
        self.redraw()
        return length_m

    def _notify_ruler_updated(self) -> None:
        if self._on_ruler_updated is not None:
            self._on_ruler_updated(self.ruler_measurement)

    def set_tool_place_node(self, symbol: SchematicSymbolKind) -> None:
        try:
            sym = SchematicSymbolKind(symbol)
        except ValueError as exc:
            raise SchematicCanvasV2Error(f"Nieznany symbol palety: {symbol!r}") from exc
        self._reset_drag_state()
        self._tool_mode = EditorToolMode.PLACE_NODE
        self._active_palette_symbol = sym
        self._draw_edge_source_id = None
        self._canvas.configure(cursor="crosshair")
        self._emit_status(f"Tryb: wstawianie symbolu ({sym.value})")
        self.redraw()

    def set_tool_draw_edge(self, source_node_id: str | None = None) -> None:
        if source_node_id is not None:
            zone = self._get_active_zone()
            if zone is None or all(n.node_id != source_node_id for n in zone.nodes):
                raise SchematicCanvasV2Error(f"Brak wezla zrodlowego: {source_node_id!r}")
        self._reset_drag_state()
        self._tool_mode = EditorToolMode.DRAW_EDGE
        self._active_palette_symbol = None
        self._draw_edge_source_id = source_node_id
        self._canvas.configure(cursor="tcross")
        self._emit_status("Tryb: rysowanie rury skosnej (DRAW_EDGE)")
        self.redraw()

    def set_color_scheme(self, mode: ColorSchemeMode) -> None:
        try:
            self._color_scheme = ColorSchemeMode(mode)
        except ValueError as exc:
            raise SchematicCanvasV2Error(f"Nieznany tryb kolorow: {mode!r}") from exc
        self.redraw()

    def set_show_grid(self, enabled: bool) -> None:
        self._show_grid = bool(enabled)
        self.redraw()

    def set_snap_to_grid(self, enabled: bool) -> None:
        self._snap_to_grid = bool(enabled)

    def ensure_active_zone_positions(self, *, record_history: bool = False) -> bool:
        zone = self._get_active_zone()
        if zone is None or not zone.nodes:
            return False
        missing = [
            n.node_id
            for n in zone.nodes
            if n.canvas_pos is None
            and (record_history or n.node_id not in self._fallback_positions)
        ]
        if not missing:
            return False
        if record_history:
            self._session.apply_zone_edit(
                zone.zone_id,
                lambda z: auto_layout_zone_tree(z, only_missing_positions=True),
                "Auto-uklad brakujacych pozycji",
            )
            self._fallback_positions.clear()
            self._notify_mutated()
        else:
            laid_out = auto_layout_zone_tree(zone, only_missing_positions=True)
            for node in laid_out.nodes:
                if node.canvas_pos is not None:
                    self._fallback_positions[node.node_id] = node.canvas_pos
        self.redraw()
        return True

    def fit_to_zone(self) -> Camera2D:
        zone = self._get_active_zone()
        vw, vh = self._viewport_size()
        bounds = compute_zone_world_bounds(self._materialize_zone(zone)) if zone else None
        self._camera = fit_camera_to_bounds(
            bounds,
            vw,
            vh,
            margin_px=DEFAULT_FIT_MARGIN_PX,
            grid_step=self._grid_step,
            scale_min=self._camera.scale_min,
            scale_max=self._camera.scale_max,
        )
        self.redraw()
        return self._camera

    def center_on_target(self, target_kind: str, target_id: str | None) -> Camera2D:
        zone = self._get_active_zone()
        if zone is None or target_id is None:
            return self._camera
        kind_norm = str(target_kind).lower()
        target_world: CanvasPoint2D | None = None
        if kind_norm == HitTargetKind.NODE.value:
            for node in zone.nodes:
                if node.node_id == target_id:
                    target_world = self._node_world_pos(node)
                    break
        elif kind_norm == HitTargetKind.EDGE.value:
            for edge in zone.edges:
                if edge.edge_id == target_id:
                    poly = self._edge_world_polyline(zone, edge)
                    target_world = CanvasPoint2D(
                        0.5 * (poly[0].x + poly[-1].x),
                        0.5 * (poly[0].y + poly[-1].y),
                    )
                    break
        if target_world is None:
            return self._camera
        vw, vh = self._viewport_size()
        scr = world_to_screen(self._camera, target_world)
        self._camera = pan_camera(self._camera, 0.5 * vw - scr.x, 0.5 * vh - scr.y)
        self.redraw()
        return self._camera

    def zoom_at_screen_point(self, zoom_factor: float, x_px: float, y_px: float) -> Camera2D:
        zf = _require_finite(zoom_factor, "zoom_factor", positive=True)
        sx = _require_finite(x_px, "x_px")
        sy = _require_finite(y_px, "y_px")
        self._camera = zoom_camera_at_screen_point(self._camera, zf, CanvasPoint2D(sx, sy))
        self.redraw()
        return self._camera

    def pan_by_pixels(self, dx_px: float, dy_px: float) -> Camera2D:
        dx = _require_finite(dx_px, "dx_px")
        dy = _require_finite(dy_px, "dy_px")
        self._camera = pan_camera(self._camera, dx, dy)
        self.redraw()
        return self._camera

    def get_label_offset(self, edge_id: str) -> CanvasPoint2D:
        if (
            self._drag_kind == "label"
            and self._drag_label_edge_id == edge_id
            and self._drag_label_preview_offset is not None
        ):
            return self._drag_label_preview_offset
        zone = self._get_active_zone()
        if zone is not None:
            for edge in zone.edges:
                if edge.edge_id == edge_id and edge.label_offset is not None:
                    return edge.label_offset
        return self._label_offsets.get(edge_id, CanvasPoint2D(0.0, 0.0))

    def _commit_edge_label_offset(
        self,
        zone: ProjectZoneSI,
        edge_id: str,
        offset_px: CanvasPoint2D,
    ) -> bool:
        target = next((e for e in zone.edges if e.edge_id == edge_id), None)
        if target is None:
            return False
        if target.label_offset == offset_px:
            self._label_offsets.pop(edge_id, None)
            return False

        def _offset_op(z: ProjectZoneSI) -> ProjectZoneSI:
            cur = z.get_edge(edge_id)
            return upsert_zone_edge(z, dataclasses.replace(cur, label_offset=offset_px))

        self._session.apply_zone_edit(
            zone.zone_id,
            _offset_op,
            f"Przesuniecie etykiety {edge_id}",
        )
        self._label_offsets.pop(edge_id, None)
        self._notify_mutated()
        return True

    def set_label_offset(self, edge_id: str, offset_px: CanvasPoint2D) -> None:
        if not edge_id:
            raise SchematicCanvasV2Error("Identyfikator edge_id nie moze byc pusty.")
        ox = _require_finite(offset_px.x, "offset_px.x")
        oy = _require_finite(offset_px.y, "offset_px.y")
        eid = str(edge_id)
        pt = CanvasPoint2D(ox, oy)
        zone = self._get_active_zone()
        if zone is not None and any(e.edge_id == eid for e in zone.edges):
            self._commit_edge_label_offset(zone, eid, pt)
        else:
            self._label_offsets[eid] = pt
        self.redraw()

    def export_label_offsets(self) -> dict[str, CanvasPoint2D]:
        exported = dict(self._label_offsets)
        zone = self._get_active_zone()
        if zone is not None:
            for edge in zone.edges:
                if edge.label_offset is not None:
                    exported[edge.edge_id] = edge.label_offset
        return exported

    def load_label_offsets(self, offsets: Mapping[str, CanvasPoint2D]) -> None:
        cleaned: dict[str, CanvasPoint2D] = {}
        for edge_id, pt in offsets.items():
            if not edge_id:
                raise SchematicCanvasV2Error("Klucz edge_id w offsets nie moze byc pusty.")
            ox = _require_finite(pt.x, "offset.x")
            oy = _require_finite(pt.y, "offset.y")
            cleaned[str(edge_id)] = CanvasPoint2D(ox, oy)
        zone = self._get_active_zone()
        if zone is not None:
            zone_edge_ids = {e.edge_id for e in zone.edges}
            if any(e.label_offset != cleaned.get(e.edge_id) for e in zone.edges):

                def _load_offsets_op(z: ProjectZoneSI) -> ProjectZoneSI:
                    out = z
                    for edge in z.edges:
                        desired = cleaned.get(edge.edge_id)
                        if edge.label_offset != desired:
                            out = upsert_zone_edge(
                                out,
                                dataclasses.replace(edge, label_offset=desired),
                            )
                    return out

                self._session.apply_zone_edit(
                    zone.zone_id,
                    _load_offsets_op,
                    "Wczytanie offsetow etykiet",
                )
                self._notify_mutated()
            self._label_offsets = {
                k: v for k, v in cleaned.items() if k not in zone_edge_ids
            }
        else:
            self._label_offsets = cleaned
        self.redraw()

    def hit_test_direct(self, x_px: float, y_px: float) -> HitTestResult:
        sx = _require_finite(x_px, "x_px")
        sy = _require_finite(y_px, "y_px")
        zone = self._get_active_zone()
        if zone is None:
            return HitTestResult(kind=HitTargetKind.NONE)
        scr_pt = CanvasPoint2D(sx, sy)
        world_pt = screen_to_world(self._camera, scr_pt)
        node_hit_px = max(DEFAULT_HIT_RADIUS_PX, DEFAULT_NODE_RADIUS_WORLD * self._camera.scale)
        best_node: HitTestResult | None = None
        best_node_dist_px = float("inf")
        for node in reversed(zone.nodes):
            npos = self._node_world_pos(node)
            nscr = world_to_screen(self._camera, npos)
            dist_px = math.hypot(sx - nscr.x, sy - nscr.y)
            if dist_px <= node_hit_px and dist_px < best_node_dist_px:
                best_node_dist_px = dist_px
                best_node = HitTestResult(
                    kind=HitTargetKind.NODE,
                    target_id=node.node_id,
                    projected_world=npos,
                    distance_world=dist_px / self._camera.scale,
                )
        if best_node is not None:
            return best_node

        best_edge: HitTestResult | None = None
        best_edge_dist_px = float("inf")
        for edge in reversed(zone.edges):
            poly = self._edge_world_polyline(zone, edge)
            if len(poly) < 2:
                continue
            proj = project_point_onto_polyline(world_pt, poly)
            dist_px = proj.distance * self._camera.scale
            if dist_px <= DEFAULT_HIT_RADIUS_PX and dist_px < best_edge_dist_px:
                best_edge_dist_px = dist_px
                best_edge = HitTestResult(
                    kind=HitTargetKind.EDGE,
                    target_id=edge.edge_id,
                    alpha=proj.alpha,
                    projected_world=proj.closest_point,
                    distance_world=proj.distance,
                )
        return best_edge if best_edge is not None else HitTestResult(kind=HitTargetKind.NONE)

    def handle_pointer_down(
        self,
        x_px: float,
        y_px: float,
        *,
        additive: bool = False,
        shift: bool = False,
    ) -> HitTestResult:
        sx = _require_finite(x_px, "x_px")
        sy = _require_finite(y_px, "y_px")
        scr_pt = CanvasPoint2D(sx, sy)
        if self._space_pressed:
            self._drag_kind = "pan"
            self._is_dragging = False
            self._drag_start_screen = scr_pt
            self._drag_last_screen = scr_pt
            return HitTestResult(kind=HitTargetKind.NONE)

        zone = self._get_active_zone()
        if zone is None:
            return HitTestResult(kind=HitTargetKind.NONE)

        if self._tool_mode == EditorToolMode.CALIBRATE_UNDERLAY:
            raw_w = screen_to_world(self._camera, scr_pt)
            if len(self._calibration_points_world) >= 2:
                self._calibration_points_world.clear()
            self._calibration_points_world.append(raw_w)
            self._hover_world = raw_w
            if len(self._calibration_points_world) == 1:
                self._emit_status("Kalibracja: wskaz drugi punkt na podkladzie")
                self.redraw()
            else:
                p1, p2 = (
                    self._calibration_points_world[0],
                    self._calibration_points_world[1],
                )
                self._emit_status(
                    "Kalibracja: wskazano 2 punkty - podaj odleglosc [m]"
                )
                self.redraw()
                if self._on_calibration_points_selected is not None:
                    self._on_calibration_points_selected(p1, p2)
            return HitTestResult(
                kind=HitTargetKind.NONE,
                projected_world=raw_w,
                distance_world=0.0,
            )

        if self._tool_mode == EditorToolMode.MEASURE_RULER:
            raw_w = screen_to_world(self._camera, scr_pt)
            pt = (
                snap_angle_45(self._ruler_points_world[-1], raw_w)
                if shift and self._ruler_points_world
                else raw_w
            )
            self._ruler_points_world.append(pt)
            self._hover_world = pt
            measurement = self.ruler_measurement
            if measurement is not None:
                if (
                    measurement.is_calibrated
                    and measurement.total_physical_length_m is not None
                ):
                    self._emit_status(
                        f"Miarka: L = {measurement.total_physical_length_m:.3f} m"
                    )
                else:
                    self._emit_status(
                        f"Miarka: {measurement.total_world_length:.1f} jedn. "
                        "(podklad nieskalibrowany)"
                    )
            self._notify_ruler_updated()
            self.redraw()
            return HitTestResult(
                kind=HitTargetKind.NONE,
                projected_world=pt,
                distance_world=0.0,
            )

        if self._tool_mode == EditorToolMode.PLACE_NODE and self._active_palette_symbol is not None:
            raw_world = screen_to_world(self._camera, scr_pt)
            pos = snap_point_to_grid(raw_world, self._grid_step, enabled=self._snap_to_grid)
            sym = self._active_palette_symbol
            created_box: list[ProjectNodeSI] = []

            def _place_op(z: ProjectZoneSI) -> ProjectZoneSI:
                z_mat = self._materialize_zone(z)
                new_z, created = insert_palette_node(z_mat, sym, pos)
                created_box.append(created)
                return new_z

            self._session.apply_zone_edit(zone.zone_id, _place_op, f"Wstawienie {sym.value}")
            self._fallback_positions.clear()
            new_id = created_box[0].node_id
            self._update_selection(node_ids=(new_id,))
            self._notify_mutated()
            self.redraw()
            return HitTestResult(
                kind=HitTargetKind.NODE,
                target_id=new_id,
                projected_world=pos,
                distance_world=0.0,
            )

        hit = self.hit_test_direct(sx, sy)
        if self._tool_mode == EditorToolMode.DRAW_EDGE:
            if hit.kind == HitTargetKind.NODE and hit.target_id is not None:
                if self._draw_edge_source_id is None:
                    self._draw_edge_source_id = hit.target_id
                    self._hover_world = hit.projected_world
                    self._update_selection(node_ids=(hit.target_id,))
                    self.redraw()
                    return hit
                if hit.target_id != self._draw_edge_source_id:
                    edge_id = self._connect_two_nodes(
                        zone,
                        self._draw_edge_source_id,
                        hit.target_id,
                    )
                    self._draw_edge_source_id = None
                    self._hover_world = None
                    self.redraw()
                    return HitTestResult(kind=HitTargetKind.EDGE, target_id=edge_id, alpha=1.0)
            return hit

        if hit.kind == HitTargetKind.NODE and hit.target_id is not None:
            cur_nodes = list(_sel_node_ids(self._session.selection))
            if additive:
                if hit.target_id in cur_nodes:
                    cur_nodes.remove(hit.target_id)
                else:
                    cur_nodes.append(hit.target_id)
                self._update_selection(
                    node_ids=cur_nodes,
                    edge_ids=_sel_edge_ids(self._session.selection),
                )
            elif hit.target_id not in cur_nodes:
                self._update_selection(node_ids=(hit.target_id,))
            drag_ids = _sel_node_ids(self._session.selection) or (hit.target_id,)
            self._drag_kind = "node"
            self._is_dragging = False
            self._drag_start_screen = scr_pt
            self._drag_last_screen = scr_pt
            self._drag_start_world = screen_to_world(self._camera, scr_pt)
            self._drag_primary_node_id = hit.target_id
            self._drag_node_ids = drag_ids
            self._drag_origin_positions = {
                n.node_id: self._node_world_pos(n) for n in zone.nodes if n.node_id in drag_ids
            }
            self._drag_preview_positions = dict(self._drag_origin_positions)
            self.redraw()
            return hit

        label_edge_id = self._hit_test_label_rect(sx, sy)
        if label_edge_id is not None:
            self._update_selection(edge_ids=(label_edge_id,))
            self._drag_kind = "label"
            self._is_dragging = False
            self._drag_start_screen = scr_pt
            self._drag_last_screen = scr_pt
            self._drag_label_edge_id = label_edge_id
            self._drag_label_init_offset = self.get_label_offset(label_edge_id)
            self.redraw()
            return HitTestResult(kind=HitTargetKind.EDGE, target_id=label_edge_id, alpha=0.5)

        if hit.kind == HitTargetKind.EDGE and hit.target_id is not None:
            cur_edges = list(_sel_edge_ids(self._session.selection))
            if additive:
                if hit.target_id in cur_edges:
                    cur_edges.remove(hit.target_id)
                else:
                    cur_edges.append(hit.target_id)
                self._update_selection(
                    node_ids=_sel_node_ids(self._session.selection),
                    edge_ids=cur_edges,
                )
            else:
                self._update_selection(edge_ids=(hit.target_id,))
            self.redraw()
            return hit

        if not additive and (
            _sel_node_ids(self._session.selection) or _sel_edge_ids(self._session.selection)
        ):
            self._update_selection()
            self.redraw()
        return hit

    def handle_pointer_move(self, x_px: float, y_px: float, *, shift: bool = False) -> None:
        sx = _require_finite(x_px, "x_px")
        sy = _require_finite(y_px, "y_px")
        scr_pt = CanvasPoint2D(sx, sy)

        if self._drag_kind == "pan":
            dx = sx - self._drag_last_screen.x
            dy = sy - self._drag_last_screen.y
            self._drag_last_screen = scr_pt
            if abs(dx) > 0.0 or abs(dy) > 0.0:
                self._is_dragging = True
                self.pan_by_pixels(dx, dy)
            return

        if self._drag_kind == "node" and self._drag_primary_node_id is not None:
            self._is_dragging = True
            dx_w, dy_w = self._compute_node_drag_delta(scr_pt, shift=shift)
            self._drag_preview_positions = {
                nid: CanvasPoint2D(orig.x + dx_w, orig.y + dy_w)
                for nid, orig in self._drag_origin_positions.items()
            }
            self.redraw()
            return

        if self._drag_kind == "label" and self._drag_label_edge_id is not None:
            self._is_dragging = True
            dx_px = sx - self._drag_start_screen.x
            dy_px = sy - self._drag_start_screen.y
            self._drag_label_preview_offset = CanvasPoint2D(
                self._drag_label_init_offset.x + dx_px,
                self._drag_label_init_offset.y + dy_px,
            )
            self.redraw()
            return

        zone = self._get_active_zone()
        if (
            self._tool_mode == EditorToolMode.CALIBRATE_UNDERLAY
            and len(self._calibration_points_world) == 1
        ):
            self._hover_world = screen_to_world(self._camera, scr_pt)
            self.redraw()
            return

        if (
            self._tool_mode == EditorToolMode.MEASURE_RULER
            and len(self._ruler_points_world) >= 1
        ):
            raw_w = screen_to_world(self._camera, scr_pt)
            self._hover_world = (
                snap_angle_45(self._ruler_points_world[-1], raw_w)
                if shift
                else raw_w
            )
            self.redraw()
            return

        if (
            self._tool_mode == EditorToolMode.DRAW_EDGE
            and self._draw_edge_source_id is not None
            and zone is not None
        ):
            raw_w = screen_to_world(self._camera, scr_pt)
            src_node = next(
                (n for n in zone.nodes if n.node_id == self._draw_edge_source_id),
                None,
            )
            if src_node is not None:
                src_pos = self._node_world_pos(src_node)
                self._hover_world = (
                    snap_angle_45(src_pos, raw_w)
                    if shift
                    else snap_point_to_grid(raw_w, self._grid_step, enabled=self._snap_to_grid)
                )
                self.redraw()

        self._update_hover_tooltip(sx, sy)

    def handle_pointer_up(self, x_px: float, y_px: float, *, shift: bool = False) -> None:
        sx = _require_finite(x_px, "x_px")
        sy = _require_finite(y_px, "y_px")
        scr_pt = CanvasPoint2D(sx, sy)
        zone = self._get_active_zone()

        if (
            self._drag_kind == "node"
            and self._drag_primary_node_id is not None
            and zone is not None
        ):
            dx_w, dy_w = self._compute_node_drag_delta(scr_pt, shift=shift)
            node_ids = self._drag_node_ids
            self._reset_drag_state()
            if abs(dx_w) > 1e-9 or abs(dy_w) > 1e-9:

                def _move_op(z: ProjectZoneSI) -> ProjectZoneSI:
                    z_mat = self._materialize_zone(z)
                    return move_nodes(z_mat, node_ids, dx_w, dy_w, snap_to_grid=False)

                self._session.apply_zone_edit(zone.zone_id, _move_op, "Przesuniecie wezla")
                self._fallback_positions.clear()
                self._notify_mutated()
            self.redraw()
            return

        if self._drag_kind == "label" and self._drag_label_edge_id is not None:
            edge_id = self._drag_label_edge_id
            dx_px = sx - self._drag_start_screen.x
            dy_px = sy - self._drag_start_screen.y
            new_offset = CanvasPoint2D(
                self._drag_label_init_offset.x + dx_px,
                self._drag_label_init_offset.y + dy_px,
            )
            self._reset_drag_state()
            if abs(dx_px) > 1e-9 or abs(dy_px) > 1e-9:
                if zone is not None and any(e.edge_id == edge_id for e in zone.edges):
                    self._commit_edge_label_offset(zone, edge_id, new_offset)
                else:
                    self._label_offsets[edge_id] = new_offset
            self.redraw()
            return

        if (
            self._tool_mode == EditorToolMode.DRAW_EDGE
            and self._draw_edge_source_id is not None
            and zone is not None
        ):
            hit = self.hit_test_direct(sx, sy)
            if hit.kind == HitTargetKind.NODE and hit.target_id not in (
                None,
                self._draw_edge_source_id,
            ):
                self._connect_two_nodes(zone, self._draw_edge_source_id, str(hit.target_id))
                self._draw_edge_source_id = None
                self._hover_world = None
                self.redraw()
                return

        self._reset_drag_state()
        self.redraw()

    def build_context_menu_actions(self, x_px: float, y_px: float) -> tuple[str, ...]:
        spec = self._build_context_menu_spec(x_px, y_px)
        return tuple(label for label, callback in spec if callback is not None)

    def apply_quick_fix(self, edge_id: str) -> QuickFixSuggestion | None:
        zone = self._get_active_zone()
        if zone is None or all(e.edge_id != edge_id for e in zone.edges):
            return None
        zone_report = _extract_zone_report(self._session.calc_snapshot(), zone.zone_id)
        suggestion = suggest_quick_fix_pipe(zone, edge_id, zone_report, self._catalog_repo)
        if suggestion is None:
            return None
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: apply_pipe_to_edge(z, edge_id, suggestion.suggested_pipe),
            suggestion.button_text_ascii_pl,
            immediate_calc=True,
        )
        self._update_selection(edge_ids=(edge_id,))
        self._notify_mutated()
        self._emit_status(suggestion.button_text_ascii_pl)
        self.redraw()
        return suggestion

    def split_edge_at(self, edge_id: str, alpha: float = 0.5) -> bool:
        alpha_val = _require_finite(alpha, "alpha")
        zone = self._get_active_zone()
        if zone is None or all(e.edge_id != edge_id for e in zone.edges):
            return False
        new_node_box: list[str] = []

        def _split_op(z: ProjectZoneSI) -> ProjectZoneSI:
            z_mat = self._materialize_zone(z)
            res = split_edge_with_node(z_mat, edge_id, alpha=alpha_val)
            new_node_box.append(res.new_node_id)
            return res.zone

        self._session.apply_zone_edit(zone.zone_id, _split_op, f"Podzial rury {edge_id}")
        self._fallback_positions.clear()
        self._label_offsets.pop(edge_id, None)
        if new_node_box:
            self._update_selection(node_ids=(new_node_box[0],))
        self._notify_mutated()
        self.redraw()
        return True

    def reverse_edge(self, edge_id: str) -> bool:
        zone = self._get_active_zone()
        if zone is None or all(e.edge_id != edge_id for e in zone.edges):
            return False
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: reverse_zone_edge(z, edge_id),
            f"Odwrocenie kierunku rury {edge_id}",
        )
        self._update_selection(edge_ids=(edge_id,))
        self._notify_mutated()
        self.redraw()
        return True

    def duplicate_node(self, node_id: str) -> str | None:
        zone = self._get_active_zone()
        if zone is None or all(n.node_id != node_id for n in zone.nodes):
            return None
        dup_box: list[str] = []

        def _dup_op(z: ProjectZoneSI) -> ProjectZoneSI:
            z_mat = self._materialize_zone(z)
            new_z, dup_node = duplicate_zone_node(z_mat, node_id)
            dup_box.append(dup_node.node_id)
            return new_z

        self._session.apply_zone_edit(zone.zone_id, _dup_op, f"Duplikacja wezla {node_id}")
        self._fallback_positions.clear()
        dup_id = dup_box[0] if dup_box else None
        if dup_id is not None:
            self._update_selection(node_ids=(dup_id,))
        self._notify_mutated()
        self.redraw()
        return dup_id

    def delete_selected_elements(self) -> bool:
        zone = self._get_active_zone()
        if zone is None:
            return False
        sel = self._session.selection
        valid_nodes = [
            nid for nid in _sel_node_ids(sel) if any(n.node_id == nid for n in zone.nodes)
        ]
        valid_edges = [
            eid for eid in _sel_edge_ids(sel) if any(e.edge_id == eid for e in zone.edges)
        ]
        if not valid_nodes and not valid_edges:
            return False
        return self._delete_targets(zone, node_ids=valid_nodes, edge_ids=valid_edges)

    def apply_auto_layout(self) -> bool:
        zone = self._get_active_zone()
        if zone is None or not zone.nodes:
            return False
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: auto_layout_zone_tree(z, only_missing_positions=False),
            "Auto-uklad drzewa strefy",
        )
        self._fallback_positions.clear()
        self._notify_mutated()
        self.fit_to_zone()
        return True

    def redraw(self) -> None:
        self._canvas.delete("all")
        self._rendered_label_rects.clear()
        vw, vh = self._viewport_size()
        zone = self._get_active_zone()
        self._render_zone_underlay(zone, vw, vh)

        if self._show_grid:
            self._draw_grid(vw, vh)

        if zone is None:
            self._lower_underlay_if_rendered()
            return
        view = self._session.build_zone_presentation_view(zone.zone_id)
        sel = self._session.selection
        sel_edges = set(_sel_edge_ids(sel))
        sel_nodes = set(_sel_node_ids(sel))
        edge_pts_by_id: dict[str, list[CanvasPoint2D]] = {}
        for edge in zone.edges:
            poly_w = self._edge_world_polyline(zone, edge)
            pts_px = [world_to_screen(self._camera, pt) for pt in poly_w]
            edge_pts_by_id[edge.edge_id] = pts_px
            self._draw_edge(zone, edge, pts_px, view, selected=edge.edge_id in sel_edges)

        obstacles: list[CanvasRect2D] = []
        for node in zone.nodes:
            rect = self._draw_node(zone, node, view, selected=node.node_id in sel_nodes)
            obstacles.append(rect)

        for edge in zone.edges:
            pts_px = edge_pts_by_id.get(edge.edge_id, [])
            if len(pts_px) >= 2:
                rect = self._draw_edge_label(zone, edge, pts_px, view, vw, vh, obstacles)
                obstacles.append(rect)

        if (
            self._tool_mode == EditorToolMode.DRAW_EDGE
            and self._draw_edge_source_id is not None
            and self._hover_world is not None
        ):
            src = next((n for n in zone.nodes if n.node_id == self._draw_edge_source_id), None)
            if src is not None:
                p0 = world_to_screen(self._camera, self._node_world_pos(src))
                p1 = world_to_screen(self._camera, self._hover_world)
                self._canvas.create_line(
                    p0.x,
                    p0.y,
                    p1.x,
                    p1.y,
                    fill=_SELECT_COLOR,
                    width=2.0,
                    dash=(5, 3),
                    tags=("draw_edge_preview",),
                )

        self._draw_underlay_tools_overlay()
        self._lower_underlay_if_rendered()

    def _draw_underlay_tools_overlay(self) -> None:
        if self._calibration_points_world:
            scr_pts = [
                world_to_screen(self._camera, pt)
                for pt in self._calibration_points_world
            ]
            for pt in scr_pts:
                self._canvas.create_oval(
                    pt.x - 5.0,
                    pt.y - 5.0,
                    pt.x + 5.0,
                    pt.y + 5.0,
                    outline=_CALIBRATION_COLOR,
                    width=2.0,
                    tags=("calibration_overlay",),
                )
            if len(scr_pts) == 2:
                self._canvas.create_line(
                    scr_pts[0].x,
                    scr_pts[0].y,
                    scr_pts[1].x,
                    scr_pts[1].y,
                    fill=_CALIBRATION_COLOR,
                    width=2.0,
                    tags=("calibration_overlay",),
                )
            elif (
                len(scr_pts) == 1
                and self._tool_mode == EditorToolMode.CALIBRATE_UNDERLAY
                and self._hover_world is not None
            ):
                hp = world_to_screen(self._camera, self._hover_world)
                self._canvas.create_line(
                    scr_pts[0].x,
                    scr_pts[0].y,
                    hp.x,
                    hp.y,
                    fill=_CALIBRATION_COLOR,
                    width=2.0,
                    dash=(5, 3),
                    tags=("calibration_overlay",),
                )

        if self._ruler_points_world:
            scr_pts = [
                world_to_screen(self._camera, pt) for pt in self._ruler_points_world
            ]
            for pt in scr_pts:
                self._canvas.create_oval(
                    pt.x - 4.0,
                    pt.y - 4.0,
                    pt.x + 4.0,
                    pt.y + 4.0,
                    fill=_RULER_COLOR,
                    outline=_RULER_COLOR,
                    tags=("ruler_overlay",),
                )
            if len(scr_pts) >= 2:
                coords: list[float] = []
                for pt in scr_pts:
                    coords.extend((pt.x, pt.y))
                self._canvas.create_line(
                    *coords,
                    fill=_RULER_COLOR,
                    width=2.5,
                    tags=("ruler_overlay",),
                )
                measurement = self.ruler_measurement
                if measurement is not None:
                    label_text = (
                        f"L = {measurement.total_physical_length_m:.2f} m"
                        if measurement.is_calibrated
                        and measurement.total_physical_length_m is not None
                        else f"L = {measurement.total_world_length:.1f} jedn."
                    )
                    last_pt = scr_pts[-1]
                    self._canvas.create_text(
                        last_pt.x + 10.0,
                        last_pt.y - 12.0,
                        text=label_text,
                        fill=_RULER_COLOR,
                        anchor="w",
                        font=("TkDefaultFont", 9, "bold"),
                        tags=("ruler_overlay",),
                    )
            if (
                self._tool_mode == EditorToolMode.MEASURE_RULER
                and self._hover_world is not None
            ):
                hp = world_to_screen(self._camera, self._hover_world)
                self._canvas.create_line(
                    scr_pts[-1].x,
                    scr_pts[-1].y,
                    hp.x,
                    hp.y,
                    fill=_RULER_COLOR,
                    width=2.0,
                    dash=(4, 3),
                    tags=("ruler_overlay",),
                )

    def _render_zone_underlay(
        self,
        zone: ProjectZoneSI | None,
        vw: float,
        vh: float,
    ) -> None:
        if zone is None or zone.underlay is None:
            self._underlay_renderer.invalidate()
            self._last_underlay_frame = None
            self._last_underlay_error_key = None
            return

        base_dir = (
            self._session.project_path.parent
            if self._session.project_path is not None
            else None
        )
        spec = _underlay_to_spec(zone.underlay)
        frame = self._underlay_renderer.render_to_canvas(
            self._canvas,
            self._camera,
            spec,
            max(1, int(round(vw))),
            max(1, int(round(vh))),
            base_dir=base_dir,
            tag="underlay",
        )
        self._last_underlay_frame = frame
        if frame.status in (
            UnderlayRenderStatus.MISSING_FILE,
            UnderlayRenderStatus.LOAD_ERROR,
        ):
            err_key = (zone.underlay.image_path, frame.message_ascii_pl)
            if err_key != self._last_underlay_error_key:
                self._last_underlay_error_key = err_key
                if self._on_status_message is not None and frame.message_ascii_pl:
                    self._on_status_message(frame.message_ascii_pl)
        else:
            self._last_underlay_error_key = None

    def _lower_underlay_if_rendered(self) -> None:
        if (
            self._last_underlay_frame is not None
            and self._last_underlay_frame.status == UnderlayRenderStatus.RENDERED
        ):
            self._canvas.tag_lower("underlay")

    def _draw_grid(self, vw: float, vh: float) -> None:
        scale = self._camera.scale
        if scale <= 0.0:
            return
        step_w = self._grid_step
        while step_w * scale < 10.0:
            step_w *= 2.0
        top_left_w = screen_to_world(self._camera, CanvasPoint2D(0.0, 0.0))
        bot_right_w = screen_to_world(self._camera, CanvasPoint2D(vw, vh))
        x_start = math.floor(min(top_left_w.x, bot_right_w.x) / step_w) * step_w
        x_end = math.ceil(max(top_left_w.x, bot_right_w.x) / step_w) * step_w
        y_start = math.floor(min(top_left_w.y, bot_right_w.y) / step_w) * step_w
        y_end = math.ceil(max(top_left_w.y, bot_right_w.y) / step_w) * step_w

        n_x = int(min(200, max(0, (x_end - x_start) / step_w)))
        for idx in range(n_x + 1):
            wx = x_start + idx * step_w
            sx = world_to_screen(self._camera, CanvasPoint2D(wx, 0.0)).x
            self._canvas.create_line(sx, 0.0, sx, vh, fill=_GRID_COLOR, tags=("grid",))

        n_y = int(min(200, max(0, (y_end - y_start) / step_w)))
        for idx in range(n_y + 1):
            wy = y_start + idx * step_w
            sy = world_to_screen(self._camera, CanvasPoint2D(0.0, wy)).y
            self._canvas.create_line(0.0, sy, vw, sy, fill=_GRID_COLOR, tags=("grid",))

    def _resolve_color(
        self,
        zone: ProjectZoneSI,
        diag_hex: str,
    ) -> str:
        if self._color_scheme == ColorSchemeMode.ZONE:
            return _ZONE_PALETTE.get(zone.zone_type, "#475569")
        return diag_hex

    def _draw_edge(
        self,
        zone: ProjectZoneSI,
        edge: ProjectEdgeSI,
        pts_px: Sequence[CanvasPoint2D],
        view: ZonePresentationView,
        *,
        selected: bool,
    ) -> None:
        if len(pts_px) < 2:
            return
        style = view.get_edge_style(edge.edge_id)
        color = self._resolve_color(zone, style.color_hex)
        coords: list[float] = []
        for pt in pts_px:
            coords.extend((pt.x, pt.y))
        if selected:
            self._canvas.create_line(
                *coords,
                fill=_SELECT_COLOR,
                width=style.line_width_px + 4.0,
                capstyle=tk.ROUND,
                joinstyle=tk.ROUND,
                tags=("edge_selection", f"edge:{edge.edge_id}"),
            )
        self._canvas.create_line(
            *coords,
            fill=color,
            width=style.line_width_px,
            dash=(6, 4) if style.dashed else (),
            capstyle=tk.ROUND,
            joinstyle=tk.ROUND,
            tags=("edge", f"edge:{edge.edge_id}"),
        )
        mid_idx = len(pts_px) // 2 - 1
        a, b = pts_px[mid_idx], pts_px[mid_idx + 1]
        seg_len = math.hypot(b.x - a.x, b.y - a.y)
        if seg_len >= 12.0:
            ux, uy = (b.x - a.x) / seg_len, (b.y - a.y) / seg_len
            mx, my = a.x + 0.55 * (b.x - a.x), a.y + 0.55 * (b.y - a.y)
            px, py = -uy, ux
            tip_x, tip_y = mx + 6.0 * ux, my + 6.0 * uy
            base_x, base_y = mx - 5.0 * ux, my - 5.0 * uy
            self._canvas.create_polygon(
                tip_x,
                tip_y,
                base_x + 4.2 * px,
                base_y + 4.2 * py,
                base_x - 4.2 * px,
                base_y - 4.2 * py,
                fill=color,
                outline=color,
                tags=("flow_arrow", f"edge:{edge.edge_id}"),
            )

    def _draw_node(
        self,
        zone: ProjectZoneSI,
        node: ProjectNodeSI,
        view: ZonePresentationView,
        *,
        selected: bool,
    ) -> CanvasRect2D:
        pos_w = self._node_world_pos(node)
        scr = world_to_screen(self._camera, pos_w)
        cx, cy = scr.x, scr.y
        style = view.get_node_style(node.node_id)
        stroke = self._resolve_color(zone, style.color_hex)
        symbol = infer_node_symbol_kind(node, zone.zone_type)
        r = max(10.0, min(26.0, DEFAULT_NODE_RADIUS_WORLD * self._camera.scale))
        tags = ("node", f"node:{node.node_id}", f"symbol:{symbol.value}")

        if selected:
            hr = r * 0.7 if symbol == SchematicSymbolKind.TEE else r * 1.55
            self._canvas.create_oval(
                cx - hr,
                cy - hr,
                cx + hr,
                cy + hr,
                outline=_SELECT_COLOR,
                width=2.5,
                dash=(4, 2),
                tags=("node_selection", f"node:{node.node_id}"),
            )

        if symbol == SchematicSymbolKind.EVAPORATOR:
            rx, ry = 1.35 * r, 0.9 * r
            self._canvas.create_rectangle(
                cx - rx,
                cy - ry,
                cx + rx,
                cy + ry,
                fill="#FFFFFF",
                outline=stroke,
                width=2.0,
                tags=tags,
            )
            self._canvas.create_line(
                cx - 0.9 * rx,
                cy - 0.45 * ry,
                cx - 0.3 * rx,
                cy + 0.45 * ry,
                cx + 0.3 * rx,
                cy - 0.45 * ry,
                cx + 0.9 * rx,
                cy + 0.45 * ry,
                fill=stroke,
                width=1.6,
                tags=tags,
            )
            bbox = CanvasRect2D(cx - rx, cy - ry, cx + rx, cy + ry)
        elif symbol == SchematicSymbolKind.COMPRESSOR:
            self._canvas.create_oval(
                cx - r,
                cy - r,
                cx + r,
                cy + r,
                fill="#FFFFFF",
                outline=stroke,
                width=2.0,
                tags=tags,
            )
            self._canvas.create_polygon(
                cx - 0.55 * r,
                cy - 0.65 * r,
                cx - 0.55 * r,
                cy + 0.65 * r,
                cx + 0.65 * r,
                cy + 0.32 * r,
                cx + 0.65 * r,
                cy - 0.32 * r,
                fill="",
                outline=stroke,
                width=1.6,
                tags=tags,
            )
            bbox = CanvasRect2D(cx - r, cy - r, cx + r, cy + r)
        elif symbol == SchematicSymbolKind.CONDENSER:
            rx, ry = 1.35 * r, 0.9 * r
            self._canvas.create_rectangle(
                cx - rx,
                cy - ry,
                cx + rx,
                cy + ry,
                fill="#FFFFFF",
                outline=stroke,
                width=2.0,
                tags=tags,
            )
            self._canvas.create_line(
                cx - 0.85 * rx,
                cy - 0.35 * ry,
                cx + 0.85 * rx,
                cy - 0.35 * ry,
                cx - 0.85 * rx,
                cy + 0.35 * ry,
                cx + 0.85 * rx,
                cy + 0.35 * ry,
                fill=stroke,
                width=1.5,
                tags=tags,
            )
            bbox = CanvasRect2D(cx - rx, cy - ry, cx + rx, cy + ry)
        elif symbol == SchematicSymbolKind.VALVE:
            vx, vy = 0.95 * r, 0.65 * r
            self._canvas.create_polygon(
                cx - vx,
                cy - vy,
                cx - vx,
                cy + vy,
                cx,
                cy,
                fill="#FFFFFF",
                outline=stroke,
                width=1.8,
                tags=tags,
            )
            self._canvas.create_polygon(
                cx + vx,
                cy - vy,
                cx + vx,
                cy + vy,
                cx,
                cy,
                fill="#FFFFFF",
                outline=stroke,
                width=1.8,
                tags=tags,
            )
            bbox = CanvasRect2D(cx - vx, cy - vy, cx + vx, cy + vy)
        else:
            rt = max(4.0, 0.42 * r)
            self._canvas.create_oval(
                cx - rt,
                cy - rt,
                cx + rt,
                cy + rt,
                fill=stroke,
                outline="#FFFFFF",
                width=1.5,
                tags=tags,
            )
            bbox = CanvasRect2D(cx - rt, cy - rt, cx + rt, cy + rt)

        if symbol != SchematicSymbolKind.TEE or selected:
            caption = node.label if node.label else node.node_id
            self._canvas.create_text(
                cx,
                bbox.y_max + 10.0,
                text=caption,
                fill=_LABEL_TEXT_COLOR,
                tags=("node_label", f"node_label:{node.node_id}"),
            )
        if style.has_error_badge:
            self._canvas.create_text(
                bbox.x_max + 6.0,
                bbox.y_min - 4.0,
                text="!",
                fill="#DC2626",
                tags=("error_badge", f"node:{node.node_id}"),
            )
        return bbox

    def _draw_edge_label(
        self,
        zone: ProjectZoneSI,
        edge: ProjectEdgeSI,
        pts_px: Sequence[CanvasPoint2D],
        view: ZonePresentationView,
        vw: float,
        vh: float,
        obstacles: Sequence[CanvasRect2D],
    ) -> CanvasRect2D:
        style = view.get_edge_style(edge.edge_id)
        lbl_view = view.get_edge_label(edge.edge_id)
        two_line = format_two_line_edge_label(lbl_view, style.level)
        placement = compute_edge_label_placement(
            pts_px,
            vw,
            vh,
            obstacle_rects_px=obstacles,
            user_offset_px=self.get_label_offset(edge.edge_id),
        )
        rect = placement.bbox_px
        self._rendered_label_rects[edge.edge_id] = rect
        border_color = self._resolve_color(zone, style.color_hex)
        self._canvas.create_rectangle(
            rect.x_min,
            rect.y_min,
            rect.x_max,
            rect.y_max,
            fill="#FFFFFF",
            outline=border_color,
            width=1.0,
            tags=("edge_label", "edge_label_bg", f"edge_label:{edge.edge_id}"),
        )
        self._canvas.create_text(
            placement.center_px.x,
            placement.center_px.y,
            text=two_line.full_text,
            fill=_LABEL_TEXT_COLOR,
            justify=tk.CENTER,
            tags=("edge_label", "edge_label_text", f"edge_label:{edge.edge_id}"),
        )
        return rect

    def _build_context_menu_spec(
        self,
        x_px: float,
        y_px: float,
    ) -> list[tuple[str, Callable[[], None] | None]]:
        sx = _require_finite(x_px, "x_px")
        sy = _require_finite(y_px, "y_px")
        zone = self._get_active_zone()
        hit = self.hit_test_direct(sx, sy)
        items: list[tuple[str, Callable[[], None] | None]] = []

        if zone is not None and hit.kind == HitTargetKind.EDGE and hit.target_id is not None:
            eid = hit.target_id
            alpha = hit.alpha if hit.alpha is not None else 0.5
            z_rep = _extract_zone_report(self._session.calc_snapshot(), zone.zone_id)
            fix = suggest_quick_fix_pipe(zone, eid, z_rep, self._catalog_repo)
            if fix is not None:
                items.append((fix.button_text_ascii_pl, lambda e=eid: self._run_quick_fix_cmd(e)))
                items.append(("", None))
            items.append(
                (
                    "Wstaw trojnik tutaj",
                    lambda e=eid, a=alpha: self._ignore(self.split_edge_at(e, a)),
                )
            )
            items.append(("Odwroc kierunek rury", lambda e=eid: self._ignore(self.reverse_edge(e))))
            items.append(("Otworz w Szybka rura", lambda e=eid: self._open_quick_pipe_cmd(e)))
            items.append(("Otworz w Ksztaltki", lambda e=eid: self._open_fittings_cmd(e)))
            items.append(("", None))
            items.append(
                (
                    "Usun rure",
                    lambda z=zone, e=eid: self._ignore(self._delete_targets(z, edge_ids=(e,))),
                )
            )
            return items

        if zone is not None and hit.kind == HitTargetKind.NODE and hit.target_id is not None:
            nid = hit.target_id
            items.append(("Polacz rura z...", lambda n=nid: self.set_tool_draw_edge(n)))
            items.append(("Duplikuj wezel", lambda n=nid: self._ignore(self.duplicate_node(n))))
            items.append(
                ("Wycentruj widok", lambda n=nid: self._ignore(self.center_on_target("node", n)))
            )
            items.append(("", None))
            items.append(
                (
                    "Usun wezel",
                    lambda z=zone, n=nid: self._ignore(self._delete_targets(z, node_ids=(n,))),
                )
            )
            return items

        items.append(
            (
                "Wstaw parownik tutaj",
                lambda: self._place_from_menu(SchematicSymbolKind.EVAPORATOR, sx, sy),
            )
        )
        items.append(
            (
                "Wstaw sprezarke tutaj",
                lambda: self._place_from_menu(SchematicSymbolKind.COMPRESSOR, sx, sy),
            )
        )
        items.append(
            (
                "Wstaw skraplacz tutaj",
                lambda: self._place_from_menu(SchematicSymbolKind.CONDENSER, sx, sy),
            )
        )
        items.append(
            ("Wstaw trojnik tutaj", lambda: self._place_from_menu(SchematicSymbolKind.TEE, sx, sy))
        )
        items.append(
            (
                "Wstaw zawor tutaj",
                lambda: self._place_from_menu(SchematicSymbolKind.VALVE, sx, sy),
            )
        )
        items.append(("", None))
        items.append(("Dopasuj kadr", lambda: self._ignore(self.fit_to_zone())))
        items.append(("Auto-uklad drzewa", lambda: self._ignore(self.apply_auto_layout())))
        items.append(("Przelacz siatke", lambda: self.set_show_grid(not self._show_grid)))
        return items

    def _bind_events(self) -> None:
        self._canvas.bind("<Configure>", self._on_configure)
        self._canvas.bind("<ButtonPress-1>", self._on_lmb_down)
        self._canvas.bind("<B1-Motion>", self._on_lmb_move)
        self._canvas.bind("<ButtonRelease-1>", self._on_lmb_up)
        self._canvas.bind("<Motion>", self._on_motion)
        self._canvas.bind("<ButtonPress-2>", self._on_mmb_down)
        self._canvas.bind("<B2-Motion>", self._on_mmb_move)
        self._canvas.bind("<ButtonRelease-2>", self._on_mmb_up)
        self._canvas.bind("<Double-Button-2>", lambda _e: self.fit_to_zone())
        self._canvas.bind("<ButtonPress-3>", self._on_rmb_down)
        self._canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self._canvas.bind(
            "<Button-4>", lambda e: self.zoom_at_screen_point(ZOOM_STEP_FACTOR, e.x, e.y)
        )
        self._canvas.bind(
            "<Button-5>", lambda e: self.zoom_at_screen_point(1.0 / ZOOM_STEP_FACTOR, e.x, e.y)
        )
        self._canvas.bind("<KeyPress-space>", self._on_space_down)
        self._canvas.bind("<KeyRelease-space>", self._on_space_up)
        self._canvas.bind("<KeyPress-Escape>", lambda _e: self.set_tool_select())
        self._canvas.bind("<KeyPress-f>", lambda _e: self.fit_to_zone())
        self._canvas.bind("<KeyPress-F>", lambda _e: self.fit_to_zone())
        self._canvas.bind("<KeyPress-Delete>", lambda _e: self.delete_selected_elements())
        self._canvas.bind("<KeyPress-BackSpace>", lambda _e: self.delete_selected_elements())

    def _on_configure(self, event: tk.Event[tk.Misc]) -> None:
        if event.width > 4 and event.height > 4:
            self._cfg_width = int(event.width)
            self._cfg_height = int(event.height)
            self.redraw()

    def _on_lmb_down(self, event: tk.Event[tk.Misc]) -> None:
        self._canvas.focus_set()
        shift = bool(int(getattr(event, "state", 0)) & 0x0001)
        ctrl = bool(int(getattr(event, "state", 0)) & 0x0004)
        self.handle_pointer_down(float(event.x), float(event.y), additive=ctrl, shift=shift)

    def _on_lmb_move(self, event: tk.Event[tk.Misc]) -> None:
        shift = bool(int(getattr(event, "state", 0)) & 0x0001)
        self.handle_pointer_move(float(event.x), float(event.y), shift=shift)

    def _on_lmb_up(self, event: tk.Event[tk.Misc]) -> None:
        shift = bool(int(getattr(event, "state", 0)) & 0x0001)
        self.handle_pointer_up(float(event.x), float(event.y), shift=shift)

    def _on_motion(self, event: tk.Event[tk.Misc]) -> None:
        shift = bool(int(getattr(event, "state", 0)) & 0x0001)
        self.handle_pointer_move(float(event.x), float(event.y), shift=shift)

    def _on_mmb_down(self, event: tk.Event[tk.Misc]) -> None:
        self._canvas.focus_set()
        pt = CanvasPoint2D(float(event.x), float(event.y))
        self._drag_kind = "pan"
        self._is_dragging = False
        self._drag_start_screen = pt
        self._drag_last_screen = pt

    def _on_mmb_move(self, event: tk.Event[tk.Misc]) -> None:
        if self._drag_kind == "pan":
            self.handle_pointer_move(float(event.x), float(event.y))

    def _on_mmb_up(self, _event: tk.Event[tk.Misc]) -> None:
        self._reset_drag_state()

    def _on_rmb_down(self, event: tk.Event[tk.Misc]) -> None:
        self._canvas.focus_set()
        sx, sy = float(event.x), float(event.y)
        hit = self.hit_test_direct(sx, sy)
        if hit.kind == HitTargetKind.NODE and hit.target_id is not None:
            if hit.target_id not in _sel_node_ids(self._session.selection):
                self._update_selection(node_ids=(hit.target_id,))
        elif hit.kind == HitTargetKind.EDGE and hit.target_id is not None:
            if hit.target_id not in _sel_edge_ids(self._session.selection):
                self._update_selection(edge_ids=(hit.target_id,))
        self._context_menu.delete(0, tk.END)
        for label, cb in self._build_context_menu_spec(sx, sy):
            if cb is None:
                self._context_menu.add_separator()
            else:
                self._context_menu.add_command(label=label, command=cb)
        try:
            self._context_menu.tk_popup(int(event.x_root), int(event.y_root))
        finally:
            self._context_menu.grab_release()

    def _on_mouse_wheel(self, event: tk.Event[tk.Misc]) -> None:
        delta = int(getattr(event, "delta", 0))
        if delta != 0:
            factor = ZOOM_STEP_FACTOR if delta > 0 else 1.0 / ZOOM_STEP_FACTOR
            self.zoom_at_screen_point(factor, float(event.x), float(event.y))

    def _on_space_down(self, _event: tk.Event[tk.Misc]) -> None:
        self._space_pressed = True
        self._canvas.configure(cursor="fleur")

    def _on_space_up(self, _event: tk.Event[tk.Misc]) -> None:
        self._space_pressed = False
        if self._tool_mode == EditorToolMode.SELECT:
            self._canvas.configure(cursor="arrow")

    def _viewport_size(self) -> tuple[float, float]:
        w = float(self._canvas.winfo_width())
        h = float(self._canvas.winfo_height())
        return (w if w > 4.0 else float(self._cfg_width), h if h > 4.0 else float(self._cfg_height))

    def _get_active_zone(self) -> ProjectZoneSI | None:
        project = self._session.project
        zone_id = self._session.active_zone_id
        if zone_id is None:
            return project.zones[0] if project.zones else None
        for zone in project.zones:
            if zone.zone_id == zone_id:
                return zone
        return None

    def _node_world_pos(self, node: ProjectNodeSI) -> CanvasPoint2D:
        if node.node_id in self._drag_preview_positions:
            return self._drag_preview_positions[node.node_id]
        if node.canvas_pos is not None:
            return node.canvas_pos
        return self._fallback_positions.get(node.node_id, CanvasPoint2D(0.0, 0.0))

    def _materialize_zone(self, zone: ProjectZoneSI) -> ProjectZoneSI:
        out = zone
        for node in zone.nodes:
            if node.canvas_pos is None:
                fb = self._fallback_positions.get(node.node_id, CanvasPoint2D(0.0, 0.0))
                out = upsert_zone_node(
                    out,
                    ProjectNodeSI(
                        node_id=node.node_id,
                        role=node.role,
                        label=node.label,
                        elevation_m=node.elevation_m,
                        canvas_pos=fb,
                    ),
                )
        return out

    def _edge_world_polyline(self, zone: ProjectZoneSI, edge: ProjectEdgeSI) -> list[CanvasPoint2D]:
        src = zone.get_node(edge.source_node_id)
        tgt = zone.get_node(edge.target_node_id)
        return [self._node_world_pos(src), *edge.waypoints, self._node_world_pos(tgt)]

    def _default_pipe_for_zone(self, zone: ProjectZoneSI) -> PipeSnapshotSI:
        if zone.edges:
            return zone.edges[-1].pipe
        specs = self._catalog_repo.list_pipes()
        if not specs:
            raise SchematicCanvasV2Error("Katalog rur jest pusty.")
        for spec in specs:
            snap = self._catalog_repo.snapshot_pipe(spec.pipe_id)
            if zone.fluid_name is None or zone.fluid_name not in snap.incompatible_fluids:
                return snap
        return self._catalog_repo.snapshot_pipe(specs[0].pipe_id)

    def _connect_two_nodes(self, zone: ProjectZoneSI, src_id: str, tgt_id: str) -> str:
        pipe = self._default_pipe_for_zone(zone)
        edge_box: list[str] = []

        def _conn_op(z: ProjectZoneSI) -> ProjectZoneSI:
            z_mat = self._materialize_zone(z)
            new_z, created_edge = connect_nodes_direct(
                z_mat,
                src_id,
                tgt_id,
                pipe,
                waypoints=(),
            )
            edge_box.append(created_edge.edge_id)
            return new_z

        self._session.apply_zone_edit(
            zone.zone_id,
            _conn_op,
            f"Polaczenie {src_id} -> {tgt_id}",
        )
        self._fallback_positions.clear()
        new_edge_id = edge_box[0]
        self._update_selection(edge_ids=(new_edge_id,))
        self._notify_mutated()
        return new_edge_id

    def _compute_node_drag_delta(
        self,
        scr_pt: CanvasPoint2D,
        *,
        shift: bool,
    ) -> tuple[float, float]:
        pid = self._drag_primary_node_id
        if pid is None or pid not in self._drag_origin_positions:
            return 0.0, 0.0
        origin = self._drag_origin_positions[pid]
        cur_w = screen_to_world(self._camera, scr_pt)
        raw_target = CanvasPoint2D(
            origin.x + (cur_w.x - self._drag_start_world.x),
            origin.y + (cur_w.y - self._drag_start_world.y),
        )
        target = (
            snap_angle_45(origin, raw_target)
            if shift
            else snap_point_to_grid(raw_target, self._grid_step, enabled=self._snap_to_grid)
        )
        return target.x - origin.x, target.y - origin.y

    def _hit_test_label_rect(self, sx: float, sy: float) -> str | None:
        for edge_id, rect in reversed(list(self._rendered_label_rects.items())):
            if rect.x_min <= sx <= rect.x_max and rect.y_min <= sy <= rect.y_max:
                return edge_id
        return None

    def _delete_targets(
        self,
        zone: ProjectZoneSI,
        *,
        node_ids: Sequence[str] = (),
        edge_ids: Sequence[str] = (),
    ) -> bool:
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: delete_elements(z, node_ids=node_ids, edge_ids=edge_ids),
            "Usuniecie elementow schematu",
        )
        updated = self._get_active_zone()
        alive_edges = {e.edge_id for e in updated.edges} if updated is not None else set()
        for k in list(self._label_offsets):
            if k not in alive_edges:
                self._label_offsets.pop(k, None)
        self._update_selection()
        self._notify_mutated()
        self.redraw()
        return True

    def _place_from_menu(self, symbol: SchematicSymbolKind, sx: float, sy: float) -> None:
        prev_mode = self._tool_mode
        prev_sym = self._active_palette_symbol
        self.set_tool_place_node(symbol)
        self.handle_pointer_down(sx, sy)
        self.handle_pointer_up(sx, sy)
        if prev_mode == EditorToolMode.SELECT or prev_sym is None:
            self.set_tool_select()

    def _run_quick_fix_cmd(self, edge_id: str) -> None:
        self.apply_quick_fix(edge_id)

    def _open_quick_pipe_cmd(self, edge_id: str) -> None:
        if self._on_open_in_quick_pipe is not None:
            self._on_open_in_quick_pipe(edge_id)

    def _open_fittings_cmd(self, edge_id: str) -> None:
        if self._on_open_in_fittings is not None:
            self._on_open_in_fittings(edge_id)

    def _update_hover_tooltip(self, sx: float, sy: float) -> None:
        zone = self._get_active_zone()
        if zone is None:
            self._active_tooltip_text = None
            return
        hit = self.hit_test_direct(sx, sy)
        view = self._session.build_zone_presentation_view(zone.zone_id)
        if hit.kind == HitTargetKind.NODE and hit.target_id is not None:
            txt = view.get_node_tooltip(hit.target_id)
            self._active_tooltip_text = txt if txt else None
        elif hit.kind == HitTargetKind.EDGE and hit.target_id is not None:
            txt = view.get_edge_tooltip(hit.target_id)
            self._active_tooltip_text = txt if txt else None
        else:
            self._active_tooltip_text = None

    def _update_selection(
        self,
        *,
        node_ids: Sequence[str] = (),
        edge_ids: Sequence[str] = (),
    ) -> None:
        sel = self._session.set_selection(node_ids=node_ids, edge_ids=edge_ids)
        if self._on_selection_changed is not None:
            self._on_selection_changed(sel)

    def _notify_mutated(self) -> None:
        if self._on_project_mutated is not None:
            self._on_project_mutated()

    def _emit_status(self, message: str) -> None:
        if self._on_status_message is not None:
            self._on_status_message(message)

    def _reset_drag_state(self) -> None:
        self._drag_kind = None
        self._is_dragging = False
        self._drag_primary_node_id = None
        self._drag_node_ids = ()
        self._drag_origin_positions.clear()
        self._drag_preview_positions.clear()
        self._drag_label_edge_id = None
        self._drag_label_preview_offset = None

    @staticmethod
    def _ignore(_val: object) -> None:
        return None