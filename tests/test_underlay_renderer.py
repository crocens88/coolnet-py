import tkinter as tk
from pathlib import Path

import pytest
from PIL import Image

from coolnet.project.models import CanvasPoint2D
from coolnet.ui.canvas_geometry import Camera2D
from coolnet.ui.underlay_geometry import UnderlaySpec2D
from coolnet.ui.underlay_renderer import (
    UnderlayCanvasRenderer,
    UnderlayRenderStatus,
    probe_underlay_image_size,
)


def _save_quadrant_png(path: Path, width: int = 200, height: int = 120) -> None:
    img = Image.new("RGBA", (width, height), (20, 40, 60, 255))
    half_w = width // 2
    half_h = height // 2
    for y in range(height):
        for x in range(width):
            if x < half_w and y < half_h:
                img.putpixel((x, y), (255, 0, 0, 255))
            elif x >= half_w and y < half_h:
                img.putpixel((x, y), (0, 255, 0, 255))
            elif x < half_w and y >= half_h:
                img.putpixel((x, y), (0, 0, 255, 255))
            else:
                img.putpixel((x, y), (255, 255, 0, 255))
    img.save(path, format="PNG")


def _save_sample_jpg(path: Path, width: int = 160, height: int = 90) -> None:
    img = Image.new("RGB", (width, height), (180, 120, 60))
    img.save(path, format="JPEG", quality=92)


def test_probe_underlay_image_size_png_and_jpg(tmp_path: Path) -> None:
    png_path = tmp_path / "plan.png"
    jpg_path = tmp_path / "plan.jpg"
    _save_quadrant_png(png_path, width=180, height=110)
    _save_sample_jpg(jpg_path, width=160, height=90)

    png_info = probe_underlay_image_size(png_path)
    assert png_info.width_px == 180
    assert png_info.height_px == 110
    assert Path(png_info.path) == png_path.resolve()

    jpg_info = probe_underlay_image_size(str(jpg_path))
    assert jpg_info.width_px == 160
    assert jpg_info.height_px == 90
    assert Path(jpg_info.path) == jpg_path.resolve()


def test_probe_underlay_image_size_missing_and_corrupted(tmp_path: Path) -> None:
    missing = tmp_path / "missing.png"
    with pytest.raises(FileNotFoundError) as exc_missing:
        probe_underlay_image_size(missing)
    assert exc_missing.value.args[0].isascii()

    corrupted = tmp_path / "corrupted.png"
    corrupted.write_bytes(b"not-a-valid-image-content")
    with pytest.raises(ValueError) as exc_bad:
        probe_underlay_image_size(corrupted)
    assert exc_bad.value.args[0].isascii()


def test_render_frame_cropping_size_and_buffer_limit(tmp_path: Path) -> None:
    png_path = tmp_path / "quad.png"
    _save_quadrant_png(png_path, width=200, height=120)

    renderer = UnderlayCanvasRenderer()
    spec = UnderlaySpec2D(
        image_path=str(png_path),
        image_width_px=200,
        image_height_px=120,
        origin_world=CanvasPoint2D(0.0, 0.0),
        world_units_per_image_px=1.0,
        opacity=1.0,
        visible=True,
    )

    cam_br = Camera2D(scale=2.0, offset_x_px=-200.0, offset_y_px=-120.0)
    frame = renderer.render_frame(
        cam_br,
        spec,
        viewport_width_px=200.0,
        viewport_height_px=120.0,
    )
    assert frame.status == UnderlayRenderStatus.RENDERED
    assert frame.crop is not None
    assert frame.rgba_image is not None
    assert frame.rgba_image.size == (
        frame.crop.target_width_px,
        frame.crop.target_height_px,
    )
    center_px = frame.rgba_image.getpixel(
        (frame.rgba_image.width // 2, frame.rgba_image.height // 2)
    )
    assert center_px == (255, 255, 0, 255)

    large_png_path = tmp_path / "large_quad.png"
    _save_quadrant_png(large_png_path, width=600, height=400)
    large_spec = UnderlaySpec2D(
        image_path=str(large_png_path),
        image_width_px=600,
        image_height_px=400,
        origin_world=CanvasPoint2D(0.0, 0.0),
        world_units_per_image_px=1.0,
        opacity=1.0,
        visible=True,
    )
    cam_zoom = Camera2D(scale=5.0, offset_x_px=0.0, offset_y_px=0.0, scale_max=5.0)
    capped_frame = renderer.render_frame(
        cam_zoom,
        large_spec,
        viewport_width_px=4000.0,
        viewport_height_px=3000.0,
        max_buffer_dim_px=256,
    )
    assert capped_frame.status == UnderlayRenderStatus.RENDERED
    assert capped_frame.crop is not None
    assert capped_frame.rgba_image is not None
    assert capped_frame.rgba_image.size == (
        capped_frame.crop.target_width_px,
        capped_frame.crop.target_height_px,
    )
    assert capped_frame.rgba_image.width <= 256
    assert capped_frame.rgba_image.height <= 256


def test_render_frame_opacity_and_cache_immutability(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    png_path = tmp_path / "opaque.png"
    _save_quadrant_png(png_path, width=80, height=60)

    open_calls = 0
    real_open = Image.open

    def counting_open(*args, **kwargs):
        nonlocal open_calls
        open_calls += 1
        return real_open(*args, **kwargs)

    monkeypatch.setattr(Image, "open", counting_open)

    renderer = UnderlayCanvasRenderer()
    camera = Camera2D(scale=1.0, offset_x_px=0.0, offset_y_px=0.0)

    spec_half = UnderlaySpec2D(
        image_path=str(png_path),
        image_width_px=80,
        image_height_px=60,
        opacity=0.5,
        visible=True,
    )
    frame_half = renderer.render_frame(camera, spec_half, 100.0, 100.0)
    assert frame_half.status == UnderlayRenderStatus.RENDERED
    assert frame_half.rgba_image is not None
    alpha_half = frame_half.rgba_image.getpixel((10, 10))[3]
    assert alpha_half in (127, 128)
    assert open_calls == 1

    spec_full = UnderlaySpec2D(
        image_path=str(png_path),
        image_width_px=80,
        image_height_px=60,
        opacity=1.0,
        visible=True,
    )
    frame_full = renderer.render_frame(camera, spec_full, 100.0, 100.0)
    assert frame_full.status == UnderlayRenderStatus.RENDERED
    assert frame_full.rgba_image is not None
    alpha_full = frame_full.rgba_image.getpixel((10, 10))[3]
    assert alpha_full == 255
    assert open_calls == 1

    renderer.invalidate()
    assert renderer.last_photo_image is None
    frame_reloaded = renderer.render_frame(camera, spec_full, 100.0, 100.0)
    assert frame_reloaded.status == UnderlayRenderStatus.RENDERED
    assert open_calls == 2


def test_render_frame_hidden_or_out_of_view(tmp_path: Path) -> None:
    png_path = tmp_path / "floor.png"
    _save_quadrant_png(png_path, width=100, height=100)
    renderer = UnderlayCanvasRenderer()

    spec_hidden = UnderlaySpec2D(
        image_path=str(png_path),
        image_width_px=100,
        image_height_px=100,
        visible=False,
    )
    hidden_frame = renderer.render_frame(Camera2D(), spec_hidden, 300.0, 200.0)
    assert hidden_frame.status == UnderlayRenderStatus.HIDDEN_OR_OUT_OF_VIEW
    assert hidden_frame.rgba_image is None

    spec_visible = UnderlaySpec2D(
        image_path=str(png_path),
        image_width_px=100,
        image_height_px=100,
        visible=True,
    )
    far_camera = Camera2D(scale=1.0, offset_x_px=-5000.0, offset_y_px=-5000.0)
    out_frame = renderer.render_frame(far_camera, spec_visible, 200.0, 200.0)
    assert out_frame.status == UnderlayRenderStatus.HIDDEN_OR_OUT_OF_VIEW
    assert out_frame.rgba_image is None


def test_render_frame_missing_and_corrupted_graceful(tmp_path: Path) -> None:
    renderer = UnderlayCanvasRenderer()
    camera = Camera2D()

    missing_spec = UnderlaySpec2D(
        image_path=str(tmp_path / "does_not_exist.png"),
        image_width_px=100,
        image_height_px=100,
        visible=True,
    )
    missing_frame = renderer.render_frame(camera, missing_spec, 200.0, 200.0)
    assert missing_frame.status == UnderlayRenderStatus.MISSING_FILE
    assert missing_frame.rgba_image is None
    assert missing_frame.message_ascii_pl != ""
    assert missing_frame.message_ascii_pl.isascii()

    bad_file = tmp_path / "broken.jpg"
    bad_file.write_bytes(b"\x00\x01\x02broken_jpeg_stream")
    bad_spec = UnderlaySpec2D(
        image_path=str(bad_file),
        image_width_px=100,
        image_height_px=100,
        visible=True,
    )
    bad_frame = renderer.render_frame(camera, bad_spec, 200.0, 200.0)
    assert bad_frame.status == UnderlayRenderStatus.LOAD_ERROR
    assert bad_frame.rgba_image is None
    assert bad_frame.message_ascii_pl != ""
    assert bad_frame.message_ascii_pl.isascii()


def test_render_frame_relative_path_with_base_dir(tmp_path: Path) -> None:
    sub_dir = tmp_path / "assets" / "plans"
    sub_dir.mkdir(parents=True)
    jpg_path = sub_dir / "hall_a.jpg"
    _save_sample_jpg(jpg_path, width=120, height=80)

    renderer = UnderlayCanvasRenderer()
    spec = UnderlaySpec2D(
        image_path="assets/plans/hall_a.jpg",
        image_width_px=120,
        image_height_px=80,
        opacity=0.8,
        visible=True,
    )
    frame = renderer.render_frame(
        Camera2D(),
        spec,
        viewport_width_px=200.0,
        viewport_height_px=150.0,
        base_dir=tmp_path,
    )
    assert frame.status == UnderlayRenderStatus.RENDERED
    assert frame.rgba_image is not None
    assert frame.rgba_image.size == (120, 80)


def test_render_to_canvas_integration_and_gc_reference(tmp_path: Path) -> None:
    png_path = tmp_path / "canvas_plan.png"
    _save_quadrant_png(png_path, width=140, height=90)

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tkinter display unavailable: {exc}")

    try:
        root.withdraw()
        canvas = tk.Canvas(root, width=300, height=200)
        canvas.pack()
        fg_line = canvas.create_line(0, 0, 100, 100, tags=("network",))

        renderer = UnderlayCanvasRenderer()
        spec = UnderlaySpec2D(
            image_path=str(png_path),
            image_width_px=140,
            image_height_px=90,
            opacity=0.65,
            visible=True,
        )
        frame = renderer.render_to_canvas(
            canvas,
            Camera2D(),
            spec,
            viewport_width_px=300.0,
            viewport_height_px=200.0,
            tag="underlay",
        )
        assert frame.status == UnderlayRenderStatus.RENDERED
        assert renderer.last_photo_image is not None

        underlay_items = canvas.find_withtag("underlay")
        assert len(underlay_items) == 1
        all_items = canvas.find_all()
        assert all_items.index(underlay_items[0]) < all_items.index(fg_line)

        hidden_spec = UnderlaySpec2D(
            image_path=str(png_path),
            image_width_px=140,
            image_height_px=90,
            visible=False,
        )
        hidden_frame = renderer.render_to_canvas(
            canvas,
            Camera2D(),
            hidden_spec,
            viewport_width_px=300.0,
            viewport_height_px=200.0,
            tag="underlay",
        )
        assert hidden_frame.status == UnderlayRenderStatus.HIDDEN_OR_OUT_OF_VIEW
        assert renderer.last_photo_image is None
        assert len(canvas.find_withtag("underlay")) == 0
    finally:
        root.destroy()