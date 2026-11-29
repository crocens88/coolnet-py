"""Thin, deterministic tk.Canvas schematic widget for CoolNet SI zones."""

# Patch 1: Sort standard library imports (ruff I001) and wrap long draw call lines (ruff E501).

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from tkinter import ttk
from typing import Final

from coolnet.core.network_topology import NodeRole
from coolnet.project.models import CanvasPoint2D, ProjectZoneSI
from coolnet.ui.canvas_geometry import (
    DEFAULT_GRID_STEP,
    DEFAULT_NODE_RADIUS_WORLD,
    Camera2D,
    CanvasRect2D,
    HitTargetKind,
    HitTestResult,
    compute_zone_world_bounds,
    fit_camera_to_bounds,
    hit_test_zone,
    pan_camera,
    resolve_edge_polyline,
    screen_rect_to_world,
    screen_to_world,
    world_to_screen,
    zoom_camera_at_screen_point,
)
from coolnet.ui.graph_editing import (
    EdgeSplitResult,
    GraphEditingError,
    auto_layout_zone_tree,
    delete_elements,
    move_nodes,
    split_edge_with_node,
)
from coolnet.ui.session_controller import ProjectSessionController, SessionSelectionState
from coolnet.ui.unit_presenter import VisualDiagnosticLevel, ZonePresentationView

MIN_GRID_PIXEL_SPACING: Final[float] = 10.0
DEFAULT_CANVAS_WIDTH_PX: Final[int] = 800
DEFAULT_CANVAS_HEIGHT_PX: Final[int] = 560
ZOOM_STEP_FACTOR: Final[float] = 1.15
CRITICAL_HALO_EXTRA_WIDTH_PX: Final[float] = 5.0
CRITICAL_HALO_COLOR_HEX: Final[str] = "#BAE6FD"
SELECTION_HIGHLIGHT_COLOR_HEX: Final[str] = "#2563EB"
RUBBERBAND_OUTLINE_HEX: Final[str] = "#2563EB"
CANVAS_BG_HEX: Final[str] = "#FAFAFA"
GRID_LINE_HEX: Final[str] = "#E5E7EB"
GRID_MAJOR_LINE_HEX: Final[str] = "#D1D5DB"

_SHIFT_STATE_MASK: Final[int] = 0x0001


class CanvasWidgetError(ValueError):
    """Domain/UI error raised by canvas_widget helpers or invalid tool actions."""


class CanvasInteractionMode(StrEnum):
    SELECT = "select"
    PAN = "pan"
    SPLIT_EDGE = "split_edge"


@dataclass(frozen=True, slots=True)
class GridRenderPlan:
    effective_step_world: float
    pixel_spacing: float
    vertical_world_xs: tuple[float, ...]
    horizontal_world_ys: tuple[float, ...]


def _validate_positive_finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not math.isfinite(value) or value <= 0.0:
        raise CanvasWidgetError(f"{name} must be a positive finite number, got {value!r}")
    return float(value)


def compute_grid_render_plan(
    camera: Camera2D,
    viewport_width_px: float,
    viewport_height_px: float,
    *,
    base_grid_step: float = DEFAULT_GRID_STEP,
    min_pixel_spacing: float = MIN_GRID_PIXEL_SPACING,
) -> GridRenderPlan:
    """Compute world grid coordinates with 1-2-5 density protection at low zoom."""
    width_px = _validate_positive_finite(viewport_width_px, "viewport_width_px")
    height_px = _validate_positive_finite(viewport_height_px, "viewport_height_px")
    step_base = _validate_positive_finite(base_grid_step, "base_grid_step")
    min_px = _validate_positive_finite(min_pixel_spacing, "min_pixel_spacing")
    scale = _validate_positive_finite(camera.scale, "camera.scale")
    if not math.isfinite(camera.offset_x_px) or not math.isfinite(camera.offset_y_px):
        raise CanvasWidgetError("camera offsets must be finite")

    decade = 1
    chosen_step = step_base
    while True:
        found = False
        for mult in (1, 2, 5):
            candidate = step_base * float(decade * mult)
            if candidate * scale >= min_px:
                chosen_step = candidate
                found = True
                break
        if found:
            break
        decade *= 10

    pixel_spacing = chosen_step * scale
    visible_world = screen_rect_to_world(
        camera,
        CanvasRect2D(0.0, 0.0, width_px, height_px),
    )

    i_min = math.ceil((visible_world.x_min / chosen_step) - 1e-12)
    i_max = math.floor((visible_world.x_max / chosen_step) + 1e-12)
    vertical_xs = tuple(
        0.0 if idx == 0 else float(idx) * chosen_step for idx in range(i_min, i_max + 1)
    )

    j_min = math.ceil((visible_world.y_min / chosen_step) - 1e-12)
    j_max = math.floor((visible_world.y_max / chosen_step) + 1e-12)
    horizontal_ys = tuple(
        0.0 if idx == 0 else float(idx) * chosen_step for idx in range(j_min, j_max + 1)
    )

    return GridRenderPlan(
        effective_step_world=chosen_step,
        pixel_spacing=pixel_spacing,
        vertical_world_xs=vertical_xs,
        horizontal_world_ys=horizontal_ys,
    )


class SchematicCanvasWidget(ttk.Frame):
    """Interactive schematic canvas bound to a ProjectSessionController."""

    def __init__(
        self,
        master: tk.Misc,
        session: ProjectSessionController,
        *,
        width: int = DEFAULT_CANVAS_WIDTH_PX,
        height: int = DEFAULT_CANVAS_HEIGHT_PX,
        grid_step: float = DEFAULT_GRID_STEP,
        snap_to_grid: bool = True,
        show_grid: bool = True,
        on_selection_changed: Callable[[SessionSelectionState], None] | None = None,
        on_zone_edited: Callable[[str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        _validate_positive_finite(float(width), "width")
        _validate_positive_finite(float(height), "height")
        validated_grid = _validate_positive_finite(grid_step, "grid_step")

        super().__init__(master)
        self._session = session
        self._initial_width_px = int(width)
        self._initial_height_px = int(height)
        self._grid_step = validated_grid
        self._snap_to_grid = bool(snap_to_grid)
        self._show_grid = bool(show_grid)
        self._on_selection_changed = on_selection_changed
        self._on_zone_edited = on_zone_edited
        self._on_error = on_error

        self._mode = CanvasInteractionMode.SELECT
        self._cameras_by_zone: dict[str, Camera2D] = {}
        self._fallback_camera = Camera2D()
        self._ephemeral_zones: dict[str, ProjectZoneSI] = {}

        self._is_panning = False
        self._pan_last_px: tuple[float, float] | None = None
        self._is_dragging = False
        self._drag_start_px: tuple[float, float] | None = None
        self._drag_base_zone: ProjectZoneSI | None = None
        self._drag_preview_zone: ProjectZoneSI | None = None
        self._dragged_node_ids: tuple[str, ...] = ()
        self._rubberband_start_px: tuple[float, float] | None = None
        self._rubberband_current_px: tuple[float, float] | None = None

        self._active_tooltip_text: str | None = None
        self._tooltip_window: tk.Toplevel | None = None

        self._canvas = tk.Canvas(
            self,
            width=self._initial_width_px,
            height=self._initial_height_px,
            background=CANVAS_BG_HEX,
            highlightthickness=0,
            takefocus=True,
        )
        self._canvas.pack(fill="both", expand=True)
        self._bind_events()

        if self._session.active_zone_id is not None:
            self.fit_to_zone()
        else:
            self.redraw()

    def _bind_events(self) -> None:
        self._canvas.bind("<ButtonPress-1>", self._on_button1_press)
        self._canvas.bind("<B1-Motion>", self._on_button1_motion)
        self._canvas.bind("<ButtonRelease-1>", self._on_button1_release)
        self._canvas.bind("<ButtonPress-2>", self._on_pan_button_press)
        self._canvas.bind("<B2-Motion>", self._on_pan_button_motion)
        self._canvas.bind("<ButtonRelease-2>", self._on_pan_button_release)
        self._canvas.bind("<ButtonPress-3>", self._on_pan_button_press)
        self._canvas.bind("<B3-Motion>", self._on_pan_button_motion)
        self._canvas.bind("<ButtonRelease-3>", self._on_pan_button_release)
        self._canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self._canvas.bind("<Button-4>", self._on_scroll_up)
        self._canvas.bind("<Button-5>", self._on_scroll_down)
        self._canvas.bind("<Motion>", self._on_hover_motion)
        self._canvas.bind("<Leave>", self._on_leave)
        self._canvas.bind("<Delete>", self._on_delete_key)
        self._canvas.bind("<BackSpace>", self._on_delete_key)
        self._canvas.bind("<Configure>", self._on_configure)

    @property
    def canvas(self) -> tk.Canvas:
        return self._canvas

    @property
    def session(self) -> ProjectSessionController:
        return self._session

    @property
    def camera(self) -> Camera2D:
        zone_id = self._session.active_zone_id
        if zone_id is None:
            return self._fallback_camera
        cam = self._cameras_by_zone.get(zone_id)
        if cam is None:
            cam = self._compute_fit_camera(zone_id)
            self._cameras_by_zone[zone_id] = cam
        return cam

    @property
    def mode(self) -> CanvasInteractionMode:
        return self._mode

    @property
    def grid_step(self) -> float:
        return self._grid_step

    @property
    def snap_to_grid(self) -> bool:
        return self._snap_to_grid

    @property
    def show_grid(self) -> bool:
        return self._show_grid

    @property
    def is_dragging(self) -> bool:
        return self._is_dragging

    @property
    def active_tooltip_text(self) -> str | None:
        return self._active_tooltip_text

    def set_mode(self, mode: CanvasInteractionMode) -> None:
        self._mode = CanvasInteractionMode(mode)

    def set_snap_to_grid(self, enabled: bool) -> None:
        self._snap_to_grid = bool(enabled)

    def set_show_grid(self, enabled: bool) -> None:
        self._show_grid = bool(enabled)
        self.redraw()

    def set_grid_step(self, step: float) -> None:
        self._grid_step = _validate_positive_finite(step, "step")
        self.redraw()

    def set_camera(self, camera: Camera2D) -> None:
        zone_id = self._session.active_zone_id
        if zone_id is None:
            self._fallback_camera = camera
        else:
            self._cameras_by_zone[zone_id] = camera
        self.redraw()

    def viewport_size_px(self) -> tuple[float, float]:
        w = self._canvas.winfo_width()
        h = self._canvas.winfo_height()
        width_px = float(w) if w > 1 else float(self._initial_width_px)
        height_px = float(h) if h > 1 else float(self._initial_height_px)
        return (width_px, height_px)

    def _get_active_render_zone(self) -> ProjectZoneSI | None:
        zone_id = self._session.active_zone_id
        if zone_id is None:
            return None
        if self._is_dragging and self._drag_preview_zone is not None:
            if self._drag_preview_zone.zone_id == zone_id:
                return self._drag_preview_zone
        session_zone = self._session.project.get_zone(zone_id)
        if any(node.canvas_pos is None for node in session_zone.nodes):
            cached = self._ephemeral_zones.get(zone_id)
            if cached is None or len(cached.nodes) != len(session_zone.nodes):
                self.ensure_active_zone_positions(record_history=False)
                cached = self._ephemeral_zones.get(zone_id)
            if cached is not None:
                return cached
        else:
            self._ephemeral_zones.pop(zone_id, None)
        return session_zone

    def _compute_fit_camera(self, zone_id: str) -> Camera2D:
        zone = self._get_active_render_zone()
        if zone is None or zone.zone_id != zone_id:
            zone = self._session.project.get_zone(zone_id)
        bounds = compute_zone_world_bounds(zone)
        w_px, h_px = self.viewport_size_px()
        return fit_camera_to_bounds(bounds, w_px, h_px, grid_step=self._grid_step)

    def ensure_active_zone_positions(self, *, record_history: bool = False) -> bool:
        zone_id = self._session.active_zone_id
        if zone_id is None:
            return False
        zone = self._session.project.get_zone(zone_id)
        if not any(node.canvas_pos is None for node in zone.nodes):
            self._ephemeral_zones.pop(zone_id, None)
            return False

        laid_out = auto_layout_zone_tree(
            zone,
            grid_step=self._grid_step,
            only_missing_positions=True,
        )
        if record_history:
            self._session.apply_zone_edit(
                zone_id,
                lambda _z: laid_out,
                "Auto-layout schematic zone",
            )
            self._ephemeral_zones.pop(zone_id, None)
            self._emit_zone_edited(zone_id)
            self.redraw()
        else:
            self._ephemeral_zones[zone_id] = laid_out
        return True

    def fit_to_zone(self) -> Camera2D:
        zone_id = self._session.active_zone_id
        if zone_id is None:
            self.redraw()
            return self._fallback_camera
        self.ensure_active_zone_positions(record_history=False)
        cam = self._compute_fit_camera(zone_id)
        self._cameras_by_zone[zone_id] = cam
        self.redraw()
        return cam

    def center_on_target(self, target_kind: str, target_id: str | None) -> Camera2D:
        kind_norm = target_kind.strip().lower()
        if kind_norm == "zone" or target_id is None:
            return self.fit_to_zone()

        zone = self._get_active_render_zone()
        if zone is None:
            return self.camera

        if kind_norm == "node":
            try:
                node = zone.get_node(target_id)
            except KeyError as exc:
                raise CanvasWidgetError(f"Unknown node_id: {target_id}") from exc
            if node.canvas_pos is None:
                return self.fit_to_zone()
            target_world = node.canvas_pos
        elif kind_norm == "edge":
            try:
                edge = zone.get_edge(target_id)
            except KeyError as exc:
                raise CanvasWidgetError(f"Unknown edge_id: {target_id}") from exc
            pts = resolve_edge_polyline(zone, edge, grid_step=self._grid_step)
            if not pts:
                return self.fit_to_zone()
            xs = [pt.x for pt in pts]
            ys = [pt.y for pt in pts]
            target_world = CanvasPoint2D(
                0.5 * (min(xs) + max(xs)),
                0.5 * (min(ys) + max(ys)),
            )
        else:
            raise CanvasWidgetError(f"Unsupported target_kind: {target_kind}")

        current_cam = self.camera
        w_px, h_px = self.viewport_size_px()
        current_screen = world_to_screen(current_cam, target_world)
        dx_px = (0.5 * w_px) - current_screen.x
        dy_px = (0.5 * h_px) - current_screen.y
        new_cam = pan_camera(current_cam, dx_px, dy_px)
        self.set_camera(new_cam)
        return new_cam

    def zoom_at_screen_point(self, zoom_factor: float, x_px: float, y_px: float) -> Camera2D:
        new_cam = zoom_camera_at_screen_point(
            self.camera,
            zoom_factor,
            CanvasPoint2D(float(x_px), float(y_px)),
        )
        self.set_camera(new_cam)
        return new_cam

    def pan_by_pixels(self, dx_px: float, dy_px: float) -> Camera2D:
        new_cam = pan_camera(self.camera, float(dx_px), float(dy_px))
        self.set_camera(new_cam)
        return new_cam

    def split_edge_at(self, edge_id: str, *, alpha: float = 0.5) -> EdgeSplitResult | None:
        zone = self._get_active_render_zone()
        if zone is None:
            return None
        try:
            split_res = split_edge_with_node(
                zone,
                edge_id,
                alpha=alpha,
                grid_step=self._grid_step,
            )
        except (GraphEditingError, ValueError) as exc:
            self._emit_error(str(exc))
            return None

        self._session.apply_zone_edit(
            zone.zone_id,
            lambda _z: split_res.zone,
            f"Split edge {edge_id}",
        )
        self._ephemeral_zones.pop(zone.zone_id, None)
        self._update_selection(node_ids=(split_res.new_node_id,), edge_ids=())
        self._emit_zone_edited(zone.zone_id)
        self.redraw()
        return split_res

    def handle_pointer_down(
        self,
        x_px: float,
        y_px: float,
        *,
        additive: bool = False,
    ) -> HitTestResult:
        self._hide_tooltip()
        zone = self._get_active_render_zone()
        if zone is None:
            return HitTestResult(kind=HitTargetKind.NONE)

        if self._mode == CanvasInteractionMode.PAN:
            self._is_panning = True
            self._pan_last_px = (float(x_px), float(y_px))
            return HitTestResult(kind=HitTargetKind.NONE)

        hit = hit_test_zone(
            self.camera,
            zone,
            CanvasPoint2D(float(x_px), float(y_px)),
            grid_step=self._grid_step,
        )

        if self._mode == CanvasInteractionMode.SPLIT_EDGE:
            if hit.kind == HitTargetKind.EDGE and hit.target_id is not None:
                alpha = 0.5 if hit.alpha is None else hit.alpha
                self.split_edge_at(hit.target_id, alpha=alpha)
            return hit

        cur_sel = self._session.selection
        same_zone = cur_sel.active_zone_id in (None, zone.zone_id)
        cur_nodes = list(cur_sel.selected_node_ids) if same_zone else []
        cur_edges = list(cur_sel.selected_edge_ids) if same_zone else []

        if hit.kind == HitTargetKind.NODE and hit.target_id is not None:
            node_id = hit.target_id
            if additive:
                if node_id in cur_nodes:
                    new_nodes = [nid for nid in cur_nodes if nid != node_id]
                else:
                    new_nodes = [*cur_nodes, node_id]
                self._update_selection(node_ids=tuple(new_nodes), edge_ids=tuple(cur_edges))
                drag_nodes = tuple(new_nodes) if node_id in new_nodes else ()
            else:
                if node_id in cur_nodes:
                    drag_nodes = tuple(cur_nodes)
                else:
                    self._update_selection(node_ids=(node_id,), edge_ids=())
                    drag_nodes = (node_id,)

            if drag_nodes:
                self._is_dragging = True
                self._drag_start_px = (float(x_px), float(y_px))
                self._drag_base_zone = zone
                self._drag_preview_zone = zone
                self._dragged_node_ids = drag_nodes
            self.redraw()
            return hit

        if hit.kind == HitTargetKind.EDGE and hit.target_id is not None:
            edge_id = hit.target_id
            if additive:
                if edge_id in cur_edges:
                    new_edges = [eid for eid in cur_edges if eid != edge_id]
                else:
                    new_edges = [*cur_edges, edge_id]
                self._update_selection(node_ids=tuple(cur_nodes), edge_ids=tuple(new_edges))
            else:
                self._update_selection(node_ids=(), edge_ids=(edge_id,))
            self.redraw()
            return hit

        if not additive:
            self._update_selection(node_ids=(), edge_ids=())
        self._rubberband_start_px = (float(x_px), float(y_px))
        self._rubberband_current_px = (float(x_px), float(y_px))
        self.redraw()
        return hit

    def handle_pointer_move(self, x_px: float, y_px: float) -> None:
        if self._is_panning and self._pan_last_px is not None:
            dx = float(x_px) - self._pan_last_px[0]
            dy = float(y_px) - self._pan_last_px[1]
            self._pan_last_px = (float(x_px), float(y_px))
            self.pan_by_pixels(dx, dy)
            return

        if (
            self._is_dragging
            and self._drag_start_px is not None
            and self._drag_base_zone is not None
        ):
            cam = self.camera
            start_w = screen_to_world(
                cam,
                CanvasPoint2D(self._drag_start_px[0], self._drag_start_px[1]),
            )
            curr_w = screen_to_world(cam, CanvasPoint2D(float(x_px), float(y_px)))
            self._drag_preview_zone = move_nodes(
                self._drag_base_zone,
                self._dragged_node_ids,
                curr_w.x - start_w.x,
                curr_w.y - start_w.y,
                snap_to_grid=self._snap_to_grid,
                grid_step=self._grid_step,
            )
            self.redraw()
            return

        if self._rubberband_start_px is not None:
            self._rubberband_current_px = (float(x_px), float(y_px))
            self.redraw()
            return

        zone = self._get_active_render_zone()
        if zone is None:
            self._hide_tooltip()
            return

        hit = hit_test_zone(
            self.camera,
            zone,
            CanvasPoint2D(float(x_px), float(y_px)),
            grid_step=self._grid_step,
        )
        presentation = self._session.build_zone_presentation_view(zone.zone_id)
        if hit.kind == HitTargetKind.NODE and hit.target_id is not None:
            tip = presentation.get_node_tooltip(hit.target_id)
            self._show_tooltip(tip if tip else None, x_px, y_px)
        elif hit.kind == HitTargetKind.EDGE and hit.target_id is not None:
            tip = presentation.get_edge_tooltip(hit.target_id)
            self._show_tooltip(tip if tip else None, x_px, y_px)
        else:
            self._hide_tooltip()

    def handle_pointer_up(
        self,
        x_px: float,
        y_px: float,
        *,
        additive: bool = False,
    ) -> None:
        if self._is_panning:
            self._is_panning = False
            self._pan_last_px = None
            return

        if self._is_dragging:
            base_zone = self._drag_base_zone
            start_px = self._drag_start_px
            dragged_ids = self._dragged_node_ids
            self._is_dragging = False
            self._drag_start_px = None
            self._drag_base_zone = None
            self._drag_preview_zone = None
            self._dragged_node_ids = ()

            if base_zone is not None and start_px is not None and dragged_ids:
                cam = self.camera
                start_w = screen_to_world(cam, CanvasPoint2D(start_px[0], start_px[1]))
                end_w = screen_to_world(cam, CanvasPoint2D(float(x_px), float(y_px)))
                final_zone = move_nodes(
                    base_zone,
                    dragged_ids,
                    end_w.x - start_w.x,
                    end_w.y - start_w.y,
                    snap_to_grid=self._snap_to_grid,
                    grid_step=self._grid_step,
                )
                old_positions = {node.node_id: node.canvas_pos for node in base_zone.nodes}
                moved = any(
                    node.canvas_pos != old_positions.get(node.node_id)
                    for node in final_zone.nodes
                )
                if moved:
                    self._session.apply_zone_edit(
                        base_zone.zone_id,
                        lambda _z: final_zone,
                        f"Move {len(dragged_ids)} node(s)",
                    )
                    self._ephemeral_zones.pop(base_zone.zone_id, None)
                    self._emit_zone_edited(base_zone.zone_id)
            self.redraw()
            return

        if self._rubberband_start_px is not None:
            x0, y0 = self._rubberband_start_px
            x1, y1 = float(x_px), float(y_px)
            self._rubberband_start_px = None
            self._rubberband_current_px = None

            zone = self._get_active_render_zone()
            if zone is not None:
                screen_rect = CanvasRect2D(
                    min(x0, x1),
                    min(y0, y1),
                    max(x0, x1),
                    max(y0, y1),
                )
                world_rect = screen_rect_to_world(self.camera, screen_rect)
                inside_nodes: list[str] = []
                inside_node_set: set[str] = set()
                for node in zone.nodes:
                    if node.canvas_pos is None:
                        continue
                    if (
                        world_rect.x_min <= node.canvas_pos.x <= world_rect.x_max
                        and world_rect.y_min <= node.canvas_pos.y <= world_rect.y_max
                    ):
                        inside_nodes.append(node.node_id)
                        inside_node_set.add(node.node_id)

                inside_edges = [
                    edge.edge_id
                    for edge in zone.edges
                    if edge.source_node_id in inside_node_set
                    and edge.target_node_id in inside_node_set
                ]

                if additive:
                    cur_sel = self._session.selection
                    same_zone = cur_sel.active_zone_id in (None, zone.zone_id)
                    base_nodes = list(cur_sel.selected_node_ids) if same_zone else []
                    base_edges = list(cur_sel.selected_edge_ids) if same_zone else []
                    merged_nodes = tuple(dict.fromkeys([*base_nodes, *inside_nodes]))
                    merged_edges = tuple(dict.fromkeys([*base_edges, *inside_edges]))
                    self._update_selection(node_ids=merged_nodes, edge_ids=merged_edges)
                else:
                    self._update_selection(
                        node_ids=tuple(inside_nodes),
                        edge_ids=tuple(inside_edges),
                    )
            self.redraw()

    def delete_selected_elements(self) -> bool:
        zone = self._get_active_render_zone()
        if zone is None:
            return False
        sel = self._session.selection
        if sel.active_zone_id not in (None, zone.zone_id):
            return False
        if not sel.selected_node_ids and not sel.selected_edge_ids:
            return False

        node_ids = tuple(sel.selected_node_ids)
        edge_ids = tuple(sel.selected_edge_ids)
        try:
            updated_zone = delete_elements(zone, node_ids=node_ids, edge_ids=edge_ids)
        except (GraphEditingError, ValueError) as exc:
            self._emit_error(str(exc))
            return False

        self._session.apply_zone_edit(
            zone.zone_id,
            lambda _z: updated_zone,
            "Delete selected elements",
        )
        self._ephemeral_zones.pop(zone.zone_id, None)
        self._update_selection(node_ids=(), edge_ids=())
        self._emit_zone_edited(zone.zone_id)
        self.redraw()
        return True

    def redraw(self) -> None:
        self._canvas.delete("all")
        w_px, h_px = self.viewport_size_px()
        cam = self.camera

        if self._show_grid:
            self._draw_grid(cam, w_px, h_px)

        zone = self._get_active_render_zone()
        if zone is None:
            self._draw_rubberband()
            return

        presentation: ZonePresentationView = self._session.build_zone_presentation_view(
            zone.zone_id,
        )
        sel = self._session.selection
        same_zone = sel.active_zone_id in (None, zone.zone_id)
        selected_nodes = set(sel.selected_node_ids) if same_zone else set()
        selected_edges = set(sel.selected_edge_ids) if same_zone else set()

        edge_label_anchors: dict[str, tuple[float, float]] = {}

        for edge in zone.edges:
            world_pts = resolve_edge_polyline(zone, edge, grid_step=self._grid_step)
            screen_pts = [world_to_screen(cam, pt) for pt in world_pts]
            coords = [coord for pt in screen_pts for coord in (pt.x, pt.y)]
            if len(coords) < 4:
                continue

            edge_style = presentation.get_edge_style(edge.edge_id)
            is_selected = edge.edge_id in selected_edges

            if edge_style.level == VisualDiagnosticLevel.CRITICAL_PATH:
                self._canvas.create_line(
                    *coords,
                    fill=CRITICAL_HALO_COLOR_HEX,
                    width=edge_style.line_width_px + CRITICAL_HALO_EXTRA_WIDTH_PX,
                    capstyle=tk.ROUND,
                    joinstyle=tk.ROUND,
                    tags=("edge_halo", f"edge:{edge.edge_id}"),
                )

            if is_selected:
                self._canvas.create_line(
                    *coords,
                    fill=SELECTION_HIGHLIGHT_COLOR_HEX,
                    width=edge_style.line_width_px + 3.5,
                    capstyle=tk.ROUND,
                    joinstyle=tk.ROUND,
                    tags=("edge_selection", f"edge:{edge.edge_id}"),
                )

            line_width = edge_style.line_width_px + (1.5 if is_selected else 0.0)
            dash_pattern: tuple[int, ...] = (6, 4) if edge_style.dashed else ()
            self._canvas.create_line(
                *coords,
                fill=edge_style.color_hex,
                width=line_width,
                dash=dash_pattern,
                arrow=tk.LAST,
                arrowshape=(8, 10, 3),
                capstyle=tk.ROUND,
                joinstyle=tk.ROUND,
                tags=("edge", f"edge:{edge.edge_id}"),
            )

            anchor = self._longest_segment_midpoint(screen_pts)
            edge_label_anchors[edge.edge_id] = anchor

        for edge in zone.edges:
            anchor = edge_label_anchors.get(edge.edge_id)
            if anchor is None:
                continue
            label_view = presentation.get_edge_label(edge.edge_id)
            if label_view.compact_text:
                self._draw_edge_label(
                    edge.edge_id,
                    label_view.compact_text,
                    anchor[0],
                    anchor[1] - 12.0,
                )

        for node in zone.nodes:
            if node.canvas_pos is None:
                continue
            sp = world_to_screen(cam, node.canvas_pos)
            node_style = presentation.get_node_style(node.node_id)
            is_selected = node.node_id in selected_nodes
            radius = max(7.0, min(18.0, DEFAULT_NODE_RADIUS_WORLD * cam.scale))
            self._draw_node(
                node.node_id,
                node.role,
                node.label,
                sp,
                node_style,
                is_selected,
                radius,
            )

        for node in zone.nodes:
            if node.canvas_pos is None:
                continue
            node_style = presentation.get_node_style(node.node_id)
            if node_style.has_error_badge:
                sp = world_to_screen(cam, node.canvas_pos)
                radius = max(7.0, min(18.0, DEFAULT_NODE_RADIUS_WORLD * cam.scale))
                self._draw_error_badge(
                    f"error_badge:node:{node.node_id}",
                    sp.x + radius,
                    sp.y - radius,
                )

        for edge in zone.edges:
            edge_style = presentation.get_edge_style(edge.edge_id)
            anchor = edge_label_anchors.get(edge.edge_id)
            if edge_style.has_error_badge and anchor is not None:
                self._draw_error_badge(
                    f"error_badge:edge:{edge.edge_id}",
                    anchor[0],
                    anchor[1] + 12.0,
                )

        self._draw_rubberband()

    def _draw_grid(self, cam: Camera2D, w_px: float, h_px: float) -> None:
        plan = compute_grid_render_plan(
            cam,
            w_px,
            h_px,
            base_grid_step=self._grid_step,
        )
        major_step = plan.effective_step_world * 5.0
        for wx in plan.vertical_world_xs:
            sx = world_to_screen(cam, CanvasPoint2D(wx, 0.0)).x
            is_major = abs(round(wx / major_step) * major_step - wx) <= 1e-6 * max(1.0, abs(wx))
            color = GRID_MAJOR_LINE_HEX if is_major else GRID_LINE_HEX
            self._canvas.create_line(sx, 0.0, sx, h_px, fill=color, width=1.0, tags=("grid",))

        for wy in plan.horizontal_world_ys:
            sy = world_to_screen(cam, CanvasPoint2D(0.0, wy)).y
            is_major = abs(round(wy / major_step) * major_step - wy) <= 1e-6 * max(1.0, abs(wy))
            color = GRID_MAJOR_LINE_HEX if is_major else GRID_LINE_HEX
            self._canvas.create_line(0.0, sy, w_px, sy, fill=color, width=1.0, tags=("grid",))

    @staticmethod
    def _longest_segment_midpoint(screen_pts: list[CanvasPoint2D]) -> tuple[float, float]:
        best_a = screen_pts[0]
        best_b = screen_pts[1]
        best_len_sq = -1.0
        for idx in range(len(screen_pts) - 1):
            a = screen_pts[idx]
            b = screen_pts[idx + 1]
            dx = b.x - a.x
            dy = b.y - a.y
            len_sq = (dx * dx) + (dy * dy)
            if len_sq > best_len_sq:
                best_len_sq = len_sq
                best_a = a
                best_b = b
        return (0.5 * (best_a.x + best_b.x), 0.5 * (best_a.y + best_b.y))

    def _draw_edge_label(self, edge_id: str, text: str, x_px: float, y_px: float) -> None:
        tags = ("edge_label", f"edge_label:{edge_id}")
        text_id = self._canvas.create_text(
            x_px,
            y_px,
            text=text,
            fill="#1F2937",
            font=("TkDefaultFont", 9),
            tags=tags,
        )
        bbox = self._canvas.bbox(text_id)
        if bbox is not None:
            bg_id = self._canvas.create_rectangle(
                bbox[0] - 3,
                bbox[1] - 1,
                bbox[2] + 3,
                bbox[3] + 1,
                fill="#FFFFFF",
                outline="#E5E7EB",
                tags=("edge_label_bg", f"edge_label:{edge_id}"),
            )
            self._canvas.tag_lower(bg_id, text_id)

    def _draw_node(
        self,
        node_id: str,
        role: NodeRole,
        label: str,
        sp: CanvasPoint2D,
        node_style: object,
        is_selected: bool,
        radius: float,
    ) -> None:
        color_hex: str = getattr(node_style, "color_hex", "#374151")
        base_width: float = getattr(node_style, "line_width_px", 2.0)
        outline = SELECTION_HIGHLIGHT_COLOR_HEX if is_selected else color_hex
        width = (base_width + 1.5) if is_selected else max(2.0, base_width)
        fill = "#EFF6FF" if is_selected else "#FFFFFF"
        tags = ("node", f"node:{node_id}")

        if role == NodeRole.SOURCE:
            self._canvas.create_rectangle(
                sp.x - radius,
                sp.y - radius,
                sp.x + radius,
                sp.y + radius,
                fill=fill,
                outline=outline,
                width=width,
                tags=tags,
            )
            inner = radius * 0.62
            self._canvas.create_rectangle(
                sp.x - inner,
                sp.y - inner,
                sp.x + inner,
                sp.y + inner,
                fill="",
                outline=outline,
                width=1.2,
                tags=tags,
            )
        elif role == NodeRole.SINK:
            d = radius * 1.15
            self._canvas.create_polygon(
                sp.x,
                sp.y - d,
                sp.x + d,
                sp.y,
                sp.x,
                sp.y + d,
                sp.x - d,
                sp.y,
                fill=fill,
                outline=outline,
                width=width,
                tags=tags,
            )
        elif role == NodeRole.THROUGH:
            r_small = max(5.0, radius * 0.7)
            self._canvas.create_oval(
                sp.x - r_small,
                sp.y - r_small,
                sp.x + r_small,
                sp.y + r_small,
                fill=fill,
                outline=outline,
                width=width,
                tags=tags,
            )
        else:
            self._canvas.create_oval(
                sp.x - radius,
                sp.y - radius,
                sp.x + radius,
                sp.y + radius,
                fill=fill,
                outline=outline,
                width=width,
                tags=tags,
            )

        caption = label or node_id
        self._canvas.create_text(
            sp.x,
            sp.y + radius + 11.0,
            text=caption,
            fill="#111827",
            font=("TkDefaultFont", 9),
            tags=("node_label", f"node:{node_id}"),
        )

    def _draw_error_badge(self, specific_tag: str, x_px: float, y_px: float) -> None:
        r = 6.5
        tags = ("error_badge", specific_tag)
        self._canvas.create_oval(
            x_px - r,
            y_px - r,
            x_px + r,
            y_px + r,
            fill="#DC2626",
            outline="#FFFFFF",
            width=1.5,
            tags=tags,
        )
        self._canvas.create_text(
            x_px,
            y_px,
            text="!",
            fill="#FFFFFF",
            font=("TkDefaultFont", 8, "bold"),
            tags=tags,
        )

    def _draw_rubberband(self) -> None:
        if self._rubberband_start_px is None or self._rubberband_current_px is None:
            return
        x0, y0 = self._rubberband_start_px
        x1, y1 = self._rubberband_current_px
        self._canvas.create_rectangle(
            x0,
            y0,
            x1,
            y1,
            outline=RUBBERBAND_OUTLINE_HEX,
            dash=(4, 3),
            width=1.5,
            tags=("rubberband",),
        )

    def _update_selection(
        self,
        *,
        node_ids: tuple[str, ...],
        edge_ids: tuple[str, ...],
    ) -> None:
        state = self._session.set_selection(node_ids=node_ids, edge_ids=edge_ids)
        if self._on_selection_changed is not None:
            self._on_selection_changed(state)

    def _emit_zone_edited(self, zone_id: str) -> None:
        if self._on_zone_edited is not None:
            self._on_zone_edited(zone_id)

    def _emit_error(self, message: str) -> None:
        if self._on_error is not None:
            self._on_error(message)

    def _show_tooltip(self, text: str | None, x_px: float, y_px: float) -> None:
        if not text:
            self._hide_tooltip()
            return
        self._active_tooltip_text = text
        try:
            if self._tooltip_window is None or not self._tooltip_window.winfo_exists():
                win = tk.Toplevel(self)
                win.wm_overrideredirect(True)
                lbl = ttk.Label(
                    win,
                    text=text,
                    background="#111827",
                    foreground="#F9FAFB",
                    padding=(6, 4),
                )
                lbl.pack()
                self._tooltip_window = win
            else:
                for child in self._tooltip_window.winfo_children():
                    if isinstance(child, ttk.Label):
                        child.configure(text=text)
            root_x = self._canvas.winfo_rootx() + int(x_px) + 14
            root_y = self._canvas.winfo_rooty() + int(y_px) + 14
            self._tooltip_window.wm_geometry(f"+{root_x}+{root_y}")
        except tk.TclError:
            self._tooltip_window = None

    def _hide_tooltip(self) -> None:
        self._active_tooltip_text = None
        if self._tooltip_window is not None:
            try:
                self._tooltip_window.destroy()
            except tk.TclError:
                pass
            self._tooltip_window = None

    def destroy(self) -> None:
        self._hide_tooltip()
        super().destroy()

    def _on_button1_press(self, event: tk.Event[tk.Canvas]) -> None:
        self._canvas.focus_set()
        additive = bool(int(event.state) & _SHIFT_STATE_MASK)
        self.handle_pointer_down(float(event.x), float(event.y), additive=additive)

    def _on_button1_motion(self, event: tk.Event[tk.Canvas]) -> None:
        self.handle_pointer_move(float(event.x), float(event.y))

    def _on_button1_release(self, event: tk.Event[tk.Canvas]) -> None:
        additive = bool(int(event.state) & _SHIFT_STATE_MASK)
        self.handle_pointer_up(float(event.x), float(event.y), additive=additive)

    def _on_pan_button_press(self, event: tk.Event[tk.Canvas]) -> None:
        self._hide_tooltip()
        self._is_panning = True
        self._pan_last_px = (float(event.x), float(event.y))

    def _on_pan_button_motion(self, event: tk.Event[tk.Canvas]) -> None:
        if self._is_panning and self._pan_last_px is not None:
            dx = float(event.x) - self._pan_last_px[0]
            dy = float(event.y) - self._pan_last_px[1]
            self._pan_last_px = (float(event.x), float(event.y))
            self.pan_by_pixels(dx, dy)

    def _on_pan_button_release(self, _event: tk.Event[tk.Canvas]) -> None:
        self._is_panning = False
        self._pan_last_px = None

    def _on_mouse_wheel(self, event: tk.Event[tk.Canvas]) -> None:
        if event.delta == 0:
            return
        factor = ZOOM_STEP_FACTOR if event.delta > 0 else (1.0 / ZOOM_STEP_FACTOR)
        self.zoom_at_screen_point(factor, float(event.x), float(event.y))

    def _on_scroll_up(self, event: tk.Event[tk.Canvas]) -> None:
        self.zoom_at_screen_point(ZOOM_STEP_FACTOR, float(event.x), float(event.y))

    def _on_scroll_down(self, event: tk.Event[tk.Canvas]) -> None:
        self.zoom_at_screen_point(1.0 / ZOOM_STEP_FACTOR, float(event.x), float(event.y))

    def _on_hover_motion(self, event: tk.Event[tk.Canvas]) -> None:
        self.handle_pointer_move(float(event.x), float(event.y))

    def _on_leave(self, _event: tk.Event[tk.Canvas]) -> None:
        self._hide_tooltip()

    def _on_delete_key(self, _event: tk.Event[tk.Canvas]) -> None:
        self.delete_selected_elements()

    def _on_configure(self, _event: tk.Event[tk.Canvas]) -> None:
        self.redraw()