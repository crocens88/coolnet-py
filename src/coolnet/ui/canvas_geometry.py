"""Pure 2D canvas geometry, camera transforms, orthogonal routing, and hit-testing."""

# Patch 1: Reordered stdlib imports for ruff I001 and wrapped a >100-char tie-break
# condition in hit_test_zone to satisfy ruff E501.

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from coolnet.project.models import CanvasPoint2D, ProjectEdgeSI, ProjectZoneSI

WORLD_COORD_LIMIT: Final[float] = 1e5
DEFAULT_SCALE_MIN: Final[float] = 0.10
DEFAULT_SCALE_MAX: Final[float] = 5.00
DEFAULT_GRID_STEP: Final[float] = 20.0
MIN_GRID_PIXEL_SPACING: Final[float] = 10.0
ZOOM_STEP_FACTOR: Final[float] = 1.15
DEFAULT_HIT_RADIUS_PX: Final[float] = 8.0
DEFAULT_NODE_RADIUS_WORLD: Final[float] = 12.0
DEFAULT_FIT_MARGIN_PX: Final[float] = 40.0
GEOM_POINT_EPS: Final[float] = 1e-6
COLLINEAR_CROSS_EPS: Final[float] = 1e-9
DEGENERATE_SEG_EPS: Final[float] = 1e-9
ORTHO_DOT_EPS: Final[float] = 1e-6

_TIE_EPS: Final[float] = 1e-12


class CanvasGeometryError(ValueError):
    """Raised when 2D canvas geometry inputs or camera parameters are invalid."""


class PortOrientation(StrEnum):
    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"


class HitTargetKind(StrEnum):
    NONE = "none"
    NODE = "node"
    EDGE = "edge"


def _require_finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CanvasGeometryError(f"{name} must be a finite real number.")
    result = float(value)
    if not math.isfinite(result):
        raise CanvasGeometryError(f"{name} must be finite, got {value!r}.")
    return result


def _require_positive(value: float, name: str) -> float:
    result = _require_finite(value, name)
    if result <= 0.0:
        raise CanvasGeometryError(f"{name} must be > 0, got {result!r}.")
    return result


def _require_non_negative(value: float, name: str) -> float:
    result = _require_finite(value, name)
    if result < 0.0:
        raise CanvasGeometryError(f"{name} must be >= 0, got {result!r}.")
    return result


@dataclass(frozen=True, slots=True)
class CanvasRect2D:
    x_min: float
    y_min: float
    x_max: float
    y_max: float

    def __post_init__(self) -> None:
        x_min = _require_finite(self.x_min, "x_min")
        y_min = _require_finite(self.y_min, "y_min")
        x_max = _require_finite(self.x_max, "x_max")
        y_max = _require_finite(self.y_max, "y_max")
        if x_min > x_max:
            raise CanvasGeometryError(f"x_min ({x_min}) must be <= x_max ({x_max}).")
        if y_min > y_max:
            raise CanvasGeometryError(f"y_min ({y_min}) must be <= y_max ({y_max}).")

    @property
    def width(self) -> float:
        return self.x_max - self.x_min

    @property
    def height(self) -> float:
        return self.y_max - self.y_min

    @property
    def center(self) -> CanvasPoint2D:
        return CanvasPoint2D(
            x=0.5 * (self.x_min + self.x_max),
            y=0.5 * (self.y_min + self.y_max),
        )


@dataclass(frozen=True, slots=True)
class Camera2D:
    scale: float = 1.0
    offset_x_px: float = 0.0
    offset_y_px: float = 0.0
    scale_min: float = DEFAULT_SCALE_MIN
    scale_max: float = DEFAULT_SCALE_MAX

    def __post_init__(self) -> None:
        scale = _require_finite(self.scale, "scale")
        _require_finite(self.offset_x_px, "offset_x_px")
        _require_finite(self.offset_y_px, "offset_y_px")
        scale_min = _require_finite(self.scale_min, "scale_min")
        scale_max = _require_finite(self.scale_max, "scale_max")
        if not (0.0 < scale_min <= scale <= scale_max):
            raise CanvasGeometryError(
                "Camera scale must satisfy 0 < scale_min <= scale <= scale_max, "
                f"got scale_min={scale_min}, scale={scale}, scale_max={scale_max}."
            )


@dataclass(frozen=True, slots=True)
class PolylineProjectionResult:
    segment_index: int
    segment_u: float
    alpha: float
    closest_point: CanvasPoint2D
    distance: float


@dataclass(frozen=True, slots=True)
class HitTestResult:
    kind: HitTargetKind
    target_id: str | None = None
    alpha: float | None = None
    projected_world: CanvasPoint2D | None = None
    distance_world: float | None = None


def validate_world_point(
    point: CanvasPoint2D,
    *,
    check_bounds: bool = False,
) -> CanvasPoint2D:
    """Validate that a 2D point has finite coordinates and optional world bounds."""
    x = _require_finite(point.x, "point.x")
    y = _require_finite(point.y, "point.y")
    if check_bounds and (abs(x) > WORLD_COORD_LIMIT or abs(y) > WORLD_COORD_LIMIT):
        raise CanvasGeometryError(
            f"World point ({x}, {y}) exceeds WORLD_COORD_LIMIT ({WORLD_COORD_LIMIT})."
        )
    return point


def world_to_screen(camera: Camera2D, point: CanvasPoint2D) -> CanvasPoint2D:
    """Transform a world point into screen coordinates."""
    validate_world_point(point)
    return CanvasPoint2D(
        x=camera.scale * point.x + camera.offset_x_px,
        y=camera.scale * point.y + camera.offset_y_px,
    )


def screen_to_world(camera: Camera2D, screen_point: CanvasPoint2D) -> CanvasPoint2D:
    """Transform a screen point into world coordinates."""
    validate_world_point(screen_point)
    return CanvasPoint2D(
        x=(screen_point.x - camera.offset_x_px) / camera.scale,
        y=(screen_point.y - camera.offset_y_px) / camera.scale,
    )


def world_rect_to_screen(camera: Camera2D, rect: CanvasRect2D) -> CanvasRect2D:
    """Transform an axis-aligned world rectangle into screen coordinates."""
    top_left = world_to_screen(camera, CanvasPoint2D(rect.x_min, rect.y_min))
    bottom_right = world_to_screen(camera, CanvasPoint2D(rect.x_max, rect.y_max))
    return CanvasRect2D(
        x_min=top_left.x,
        y_min=top_left.y,
        x_max=bottom_right.x,
        y_max=bottom_right.y,
    )


def screen_rect_to_world(camera: Camera2D, rect: CanvasRect2D) -> CanvasRect2D:
    """Transform an axis-aligned screen rectangle into world coordinates."""
    top_left = screen_to_world(camera, CanvasPoint2D(rect.x_min, rect.y_min))
    bottom_right = screen_to_world(camera, CanvasPoint2D(rect.x_max, rect.y_max))
    return CanvasRect2D(
        x_min=top_left.x,
        y_min=top_left.y,
        x_max=bottom_right.x,
        y_max=bottom_right.y,
    )


def pan_camera(camera: Camera2D, dx_px: float, dy_px: float) -> Camera2D:
    """Translate the camera by screen-space pixel deltas."""
    dx = _require_finite(dx_px, "dx_px")
    dy = _require_finite(dy_px, "dy_px")
    return Camera2D(
        scale=camera.scale,
        offset_x_px=camera.offset_x_px + dx,
        offset_y_px=camera.offset_y_px + dy,
        scale_min=camera.scale_min,
        scale_max=camera.scale_max,
    )


def zoom_camera_at_screen_point(
    camera: Camera2D,
    zoom_factor: float,
    anchor_screen: CanvasPoint2D,
) -> Camera2D:
    """Zoom the camera around a fixed screen-space anchor point."""
    factor = _require_positive(zoom_factor, "zoom_factor")
    validate_world_point(anchor_screen)
    new_scale = min(camera.scale_max, max(camera.scale_min, camera.scale * factor))
    tx_new = anchor_screen.x - new_scale * ((anchor_screen.x - camera.offset_x_px) / camera.scale)
    ty_new = anchor_screen.y - new_scale * ((anchor_screen.y - camera.offset_y_px) / camera.scale)
    return Camera2D(
        scale=new_scale,
        offset_x_px=tx_new,
        offset_y_px=ty_new,
        scale_min=camera.scale_min,
        scale_max=camera.scale_max,
    )


def snap_scalar_to_grid(
    value: float,
    grid_step: float = DEFAULT_GRID_STEP,
    *,
    enabled: bool = True,
) -> float:
    """Snap a scalar coordinate symmetrically to the nearest grid multiple."""
    val = _require_finite(value, "value")
    step = _require_positive(grid_step, "grid_step")
    if not enabled:
        return val
    snapped = step * math.floor(val / step + 0.5)
    return 0.0 if snapped == 0.0 else snapped


def snap_point_to_grid(
    point: CanvasPoint2D,
    grid_step: float = DEFAULT_GRID_STEP,
    *,
    enabled: bool = True,
) -> CanvasPoint2D:
    """Snap a 2D point to the grid on both axes."""
    validate_world_point(point)
    step = _require_positive(grid_step, "grid_step")
    if not enabled:
        return point
    return CanvasPoint2D(
        x=snap_scalar_to_grid(point.x, step, enabled=True),
        y=snap_scalar_to_grid(point.y, step, enabled=True),
    )


def compute_zone_world_bounds(zone: ProjectZoneSI) -> CanvasRect2D | None:
    """Compute the world-space bounding box of all positioned nodes and edge waypoints."""
    points: list[CanvasPoint2D] = []
    for node in zone.nodes:
        if node.canvas_pos is not None:
            points.append(validate_world_point(node.canvas_pos))
    for edge in zone.edges:
        for wp in edge.waypoints:
            points.append(validate_world_point(wp))
    if not points:
        return None
    xs = [pt.x for pt in points]
    ys = [pt.y for pt in points]
    return CanvasRect2D(
        x_min=min(xs),
        y_min=min(ys),
        x_max=max(xs),
        y_max=max(ys),
    )


def fit_camera_to_bounds(
    bounds: CanvasRect2D | None,
    viewport_width_px: float,
    viewport_height_px: float,
    *,
    margin_px: float = DEFAULT_FIT_MARGIN_PX,
    grid_step: float = DEFAULT_GRID_STEP,
    scale_min: float = DEFAULT_SCALE_MIN,
    scale_max: float = DEFAULT_SCALE_MAX,
) -> Camera2D:
    """Fit a camera to world bounds inside a viewport with margin and scale clamping."""
    width_px = _require_positive(viewport_width_px, "viewport_width_px")
    height_px = _require_positive(viewport_height_px, "viewport_height_px")
    margin = _require_non_negative(margin_px, "margin_px")
    step = _require_positive(grid_step, "grid_step")
    s_min = _require_positive(scale_min, "scale_min")
    s_max = _require_positive(scale_max, "scale_max")
    if s_min > s_max:
        raise CanvasGeometryError(f"scale_min ({s_min}) must be <= scale_max ({s_max}).")

    min_dim = min(width_px, height_px)
    eff_margin = 0.25 * min_dim if 2.0 * margin >= min_dim else margin

    if bounds is None:
        scale = min(s_max, max(s_min, 1.0))
        return Camera2D(
            scale=scale,
            offset_x_px=0.5 * width_px,
            offset_y_px=0.5 * height_px,
            scale_min=s_min,
            scale_max=s_max,
        )

    span_x = max(bounds.width, step)
    span_y = max(bounds.height, step)
    raw_scale = min(
        (width_px - 2.0 * eff_margin) / span_x,
        (height_px - 2.0 * eff_margin) / span_y,
    )
    scale = min(s_max, max(s_min, raw_scale))
    center = bounds.center
    return Camera2D(
        scale=scale,
        offset_x_px=0.5 * width_px - scale * center.x,
        offset_y_px=0.5 * height_px - scale * center.y,
        scale_min=s_min,
        scale_max=s_max,
    )


def _deduplicate_polyline(
    points: Sequence[CanvasPoint2D],
    point_eps: float,
) -> list[CanvasPoint2D]:
    out: list[CanvasPoint2D] = [points[0]]
    for pt in points[1:-1]:
        if math.hypot(pt.x - out[-1].x, pt.y - out[-1].y) >= point_eps:
            out.append(pt)
    last = points[-1]
    while len(out) > 1 and math.hypot(last.x - out[-1].x, last.y - out[-1].y) < point_eps:
        out.pop()
    out.append(last)
    return out


def simplify_polyline(
    points: Sequence[CanvasPoint2D],
    *,
    point_eps: float = GEOM_POINT_EPS,
    collinear_eps: float = COLLINEAR_CROSS_EPS,
) -> tuple[CanvasPoint2D, ...]:
    """Remove near-duplicate and collinear intermediate vertices while preserving endpoints."""
    if len(points) < 2:
        raise CanvasGeometryError("Polyline must contain at least 2 points.")
    p_eps = _require_non_negative(point_eps, "point_eps")
    c_eps = _require_non_negative(collinear_eps, "collinear_eps")
    validated = [validate_world_point(pt) for pt in points]

    pts = _deduplicate_polyline(validated, p_eps)
    while len(pts) > 2:
        reduced: list[CanvasPoint2D] = [pts[0]]
        changed = False
        for idx in range(1, len(pts) - 1):
            a = reduced[-1]
            b = pts[idx]
            c = pts[idx + 1]
            dx1 = b.x - a.x
            dy1 = b.y - a.y
            dx2 = c.x - b.x
            dy2 = c.y - b.y
            cross = dx1 * dy2 - dy1 * dx2
            dot = dx1 * dx2 + dy1 * dy2
            if abs(cross) <= c_eps and abs(cross) <= abs(dot):
                changed = True
            else:
                reduced.append(b)
        reduced.append(pts[-1])
        pts = _deduplicate_polyline(reduced, p_eps)
        if not changed:
            break
    return tuple(pts)


def is_polyline_orthogonal(
    points: Sequence[CanvasPoint2D],
    *,
    tol: float = GEOM_POINT_EPS,
) -> bool:
    """Return True iff the polyline has at least 2 finite points and all segments are orthogonal."""
    tolerance = _require_non_negative(tol, "tol")
    if len(points) < 2:
        return False
    for pt in points:
        if (
            isinstance(pt.x, bool)
            or isinstance(pt.y, bool)
            or not math.isfinite(pt.x)
            or not math.isfinite(pt.y)
        ):
            return False
    for idx in range(len(points) - 1):
        dx = abs(points[idx + 1].x - points[idx].x)
        dy = abs(points[idx + 1].y - points[idx].y)
        if min(dx, dy) > tolerance:
            return False
    return True


def route_orthogonal_polyline(
    start: CanvasPoint2D,
    end: CanvasPoint2D,
    *,
    start_orientation: PortOrientation = PortOrientation.HORIZONTAL,
    end_orientation: PortOrientation = PortOrientation.HORIZONTAL,
    grid_step: float | None = DEFAULT_GRID_STEP,
) -> tuple[CanvasPoint2D, ...]:
    """Build an orthogonal L or Z polyline between two points."""
    validate_world_point(start)
    validate_world_point(end)
    if grid_step is not None:
        _require_positive(grid_step, "grid_step")

    # FIX: Align collinear shortcut with GEOM_POINT_EPS used by simplify_polyline.
    if abs(start.x - end.x) <= GEOM_POINT_EPS or abs(start.y - end.y) <= GEOM_POINT_EPS:
        return (start, end)

    if (
        start_orientation is PortOrientation.HORIZONTAL
        and end_orientation is PortOrientation.HORIZONTAL
    ):
        mid_x = 0.5 * (start.x + end.x)
        if grid_step is not None:
            mid_x = snap_scalar_to_grid(mid_x, grid_step, enabled=True)
        raw = (start, CanvasPoint2D(mid_x, start.y), CanvasPoint2D(mid_x, end.y), end)
    elif (
        start_orientation is PortOrientation.VERTICAL
        and end_orientation is PortOrientation.VERTICAL
    ):
        mid_y = 0.5 * (start.y + end.y)
        if grid_step is not None:
            mid_y = snap_scalar_to_grid(mid_y, grid_step, enabled=True)
        raw = (start, CanvasPoint2D(start.x, mid_y), CanvasPoint2D(end.x, mid_y), end)
    elif (
        start_orientation is PortOrientation.HORIZONTAL
        and end_orientation is PortOrientation.VERTICAL
    ):
        raw = (start, CanvasPoint2D(end.x, start.y), end)
    elif (
        start_orientation is PortOrientation.VERTICAL
        and end_orientation is PortOrientation.HORIZONTAL
    ):
        raw = (start, CanvasPoint2D(start.x, end.y), end)
    else:
        raise CanvasGeometryError(
            f"Unsupported port orientations: {start_orientation!r} -> {end_orientation!r}."
        )

    return simplify_polyline(raw)


def normalize_orthogonal_waypoints(
    start: CanvasPoint2D,
    end: CanvasPoint2D,
    waypoints: Sequence[CanvasPoint2D] = (),
    *,
    grid_step: float | None = DEFAULT_GRID_STEP,
) -> tuple[CanvasPoint2D, ...]:
    """Return simplified interior orthogonal waypoints connecting start and end."""
    validate_world_point(start)
    validate_world_point(end)
    if grid_step is not None:
        _require_positive(grid_step, "grid_step")
    if not waypoints:
        poly = route_orthogonal_polyline(start, end, grid_step=grid_step)
        return poly[1:-1]

    validated_wps = [validate_world_point(wp) for wp in waypoints]
    chain = (start, *validated_wps, end)
    expanded: list[CanvasPoint2D] = [chain[0]]
    for idx in range(len(chain) - 1):
        p_a = chain[idx]
        p_b = chain[idx + 1]
        if abs(p_b.x - p_a.x) > GEOM_POINT_EPS and abs(p_b.y - p_a.y) > GEOM_POINT_EPS:
            sub = route_orthogonal_polyline(p_a, p_b, grid_step=grid_step)
            expanded.extend(sub[1:])
        else:
            expanded.append(p_b)
    poly = simplify_polyline(expanded)
    return poly[1:-1]


def resolve_edge_polyline(
    zone: ProjectZoneSI,
    edge: ProjectEdgeSI,
    *,
    grid_step: float | None = DEFAULT_GRID_STEP,
) -> tuple[CanvasPoint2D, ...]:
    """Resolve an edge into a full normalized orthogonal polyline from source to target."""
    node_map = {node.node_id: node for node in zone.nodes}
    src_node = node_map.get(edge.source_node_id)
    dst_node = node_map.get(edge.target_node_id)
    if src_node is None or dst_node is None:
        raise CanvasGeometryError(
            f"Edge {edge.edge_id!r} references missing endpoint node in zone {zone.zone_id!r}."
        )
    if src_node.canvas_pos is None or dst_node.canvas_pos is None:
        raise CanvasGeometryError(
            f"Edge {edge.edge_id!r} endpoint node is missing canvas_pos."
        )
    norm_wps = normalize_orthogonal_waypoints(
        src_node.canvas_pos,
        dst_node.canvas_pos,
        edge.waypoints,
        grid_step=grid_step,
    )
    return (src_node.canvas_pos, *norm_wps, dst_node.canvas_pos)


def count_orthogonal_bends(points: Sequence[CanvasPoint2D]) -> int:
    """Count 90-degree bends along a simplified polyline."""
    simplified = simplify_polyline(points)
    bends = 0
    for idx in range(1, len(simplified) - 1):
        p_prev = simplified[idx - 1]
        p_curr = simplified[idx]
        p_next = simplified[idx + 1]
        vx1 = p_curr.x - p_prev.x
        vy1 = p_curr.y - p_prev.y
        vx2 = p_next.x - p_curr.x
        vy2 = p_next.y - p_curr.y
        len1 = math.hypot(vx1, vy1)
        len2 = math.hypot(vx2, vy2)
        if len1 < DEGENERATE_SEG_EPS or len2 < DEGENERATE_SEG_EPS:
            continue
        dot = (vx1 / len1) * (vx2 / len2) + (vy1 / len1) * (vy2 / len2)
        if abs(dot) < ORTHO_DOT_EPS:
            bends += 1
    return bends


def project_point_onto_polyline(
    query: CanvasPoint2D,
    polyline: Sequence[CanvasPoint2D],
) -> PolylineProjectionResult:
    """Project a query point onto a polyline and compute arc-length fraction alpha."""
    validate_world_point(query)
    if len(polyline) < 2:
        raise CanvasGeometryError("Polyline must contain at least 2 points.")
    pts = [validate_world_point(pt) for pt in polyline]
    seg_lens = [
        math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y)
        for i in range(len(pts) - 1)
    ]
    total_len = sum(seg_lens)
    if total_len < DEGENERATE_SEG_EPS:
        dist = math.hypot(query.x - pts[0].x, query.y - pts[0].y)
        return PolylineProjectionResult(
            segment_index=0,
            segment_u=0.0,
            alpha=0.5,
            closest_point=pts[0],
            distance=dist,
        )

    cum_len = 0.0
    best_dist = math.inf
    best_result: PolylineProjectionResult | None = None
    for idx in range(len(pts) - 1):
        p0 = pts[idx]
        p1 = pts[idx + 1]
        vx = p1.x - p0.x
        vy = p1.y - p0.y
        seg_len = seg_lens[idx]
        if seg_len < DEGENERATE_SEG_EPS:
            u = 0.0
            cx = p0.x
            cy = p0.y
        else:
            u = ((query.x - p0.x) * vx + (query.y - p0.y) * vy) / (vx * vx + vy * vy)
            u = min(1.0, max(0.0, u))
            cx = p0.x + u * vx
            cy = p0.y + u * vy
        dist = math.hypot(query.x - cx, query.y - cy)
        if dist < best_dist:
            best_dist = dist
            alpha = min(1.0, max(0.0, (cum_len + u * seg_len) / total_len))
            best_result = PolylineProjectionResult(
                segment_index=idx,
                segment_u=u,
                alpha=alpha,
                closest_point=CanvasPoint2D(cx, cy),
                distance=dist,
            )
        cum_len += seg_len

    assert best_result is not None
    return best_result


def split_polyline_at_alpha(
    polyline: Sequence[CanvasPoint2D],
    alpha: float,
) -> tuple[CanvasPoint2D, tuple[CanvasPoint2D, ...], tuple[CanvasPoint2D, ...]]:
    """Split a polyline at arc-length fraction alpha in (0, 1)."""
    if len(polyline) < 2:
        raise CanvasGeometryError("Polyline must contain at least 2 points.")
    frac = _require_finite(alpha, "alpha")
    if not (0.0 < frac < 1.0):
        raise CanvasGeometryError(f"alpha must be in (0, 1), got {frac!r}.")

    pts = [validate_world_point(pt) for pt in polyline]
    seg_lens = [
        math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y)
        for i in range(len(pts) - 1)
    ]
    total_len = sum(seg_lens)
    if total_len < DEGENERATE_SEG_EPS:
        split_point = pts[0]
        return (
            split_point,
            simplify_polyline((pts[0], split_point), point_eps=DEGENERATE_SEG_EPS),
            simplify_polyline((split_point, pts[-1]), point_eps=DEGENERATE_SEG_EPS),
        )

    target_dist = frac * total_len
    cum_len = 0.0
    split_idx = len(pts) - 2
    local_t = 1.0
    for idx, seg_len in enumerate(seg_lens):
        if cum_len + seg_len >= target_dist:
            split_idx = idx
            local_t = 0.0 if seg_len < DEGENERATE_SEG_EPS else (target_dist - cum_len) / seg_len
            local_t = min(1.0, max(0.0, local_t))
            break
        cum_len += seg_len

    p0 = pts[split_idx]
    p1 = pts[split_idx + 1]
    split_point = CanvasPoint2D(
        x=p0.x + local_t * (p1.x - p0.x),
        y=p0.y + local_t * (p1.y - p0.y),
    )
    poly_first = simplify_polyline(
        (*pts[: split_idx + 1], split_point),
        point_eps=DEGENERATE_SEG_EPS,
    )
    poly_second = simplify_polyline(
        (split_point, *pts[split_idx + 1 :]),
        point_eps=DEGENERATE_SEG_EPS,
    )
    return (split_point, poly_first, poly_second)


def hit_test_zone(
    camera: Camera2D,
    zone: ProjectZoneSI,
    screen_point: CanvasPoint2D,
    *,
    hit_radius_px: float = DEFAULT_HIT_RADIUS_PX,
    node_radius_world: float = DEFAULT_NODE_RADIUS_WORLD,
    grid_step: float | None = DEFAULT_GRID_STEP,
) -> HitTestResult:
    """Hit-test nodes (priority 1) and edges (priority 2) in a project zone."""
    radius_px = _require_positive(hit_radius_px, "hit_radius_px")
    node_rad = _require_non_negative(node_radius_world, "node_radius_world")
    if grid_step is not None:
        _require_positive(grid_step, "grid_step")

    world_q = screen_to_world(camera, screen_point)
    tau_w = radius_px / camera.scale
    node_threshold = node_rad + tau_w

    best_node_id: str | None = None
    best_node_dist = math.inf
    best_node_pos: CanvasPoint2D | None = None
    for node in zone.nodes:
        if node.canvas_pos is None:
            continue
        pos = validate_world_point(node.canvas_pos)
        dist = math.hypot(world_q.x - pos.x, world_q.y - pos.y)
        if dist <= node_threshold and (
            best_node_id is None
            or dist < best_node_dist - _TIE_EPS
            or (abs(dist - best_node_dist) <= _TIE_EPS and node.node_id < best_node_id)
        ):
            best_node_id = node.node_id
            best_node_dist = dist
            best_node_pos = pos

    if best_node_id is not None:
        return HitTestResult(
            kind=HitTargetKind.NODE,
            target_id=best_node_id,
            alpha=None,
            projected_world=best_node_pos,
            distance_world=best_node_dist,
        )

    node_map = {node.node_id: node for node in zone.nodes}
    best_edge_id: str | None = None
    best_edge_proj: PolylineProjectionResult | None = None
    for edge in zone.edges:
        src = node_map.get(edge.source_node_id)
        dst = node_map.get(edge.target_node_id)
        if src is None or dst is None or src.canvas_pos is None or dst.canvas_pos is None:
            continue
        poly = resolve_edge_polyline(zone, edge, grid_step=grid_step)
        proj = project_point_onto_polyline(world_q, poly)
        if proj.distance <= tau_w and (
            best_edge_id is None
            or best_edge_proj is None
            or proj.distance < best_edge_proj.distance - _TIE_EPS
            or (
                abs(proj.distance - best_edge_proj.distance) <= _TIE_EPS
                and edge.edge_id < best_edge_id
            )
        ):
            best_edge_id = edge.edge_id
            best_edge_proj = proj

    if best_edge_id is not None and best_edge_proj is not None:
        return HitTestResult(
            kind=HitTargetKind.EDGE,
            target_id=best_edge_id,
            alpha=best_edge_proj.alpha,
            projected_world=best_edge_proj.closest_point,
            distance_world=best_edge_proj.distance,
        )

    return HitTestResult(kind=HitTargetKind.NONE)


@dataclass(frozen=True, slots=True)
class GridRenderPlan:
    effective_step_world: float
    pixel_spacing: float
    vertical_world_xs: tuple[float, ...]
    horizontal_world_ys: tuple[float, ...]


def _validate_finite_grid_float(value: float, name: str) -> float:
    if isinstance(value, bool) or not math.isfinite(value):
        raise CanvasGeometryError(f"{name} must be a finite number, got {value!r}")
    return float(value)


def _validate_positive_grid_float(value: float, name: str) -> float:
    val = _validate_finite_grid_float(value, name)
    if val <= 0.0:
        raise CanvasGeometryError(f"{name} must be a positive finite number, got {value!r}")
    return val


def compute_grid_render_plan(
    camera: Camera2D,
    viewport_width_px: float,
    viewport_height_px: float,
    *,
    base_grid_step: float = DEFAULT_GRID_STEP,
    min_pixel_spacing: float = MIN_GRID_PIXEL_SPACING,
) -> GridRenderPlan:
    width_px = _validate_finite_grid_float(viewport_width_px, "viewport_width_px")
    height_px = _validate_finite_grid_float(viewport_height_px, "viewport_height_px")
    step_base = _validate_positive_grid_float(base_grid_step, "base_grid_step")
    min_px = _validate_positive_grid_float(min_pixel_spacing, "min_pixel_spacing")
    scale = _validate_positive_grid_float(camera.scale, "camera.scale")
    _validate_finite_grid_float(camera.offset_x_px, "camera.offset_x_px")
    _validate_finite_grid_float(camera.offset_y_px, "camera.offset_y_px")

    if width_px <= 0.0 or height_px <= 0.0:
        return GridRenderPlan(
            effective_step_world=step_base,
            pixel_spacing=step_base * scale,
            vertical_world_xs=(),
            horizontal_world_ys=(),
        )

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