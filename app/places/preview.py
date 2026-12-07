"""Server-side preview rendering for published community places."""

from io import BytesIO
from pathlib import Path
from typing import Any

import skia
from PIL import Image

from app.alive.rasterize import render_stroke

PAPER_RGB = (246, 244, 238)


def _entity_view_scale(params: dict[str, Any]) -> float:
    data = params.get("data")
    if isinstance(data, dict) and isinstance(data.get("view"), dict):
        return float(data["view"].get("scale", 1.0))
    return 1.0


def _world_bbox(
    strokes: list[dict[str, Any]],
    entities: list[dict[str, Any]],
    bounds: list[int],
) -> tuple[float, float, float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for st in strokes:
        pad = float(st.get("width", 4)) * 0.75 + 2.0
        for pt in st.get("points") or ():
            xs.extend((pt[0] - pad, pt[0] + pad))
            ys.extend((pt[1] - pad, pt[1] + pad))
    for ent in entities:
        params = ent.get("params") or {}
        vscale = _entity_view_scale(params)
        half_w = float(params.get("w") or 96) * vscale * 0.5
        half_h = float(params.get("h") or 96) * vscale * 0.5
        xs.extend((float(ent["x"]) - half_w, float(ent["x"]) + half_w))
        ys.extend((float(ent["y"]) - half_h, float(ent["y"]) + half_h))
    if not xs or not ys:
        cx, cy = bounds[0] / 2.0, bounds[1] / 2.0
        return cx - 480.0, cy - 300.0, cx + 480.0, cy + 300.0
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    if x1 - x0 < 320.0:
        mid = (x0 + x1) / 2.0
        x0, x1 = mid - 160.0, mid + 160.0
    if y1 - y0 < 200.0:
        mid = (y0 + y1) / 2.0
        y0, y1 = mid - 100.0, mid + 100.0
    return x0, y0, x1, y1


def render_place_preview(
    snapshot: dict[str, Any],
    sprites_dir: Path,
    cutouts: dict[str, str],
    width: int = 480,
    height: int = 300,
) -> bytes:
    """Render static strokes and living entity cutouts onto a warm paper thumbnail PNG."""
    static_strokes = [s for s in snapshot.get("strokes") or () if s.get("static", True)]
    entities = snapshot.get("entities") or []
    x0, y0, x1, y1 = _world_bbox(static_strokes, entities, snapshot["bounds"])
    margin = 20.0
    avail_w = max(1.0, width - margin * 2)
    avail_h = max(1.0, height - margin * 2)
    scale = min(avail_w / (x1 - x0), avail_h / (y1 - y0))
    offset_x = (width - (x1 - x0) * scale) / 2.0 - x0 * scale
    offset_y = (height - (y1 - y0) * scale) / 2.0 - y0 * scale

    surface = skia.Surface(width, height)
    canvas = surface.getCanvas()
    canvas.clear(skia.Color(*PAPER_RGB, 255))
    canvas.save()
    canvas.translate(offset_x, offset_y)
    canvas.scale(scale, scale)
    for stroke in static_strokes:
        render_stroke(canvas, stroke)
    canvas.restore()

    rgba = surface.makeImageSnapshot().toarray(
        colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kUnpremul_AlphaType
    )
    image = Image.fromarray(rgba, "RGBA")

    root = sprites_dir.resolve()
    for ent in entities:
        rel = cutouts.get(ent.get("sprite_id") or "")
        if not rel:
            continue
        cutout_file = (root / rel).resolve()
        if not cutout_file.is_file() or root not in cutout_file.parents:
            continue
        try:
            with Image.open(cutout_file) as raw:
                sprite_img = raw.convert("RGBA")
        except OSError:
            continue
        params = ent.get("params") or {}
        vscale = _entity_view_scale(params)
        world_w = float(params.get("w") or sprite_img.width) * vscale
        world_h = float(params.get("h") or sprite_img.height) * vscale
        target_w = max(1, round(world_w * scale))
        target_h = max(1, round(world_h * scale))
        if target_w > width * 2 or target_h > height * 2:
            continue
        resized = sprite_img.resize((target_w, target_h), Image.Resampling.BILINEAR)
        px = round(float(ent["x"]) * scale + offset_x - target_w / 2.0)
        py = round(float(ent["y"]) * scale + offset_y - target_h / 2.0)
        # Clip source and destination bounds so negative/overflowing coordinates never crash Pillow.
        dx0, dy0 = max(0, px), max(0, py)
        dx1, dy1 = min(width, px + target_w), min(height, py + target_h)
        if dx0 < dx1 and dy0 < dy1:
            cropped = resized.crop((dx0 - px, dy0 - py, dx1 - px, dy1 - py))
            image.alpha_composite(cropped, (dx0, dy0))

    out = BytesIO()
    image.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()
