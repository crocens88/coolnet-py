import tkinter as tk
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from PIL import Image, ImageTk, UnidentifiedImageError

from coolnet.ui.canvas_geometry import Camera2D
from coolnet.ui.underlay_geometry import (
    MAX_RENDER_BUFFER_DIM_PX,
    UnderlaySpec2D,
    UnderlayViewportCrop,
    compute_underlay_viewport_crop,
)

_IMAGE_LOAD_ERRORS = (
    UnidentifiedImageError,
    Image.DecompressionBombError,
    OSError,
    ValueError,
    SyntaxError,
    EOFError,
)


class UnderlayRenderStatus(StrEnum):
    RENDERED = "rendered"
    HIDDEN_OR_OUT_OF_VIEW = "hidden_or_out_of_view"
    MISSING_FILE = "missing_file"
    LOAD_ERROR = "load_error"


@dataclass(frozen=True)
class UnderlayImageInfo:
    path: str
    width_px: int
    height_px: int


@dataclass(frozen=True)
class RenderedUnderlayFrame:
    status: UnderlayRenderStatus
    crop: UnderlayViewportCrop | None = None
    rgba_image: Image.Image | None = None
    message_ascii_pl: str = ""


def _resolve_underlay_path(
    image_path: Path | str,
    base_dir: Path | str | None = None,
) -> Path:
    raw_text = str(image_path).strip()
    if not raw_text:
        raise FileNotFoundError("Sciezka pliku podkladu jest pusta.")
    raw_path = Path(raw_text)
    if not raw_path.is_absolute() and base_dir is not None:
        return (Path(base_dir) / raw_path).resolve()
    return raw_path.resolve()


def probe_underlay_image_size(image_path: Path | str) -> UnderlayImageInfo:
    try:
        resolved = _resolve_underlay_path(image_path)
    except (OSError, ValueError) as exc:
        if isinstance(exc, FileNotFoundError):
            raise
        raise ValueError(f"Nieprawidlowa sciezka pliku podkladu: {image_path}") from exc

    if not resolved.exists() or not resolved.is_file():
        raise FileNotFoundError(f"Brak pliku podkladu: {resolved}")

    try:
        with Image.open(resolved) as img:
            width_px, height_px = img.size
    except _IMAGE_LOAD_ERRORS as exc:
        raise ValueError(f"Nie mozna odczytac pliku obrazu podkladu: {resolved}") from exc

    if width_px <= 0 or height_px <= 0:
        raise ValueError(
            f"Nieprawidlowe wymiary obrazu podkladu: {width_px}x{height_px}"
        )

    return UnderlayImageInfo(
        path=str(resolved),
        width_px=int(width_px),
        height_px=int(height_px),
    )


class UnderlayCanvasRenderer:
    def __init__(self) -> None:
        self._cache_key: tuple[Path, int, int] | None = None
        self._cached_rgba: Image.Image | None = None
        self._last_photo_image: ImageTk.PhotoImage | None = None

    @property
    def last_photo_image(self) -> ImageTk.PhotoImage | None:
        return self._last_photo_image

    def invalidate(self) -> None:
        self._cache_key = None
        self._cached_rgba = None
        self._last_photo_image = None

    def _load_cached_rgba(self, resolved_path: Path) -> Image.Image:
        stat_result = resolved_path.stat()
        key = (resolved_path, stat_result.st_mtime_ns, stat_result.st_size)
        if self._cache_key == key and self._cached_rgba is not None:
            return self._cached_rgba

        with Image.open(resolved_path) as img:
            rgba = img.convert("RGBA")

        self._cache_key = key
        self._cached_rgba = rgba
        return rgba

    def render_frame(
        self,
        camera: Camera2D,
        spec: UnderlaySpec2D,
        viewport_width_px: float,
        viewport_height_px: float,
        *,
        base_dir: Path | str | None = None,
        max_buffer_dim_px: int = MAX_RENDER_BUFFER_DIM_PX,
    ) -> RenderedUnderlayFrame:
        if not spec.visible:
            return RenderedUnderlayFrame(
                status=UnderlayRenderStatus.HIDDEN_OR_OUT_OF_VIEW
            )

        try:
            resolved = _resolve_underlay_path(spec.image_path, base_dir=base_dir)
        except FileNotFoundError as exc:
            self._cache_key = None
            self._cached_rgba = None
            return RenderedUnderlayFrame(
                status=UnderlayRenderStatus.MISSING_FILE,
                message_ascii_pl=str(exc),
            )
        except (OSError, ValueError):
            self._cache_key = None
            self._cached_rgba = None
            return RenderedUnderlayFrame(
                status=UnderlayRenderStatus.LOAD_ERROR,
                message_ascii_pl=(
                    f"Nieprawidlowa sciezka pliku podkladu: {spec.image_path}"
                ),
            )

        if not resolved.exists() or not resolved.is_file():
            self._cache_key = None
            self._cached_rgba = None
            return RenderedUnderlayFrame(
                status=UnderlayRenderStatus.MISSING_FILE,
                message_ascii_pl=f"Brak pliku podkladu: {resolved}",
            )

        try:
            src_rgba = self._load_cached_rgba(resolved)
        except _IMAGE_LOAD_ERRORS:
            self._cache_key = None
            self._cached_rgba = None
            return RenderedUnderlayFrame(
                status=UnderlayRenderStatus.LOAD_ERROR,
                message_ascii_pl=f"Uszkodzony lub nieobslugiwany obraz: {resolved}",
            )

        crop = compute_underlay_viewport_crop(
            camera,
            spec,
            viewport_width_px,
            viewport_height_px,
            max_buffer_dim_px=max_buffer_dim_px,
        )
        if crop is None:
            return RenderedUnderlayFrame(
                status=UnderlayRenderStatus.HIDDEN_OR_OUT_OF_VIEW
            )

        src_w, src_h = src_rgba.size
        left = max(0, min(crop.crop_left_px, src_w))
        top = max(0, min(crop.crop_top_px, src_h))
        right = max(left, min(crop.crop_right_px, src_w))
        bottom = max(top, min(crop.crop_bottom_px, src_h))
        if right <= left or bottom <= top:
            return RenderedUnderlayFrame(
                status=UnderlayRenderStatus.HIDDEN_OR_OUT_OF_VIEW
            )

        cropped = src_rgba.crop((left, top, right, bottom))
        crop_w = right - left
        crop_h = bottom - top
        target_size = (crop.target_width_px, crop.target_height_px)

        if cropped.size != target_size:
            is_downscale = (
                crop.target_width_px < crop_w or crop.target_height_px < crop_h
            )
            resample = (
                Image.Resampling.LANCZOS
                if is_downscale
                else Image.Resampling.BILINEAR
            )
            frame_rgba = cropped.resize(target_size, resample=resample)
        else:
            frame_rgba = cropped.copy()

        opacity = max(0.0, min(1.0, float(spec.opacity)))
        if opacity < 1.0:
            alpha = frame_rgba.getchannel("A").point(
                lambda px: int(round(px * opacity))
            )
            frame_rgba.putalpha(alpha)

        return RenderedUnderlayFrame(
            status=UnderlayRenderStatus.RENDERED,
            crop=crop,
            rgba_image=frame_rgba,
        )

    def render_to_canvas(
        self,
        canvas: tk.Canvas,
        camera: Camera2D,
        spec: UnderlaySpec2D,
        viewport_width_px: float,
        viewport_height_px: float,
        *,
        base_dir: Path | str | None = None,
        tag: str = "underlay",
    ) -> RenderedUnderlayFrame:
        frame = self.render_frame(
            camera,
            spec,
            viewport_width_px,
            viewport_height_px,
            base_dir=base_dir,
        )
        canvas.delete(tag)

        if (
            frame.status != UnderlayRenderStatus.RENDERED
            or frame.rgba_image is None
            or frame.crop is None
        ):
            self._last_photo_image = None
            return frame

        # FIX: bind PhotoImage to canvas Tk interpreter and keep reference alive against GC
        photo = ImageTk.PhotoImage(frame.rgba_image, master=canvas)
        self._last_photo_image = photo
        canvas.create_image(
            frame.crop.screen_x_px,
            frame.crop.screen_y_px,
            image=photo,
            anchor="nw",
            tags=(tag,),
        )
        canvas.tag_lower(tag)
        return frame