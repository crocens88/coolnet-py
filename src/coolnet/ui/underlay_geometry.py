from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final

from coolnet.project.models import CanvasPoint2D
from coolnet.ui.canvas_geometry import (
    Camera2D,
    CanvasRect2D,
    screen_rect_to_world,
    validate_world_point,
    world_to_screen,
)

MIN_CALIBRATION_WORLD_DIST: Final[float] = 1e-6
MAX_RENDER_BUFFER_DIM_PX: Final[int] = 4096


class UnderlayGeometryError(ValueError):
    pass


@dataclass(frozen=True)
class UnderlaySpec2D:
    image_path: str
    image_width_px: int
    image_height_px: int
    origin_world: CanvasPoint2D = CanvasPoint2D(0.0, 0.0)
    world_units_per_image_px: float = 1.0
    meters_per_world_unit: float | None = None
    opacity: float = 0.55
    visible: bool = True
    locked: bool = True
    pdf_page_index: int = 0
    pdf_render_dpi: float = 150.0


@dataclass(frozen=True)
class UnderlayViewportCrop:
    crop_left_px: int
    crop_top_px: int
    crop_right_px: int
    crop_bottom_px: int
    screen_x_px: float
    screen_y_px: float
    target_width_px: int
    target_height_px: int


@dataclass(frozen=True)
class RulerMeasurement2D:
    points_world: tuple[CanvasPoint2D, ...]
    segment_lengths_world: tuple[float, ...]
    total_world_length: float
    total_physical_length_m: float | None
    is_calibrated: bool


def _validate_finite_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise UnderlayGeometryError(f"{name} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise UnderlayGeometryError(f"{name} must be finite")
    return result


def _validate_positive_float(value: object, name: str) -> float:
    result = _validate_finite_float(value, name)
    if result <= 0.0:
        raise UnderlayGeometryError(f"{name} must be > 0")
    return result


def _validate_positive_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise UnderlayGeometryError(f"{name} must be a positive int")
    return value


def _validate_point(point: object, name: str) -> CanvasPoint2D:
    if not isinstance(point, CanvasPoint2D):
        raise UnderlayGeometryError(f"{name} must be CanvasPoint2D")
    x = _validate_finite_float(point.x, f"{name}.x")
    y = _validate_finite_float(point.y, f"{name}.y")
    try:
        return validate_world_point(CanvasPoint2D(x, y), check_bounds=False)
    except (TypeError, ValueError) as exc:
        raise UnderlayGeometryError(f"Invalid {name}: {exc}") from exc


def validate_underlay_spec(spec: UnderlaySpec2D) -> UnderlaySpec2D:
    if not isinstance(spec, UnderlaySpec2D):
        raise UnderlayGeometryError("spec must be UnderlaySpec2D")
    if not isinstance(spec.image_path, str) or not spec.image_path.strip():
        raise UnderlayGeometryError("image_path must be a non-empty string")
    _validate_positive_int(spec.image_width_px, "image_width_px")
    _validate_positive_int(spec.image_height_px, "image_height_px")
    _validate_point(spec.origin_world, "origin_world")
    _validate_positive_float(spec.world_units_per_image_px, "world_units_per_image_px")
    if spec.meters_per_world_unit is not None:
        _validate_positive_float(spec.meters_per_world_unit, "meters_per_world_unit")
    opacity = _validate_finite_float(spec.opacity, "opacity")
    if opacity < 0.05 or opacity > 1.0:
        raise UnderlayGeometryError("opacity must be within [0.05, 1.0]")
    if not isinstance(spec.visible, bool):
        raise UnderlayGeometryError("visible must be bool")
    if not isinstance(spec.locked, bool):
        raise UnderlayGeometryError("locked must be bool")
    if (
        isinstance(spec.pdf_page_index, bool)
        or not isinstance(spec.pdf_page_index, int)
        or spec.pdf_page_index < 0
    ):
        raise UnderlayGeometryError("pdf_page_index must be an integer >= 0")
    dpi = _validate_finite_float(spec.pdf_render_dpi, "pdf_render_dpi")
    if dpi < 36.0 or dpi > 600.0:
        raise UnderlayGeometryError("pdf_render_dpi must be within [36.0, 600.0]")
    return spec


def underlay_world_bounds(spec: UnderlaySpec2D) -> CanvasRect2D:
    validate_underlay_spec(spec)
    x_min = spec.origin_world.x
    y_min = spec.origin_world.y
    x_max = x_min + spec.image_width_px * spec.world_units_per_image_px
    y_max = y_min + spec.image_height_px * spec.world_units_per_image_px
    if not (math.isfinite(x_max) and math.isfinite(y_max)):
        raise UnderlayGeometryError("Underlay world bounds overflow")
    return CanvasRect2D(x_min=x_min, y_min=y_min, x_max=x_max, y_max=y_max)


def image_px_to_world(spec: UnderlaySpec2D, u_px: float, v_px: float) -> CanvasPoint2D:
    validate_underlay_spec(spec)
    u = _validate_finite_float(u_px, "u_px")
    v = _validate_finite_float(v_px, "v_px")
    x = spec.origin_world.x + u * spec.world_units_per_image_px
    y = spec.origin_world.y + v * spec.world_units_per_image_px
    if not (math.isfinite(x) and math.isfinite(y)):
        raise UnderlayGeometryError("World coordinate overflow")
    return CanvasPoint2D(x=x, y=y)


def world_to_image_px(spec: UnderlaySpec2D, point_world: CanvasPoint2D) -> CanvasPoint2D:
    validate_underlay_spec(spec)
    pt = _validate_point(point_world, "point_world")
    u = (pt.x - spec.origin_world.x) / spec.world_units_per_image_px
    v = (pt.y - spec.origin_world.y) / spec.world_units_per_image_px
    if not (math.isfinite(u) and math.isfinite(v)):
        raise UnderlayGeometryError("Image pixel coordinate overflow")
    return CanvasPoint2D(x=u, y=v)


def calibrate_underlay_from_two_points(
    spec: UnderlaySpec2D,
    p1_world: CanvasPoint2D,
    p2_world: CanvasPoint2D,
    real_distance_m: float,
) -> UnderlaySpec2D:
    validate_underlay_spec(spec)
    p1 = _validate_point(p1_world, "p1_world")
    p2 = _validate_point(p2_world, "p2_world")
    dist_m = _validate_positive_float(real_distance_m, "real_distance_m")
    d_w = math.hypot(p2.x - p1.x, p2.y - p1.y)
    if not math.isfinite(d_w) or d_w < MIN_CALIBRATION_WORLD_DIST:
        raise UnderlayGeometryError("Calibration points are too close")
    mpwu = dist_m / d_w
    if not math.isfinite(mpwu) or mpwu <= 0.0:
        raise UnderlayGeometryError("Computed meters_per_world_unit is invalid")
    return replace(spec, meters_per_world_unit=mpwu)


def compute_underlay_viewport_crop(
    camera: Camera2D,
    spec: UnderlaySpec2D,
    viewport_width_px: float,
    viewport_height_px: float,
    *,
    max_buffer_dim_px: int = MAX_RENDER_BUFFER_DIM_PX,
) -> UnderlayViewportCrop | None:
    validate_underlay_spec(spec)
    vw = _validate_positive_float(viewport_width_px, "viewport_width_px")
    vh = _validate_positive_float(viewport_height_px, "viewport_height_px")
    max_buf = _validate_positive_int(max_buffer_dim_px, "max_buffer_dim_px")
    if not spec.visible:
        return None
    try:
        viewport_world = screen_rect_to_world(camera, CanvasRect2D(0.0, 0.0, vw, vh))
    except (TypeError, ValueError) as exc:
        raise UnderlayGeometryError(f"Invalid camera: {exc}") from exc
    bounds = underlay_world_bounds(spec)
    ix_min = max(viewport_world.x_min, bounds.x_min)
    iy_min = max(viewport_world.y_min, bounds.y_min)
    ix_max = min(viewport_world.x_max, bounds.x_max)
    iy_max = min(viewport_world.y_max, bounds.y_max)
    if ix_min >= ix_max or iy_min >= iy_max:
        return None
    tl_px = world_to_image_px(spec, CanvasPoint2D(ix_min, iy_min))
    br_px = world_to_image_px(spec, CanvasPoint2D(ix_max, iy_max))
    left = max(0, min(spec.image_width_px, math.floor(tl_px.x)))
    top = max(0, min(spec.image_height_px, math.floor(tl_px.y)))
    right = max(0, min(spec.image_width_px, math.ceil(br_px.x)))
    bottom = max(0, min(spec.image_height_px, math.ceil(br_px.y)))
    if left >= right or top >= bottom:
        return None
    top_left_screen = world_to_screen(camera, image_px_to_world(spec, float(left), float(top)))
    bottom_right_screen = world_to_screen(
        camera, image_px_to_world(spec, float(right), float(bottom))
    )
    raw_w = abs(bottom_right_screen.x - top_left_screen.x)
    raw_h = abs(bottom_right_screen.y - top_left_screen.y)
    if not (math.isfinite(raw_w) and math.isfinite(raw_h)):
        raise UnderlayGeometryError("Projected crop dimensions overflow")
    target_w = max(1, round(raw_w))
    target_h = max(1, round(raw_h))
    max_dim = max(target_w, target_h)
    if max_dim > max_buf:
        ratio = max_buf / max_dim
        target_w = max(1, min(max_buf, round(target_w * ratio)))
        target_h = max(1, min(max_buf, round(target_h * ratio)))
    return UnderlayViewportCrop(
        crop_left_px=left,
        crop_top_px=top,
        crop_right_px=right,
        crop_bottom_px=bottom,
        screen_x_px=top_left_screen.x,
        screen_y_px=top_left_screen.y,
        target_width_px=target_w,
        target_height_px=target_h,
    )


def measure_polyline_length(
    points_world: Sequence[CanvasPoint2D],
    *,
    meters_per_world_unit: float | None = None,
) -> RulerMeasurement2D:
    if isinstance(points_world, (str, bytes)) or not isinstance(points_world, Sequence):
        raise UnderlayGeometryError("points_world must be a sequence of CanvasPoint2D")
    if len(points_world) < 2:
        raise UnderlayGeometryError("points_world must contain at least 2 points")
    pts = tuple(_validate_point(pt, f"points_world[{idx}]") for idx, pt in enumerate(points_world))
    mpwu = (
        _validate_positive_float(meters_per_world_unit, "meters_per_world_unit")
        if meters_per_world_unit is not None
        else None
    )
    segments = tuple(
        math.hypot(pts[i + 1].x - pts[i].x, pts[i + 1].y - pts[i].y)
        for i in range(len(pts) - 1)
    )
    total_world = math.fsum(segments)
    if not math.isfinite(total_world):
        raise UnderlayGeometryError("Total polyline length overflow")
    if mpwu is not None:
        total_m = total_world * mpwu
        if not math.isfinite(total_m):
            raise UnderlayGeometryError("Physical polyline length overflow")
        return RulerMeasurement2D(
            points_world=pts,
            segment_lengths_world=segments,
            total_world_length=total_world,
            total_physical_length_m=total_m,
            is_calibrated=True,
        )
    return RulerMeasurement2D(
        points_world=pts,
        segment_lengths_world=segments,
        total_world_length=total_world,
        total_physical_length_m=None,
        is_calibrated=False,
    )


def underlay_spec_to_dict(spec: UnderlaySpec2D) -> dict[str, Any]:
    validate_underlay_spec(spec)
    return {
        "image_path": spec.image_path,
        "image_width_px": spec.image_width_px,
        "image_height_px": spec.image_height_px,
        "origin_world": {"x": spec.origin_world.x, "y": spec.origin_world.y},
        "world_units_per_image_px": spec.world_units_per_image_px,
        "meters_per_world_unit": spec.meters_per_world_unit,
        "opacity": spec.opacity,
        "visible": spec.visible,
        "locked": spec.locked,
        "pdf_page_index": spec.pdf_page_index,
        "pdf_render_dpi": spec.pdf_render_dpi,
    }


def underlay_spec_from_dict(payload: Mapping[str, Any]) -> UnderlaySpec2D:
    if not isinstance(payload, Mapping):
        raise UnderlayGeometryError("payload must be a mapping")
    for required in ("image_path", "image_width_px", "image_height_px"):
        if required not in payload:
            raise UnderlayGeometryError(f"Missing required field: {required}")
    raw_origin = payload.get("origin_world")
    if raw_origin is None:
        origin = CanvasPoint2D(0.0, 0.0)
    elif isinstance(raw_origin, Mapping) and "x" in raw_origin and "y" in raw_origin:
        origin = CanvasPoint2D(
            x=_validate_finite_float(raw_origin["x"], "origin_world.x"),
            y=_validate_finite_float(raw_origin["y"], "origin_world.y"),
        )
    else:
        raise UnderlayGeometryError("origin_world must be a mapping with x and y")
    spec = UnderlaySpec2D(
        image_path=payload["image_path"],
        image_width_px=payload["image_width_px"],
        image_height_px=payload["image_height_px"],
        origin_world=origin,
        world_units_per_image_px=payload.get("world_units_per_image_px", 1.0),
        meters_per_world_unit=payload.get("meters_per_world_unit"),
        opacity=payload.get("opacity", 0.55),
        visible=payload.get("visible", True),
        locked=payload.get("locked", True),
        pdf_page_index=payload.get("pdf_page_index", 0),
        pdf_render_dpi=payload.get("pdf_render_dpi", 150.0),
    )
    return validate_underlay_spec(spec)