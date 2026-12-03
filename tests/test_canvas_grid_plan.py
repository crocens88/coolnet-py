from __future__ import annotations

import math
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.ui.canvas_geometry import (
    DEFAULT_GRID_STEP,
    MIN_GRID_PIXEL_SPACING,
    ZOOM_STEP_FACTOR,
    Camera2D,
    CanvasGeometryError,
    GridRenderPlan,
    compute_grid_render_plan,
)


def test_exported_constants() -> None:
    assert MIN_GRID_PIXEL_SPACING == 10.0
    assert ZOOM_STEP_FACTOR == 1.15


def test_grid_plan_high_zoom_uses_base_step() -> None:
    cam = Camera2D(scale=2.0, offset_x_px=0.0, offset_y_px=0.0)
    plan = compute_grid_render_plan(cam, 200.0, 120.0)

    assert isinstance(plan, GridRenderPlan)
    assert plan.effective_step_world == DEFAULT_GRID_STEP
    assert plan.pixel_spacing == pytest.approx(40.0)
    assert plan.pixel_spacing >= MIN_GRID_PIXEL_SPACING
    assert plan.vertical_world_xs == (0.0, 20.0, 40.0, 60.0, 80.0, 100.0)
    assert plan.horizontal_world_ys == (0.0, 20.0, 40.0, 60.0)


def test_grid_plan_low_zoom_adapts_step_1_2_5() -> None:
    cam = Camera2D(scale=0.1, offset_x_px=0.0, offset_y_px=0.0)
    plan = compute_grid_render_plan(cam, 500.0, 300.0)

    assert plan.effective_step_world == pytest.approx(100.0)
    assert plan.pixel_spacing == pytest.approx(10.0)
    assert plan.pixel_spacing >= MIN_GRID_PIXEL_SPACING
    assert len(plan.vertical_world_xs) > 0
    assert len(plan.horizontal_world_ys) > 0


@pytest.mark.parametrize(
    ("width_px", "height_px"),
    [
        (0.0, 100.0),
        (100.0, 0.0),
        (-50.0, 100.0),
        (100.0, -10.0),
        (0.0, 0.0),
    ],
)
def test_grid_plan_non_positive_viewport_returns_empty_plan(
    width_px: float,
    height_px: float,
) -> None:
    cam = Camera2D(scale=1.5, offset_x_px=10.0, offset_y_px=-5.0)
    plan = compute_grid_render_plan(cam, width_px, height_px, base_grid_step=25.0)

    assert plan == GridRenderPlan(
        effective_step_world=25.0,
        pixel_spacing=37.5,
        vertical_world_xs=(),
        horizontal_world_ys=(),
    )


@pytest.mark.parametrize(
    ("scale", "ox", "oy", "w", "h", "step", "min_px"),
    [
        (1.0, 0.0, 0.0, math.nan, 100.0, 20.0, 10.0),
        (1.0, 0.0, 0.0, 100.0, math.inf, 20.0, 10.0),
        (1.0, 0.0, 0.0, 100.0, 100.0, 0.0, 10.0),
        (1.0, 0.0, 0.0, 100.0, 100.0, -5.0, 10.0),
        (1.0, 0.0, 0.0, 100.0, 100.0, math.nan, 10.0),
        (1.0, 0.0, 0.0, 100.0, 100.0, 20.0, 0.0),
        (1.0, 0.0, 0.0, 100.0, 100.0, 20.0, -1.0),
        (0.0, 0.0, 0.0, 100.0, 100.0, 20.0, 10.0),
        (-1.0, 0.0, 0.0, 100.0, 100.0, 20.0, 10.0),
        (math.inf, 0.0, 0.0, 100.0, 100.0, 20.0, 10.0),
        (1.0, math.nan, 0.0, 100.0, 100.0, 20.0, 10.0),
        (1.0, 0.0, -math.inf, 100.0, 100.0, 20.0, 10.0),
        (1.0, 0.0, 0.0, True, 100.0, 20.0, 10.0),
    ],
)
def test_grid_plan_invalid_inputs_raise_error(
    scale: float,
    ox: float,
    oy: float,
    w: float,
    h: float,
    step: float,
    min_px: float,
) -> None:
    fake_cam = SimpleNamespace(scale=scale, offset_x_px=ox, offset_y_px=oy)
    with pytest.raises(CanvasGeometryError):
        compute_grid_render_plan(
            fake_cam,  # type: ignore[arg-type]
            w,
            h,
            base_grid_step=step,
            min_pixel_spacing=min_px,
        )


@settings(max_examples=40, deadline=None)
@given(
    scale=st.floats(min_value=0.1, max_value=5.0, allow_nan=False, allow_infinity=False),
    offset_x=st.floats(min_value=-500.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    offset_y=st.floats(min_value=-500.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    width_px=st.floats(min_value=50.0, max_value=2000.0, allow_nan=False, allow_infinity=False),
    height_px=st.floats(min_value=50.0, max_value=2000.0, allow_nan=False, allow_infinity=False),
    min_px=st.floats(min_value=5.0, max_value=40.0, allow_nan=False, allow_infinity=False),
)
def test_grid_plan_invariants(
    scale: float,
    offset_x: float,
    offset_y: float,
    width_px: float,
    height_px: float,
    min_px: float,
) -> None:
    cam = Camera2D(scale=scale, offset_x_px=offset_x, offset_y_px=offset_y)
    plan = compute_grid_render_plan(cam, width_px, height_px, min_pixel_spacing=min_px)

    assert plan.pixel_spacing >= min_px
    assert plan.effective_step_world >= DEFAULT_GRID_STEP
    assert list(plan.vertical_world_xs) == sorted(plan.vertical_world_xs)
    assert list(plan.horizontal_world_ys) == sorted(plan.horizontal_world_ys)