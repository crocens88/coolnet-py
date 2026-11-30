from __future__ import annotations

import math

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from coolnet.project.models import CanvasPoint2D
from coolnet.ui.canvas_geometry import Camera2D
from coolnet.ui.underlay_geometry import (
    MAX_RENDER_BUFFER_DIM_PX,
    UnderlayGeometryError,
    UnderlaySpec2D,
    calibrate_underlay_from_two_points,
    compute_underlay_viewport_crop,
    image_px_to_world,
    measure_polyline_length,
    underlay_spec_from_dict,
    underlay_spec_to_dict,
    underlay_world_bounds,
    validate_underlay_spec,
    world_to_image_px,
)


def _base_spec(**overrides: object) -> UnderlaySpec2D:
    params: dict[str, object] = {
        "image_path": "plans/hala_a.png",
        "image_width_px": 2000,
        "image_height_px": 1000,
        "origin_world": CanvasPoint2D(10.0, 20.0),
        "world_units_per_image_px": 0.5,
        "meters_per_world_unit": None,
        "opacity": 0.6,
        "visible": True,
        "locked": True,
    }
    params.update(overrides)
    return UnderlaySpec2D(**params)  # type: ignore[arg-type]


def test_calibrate_column_grid_6m_and_measure() -> None:
    spec = _base_spec()
    p1 = CanvasPoint2D(100.0, 50.0)
    p2 = CanvasPoint2D(220.0, 50.0)
    calibrated = calibrate_underlay_from_two_points(spec, p1, p2, 6.0)
    assert calibrated.meters_per_world_unit == pytest.approx(0.05)
    measurement = measure_polyline_length(
        [p1, p2, CanvasPoint2D(220.0, 110.0)],
        meters_per_world_unit=calibrated.meters_per_world_unit,
    )
    assert measurement.is_calibrated is True
    assert measurement.total_world_length == pytest.approx(180.0)
    assert measurement.total_physical_length_m == pytest.approx(9.0)


def test_calibrate_rejects_identical_points() -> None:
    spec = _base_spec()
    p = CanvasPoint2D(10.0, 20.0)
    with pytest.raises(UnderlayGeometryError):
        calibrate_underlay_from_two_points(spec, p, p, 6.0)


def test_viewport_crop_outside_camera_returns_none() -> None:
    spec = _base_spec(origin_world=CanvasPoint2D(0.0, 0.0), world_units_per_image_px=1.0)
    camera = Camera2D(scale=1.0, offset_x_px=-5000.0, offset_y_px=0.0)
    assert compute_underlay_viewport_crop(camera, spec, 800.0, 600.0) is None


def test_viewport_crop_hidden_underlay_returns_none() -> None:
    spec = _base_spec(visible=False)
    camera = Camera2D(scale=1.0, offset_x_px=0.0, offset_y_px=0.0)
    assert compute_underlay_viewport_crop(camera, spec, 800.0, 600.0) is None


def test_viewport_crop_clamps_huge_zoom_to_max_buffer() -> None:
    spec = _base_spec(
        image_width_px=2000,
        image_height_px=1000,
        origin_world=CanvasPoint2D(0.0, 0.0),
        world_units_per_image_px=4.0,
    )
    camera = Camera2D(scale=5.0, offset_x_px=0.0, offset_y_px=0.0)
    crop = compute_underlay_viewport_crop(camera, spec, 20000.0, 12000.0)
    assert crop is not None
    assert (crop.crop_right_px, crop.crop_bottom_px) == (1000, 600)
    assert crop.target_width_px <= MAX_RENDER_BUFFER_DIM_PX
    assert crop.target_height_px <= MAX_RENDER_BUFFER_DIM_PX
    assert crop.target_width_px == MAX_RENDER_BUFFER_DIM_PX
    assert crop.target_height_px == 2458


def test_underlay_spec_dict_round_trip() -> None:
    spec = _base_spec(
        meters_per_world_unit=0.025,
        locked=False,
        pdf_page_index=2,
        pdf_render_dpi=200.0,
    )
    payload = underlay_spec_to_dict(spec)
    assert payload["pdf_page_index"] == 2
    assert payload["pdf_render_dpi"] == 200.0
    restored = underlay_spec_from_dict(payload)
    assert restored == spec


def test_underlay_spec_from_dict_legacy_defaults_without_pdf_keys() -> None:
    payload = underlay_spec_to_dict(_base_spec())
    del payload["pdf_page_index"]
    del payload["pdf_render_dpi"]
    restored = underlay_spec_from_dict(payload)
    assert restored.pdf_page_index == 0
    assert restored.pdf_render_dpi == 150.0


@pytest.mark.parametrize(
    "bad_fields",
    [
        {"pdf_page_index": -1},
        {"pdf_page_index": True},
        {"pdf_render_dpi": 35.9},
        {"pdf_render_dpi": 600.1},
        {"pdf_render_dpi": math.nan},
    ],
)
def test_underlay_spec_from_dict_rejects_invalid_pdf_params(
    bad_fields: dict[str, object],
) -> None:
    payload = underlay_spec_to_dict(_base_spec())
    payload.update(bad_fields)
    with pytest.raises(UnderlayGeometryError):
        underlay_spec_from_dict(payload)


def test_underlay_world_bounds_and_uncalibrated_ruler() -> None:
    spec = _base_spec(
        image_width_px=400,
        image_height_px=200,
        origin_world=CanvasPoint2D(5.0, -10.0),
        world_units_per_image_px=2.0,
    )
    bounds = underlay_world_bounds(spec)
    assert (bounds.x_min, bounds.y_min, bounds.x_max, bounds.y_max) == (5.0, -10.0, 805.0, 390.0)
    res = measure_polyline_length([CanvasPoint2D(0.0, 0.0), CanvasPoint2D(3.0, 4.0)])
    assert res.total_world_length == pytest.approx(5.0)
    assert res.total_physical_length_m is None
    assert res.is_calibrated is False


@pytest.mark.parametrize(
    "overrides",
    [
        {"image_path": "   "},
        {"image_width_px": 0},
        {"image_width_px": True},
        {"image_height_px": -10},
        {"world_units_per_image_px": 0.0},
        {"world_units_per_image_px": math.nan},
        {"world_units_per_image_px": math.inf},
        {"meters_per_world_unit": -1.0},
        {"opacity": 0.04},
        {"opacity": 1.01},
        {"opacity": False},
        {"pdf_page_index": -1},
        {"pdf_page_index": True},
        {"pdf_page_index": False},
        {"pdf_render_dpi": 35.9},
        {"pdf_render_dpi": 600.1},
        {"pdf_render_dpi": math.nan},
        {"pdf_render_dpi": math.inf},
        {"pdf_render_dpi": True},
    ],
)
def test_validate_underlay_spec_rejects_invalid_values(overrides: dict[str, object]) -> None:
    spec = _base_spec(**overrides)
    with pytest.raises(UnderlayGeometryError):
        validate_underlay_spec(spec)


@given(
    ox=st.floats(-1e4, 1e4, allow_nan=False, allow_infinity=False),
    oy=st.floats(-1e4, 1e4, allow_nan=False, allow_infinity=False),
    scale=st.floats(1e-2, 1e2, allow_nan=False, allow_infinity=False),
    u=st.floats(-1e4, 1e4, allow_nan=False, allow_infinity=False),
    v=st.floats(-1e4, 1e4, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=80, deadline=None)
def test_hypothesis_image_world_roundtrip(
    ox: float, oy: float, scale: float, u: float, v: float
) -> None:
    spec = _base_spec(origin_world=CanvasPoint2D(ox, oy), world_units_per_image_px=scale)
    world_pt = image_px_to_world(spec, u, v)
    back = world_to_image_px(spec, world_pt)
    assert abs(back.x - u) < 1e-7
    assert abs(back.y - v) < 1e-7


@given(
    x1=st.floats(-1e4, 1e4, allow_nan=False, allow_infinity=False),
    y1=st.floats(-1e4, 1e4, allow_nan=False, allow_infinity=False),
    dx=st.floats(-1e4, 1e4, allow_nan=False, allow_infinity=False),
    dy=st.floats(-1e4, 1e4, allow_nan=False, allow_infinity=False),
    d_real=st.floats(1e-3, 1e5, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=80, deadline=None)
def test_hypothesis_calibration_ruler_consistency(
    x1: float, y1: float, dx: float, dy: float, d_real: float
) -> None:
    assume(math.hypot(dx, dy) >= 1e-4)
    p1 = CanvasPoint2D(x1, y1)
    p2 = CanvasPoint2D(x1 + dx, y1 + dy)
    spec = calibrate_underlay_from_two_points(_base_spec(), p1, p2, d_real)
    measured = measure_polyline_length([p1, p2], meters_per_world_unit=spec.meters_per_world_unit)
    assert measured.total_physical_length_m is not None
    assert abs(measured.total_physical_length_m - d_real) <= 1e-7 * max(1.0, d_real)


@given(
    img_w=st.integers(1, 4000),
    img_h=st.integers(1, 4000),
    ox=st.floats(-1000.0, 1000.0, allow_nan=False, allow_infinity=False),
    oy=st.floats(-1000.0, 1000.0, allow_nan=False, allow_infinity=False),
    wup=st.floats(0.05, 5.0, allow_nan=False, allow_infinity=False),
    cam_scale=st.floats(0.1, 5.0, allow_nan=False, allow_infinity=False),
    cam_ox=st.floats(-2000.0, 2000.0, allow_nan=False, allow_infinity=False),
    cam_oy=st.floats(-2000.0, 2000.0, allow_nan=False, allow_infinity=False),
    vw=st.floats(50.0, 3000.0, allow_nan=False, allow_infinity=False),
    vh=st.floats(50.0, 3000.0, allow_nan=False, allow_infinity=False),
    max_buf=st.integers(16, 4096),
)
@settings(max_examples=80, deadline=None)
def test_hypothesis_viewport_crop_invariants(
    img_w: int,
    img_h: int,
    ox: float,
    oy: float,
    wup: float,
    cam_scale: float,
    cam_ox: float,
    cam_oy: float,
    vw: float,
    vh: float,
    max_buf: int,
) -> None:
    spec = _base_spec(
        image_width_px=img_w,
        image_height_px=img_h,
        origin_world=CanvasPoint2D(ox, oy),
        world_units_per_image_px=wup,
    )
    camera = Camera2D(scale=cam_scale, offset_x_px=cam_ox, offset_y_px=cam_oy)
    crop = compute_underlay_viewport_crop(camera, spec, vw, vh, max_buffer_dim_px=max_buf)
    if crop is not None:
        assert 0 <= crop.crop_left_px < crop.crop_right_px <= img_w
        assert 0 <= crop.crop_top_px < crop.crop_bottom_px <= img_h
        assert 1 <= crop.target_width_px <= max_buf
        assert 1 <= crop.target_height_px <= max_buf