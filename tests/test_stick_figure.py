"""A stick figure prepares into whole layers (recorded failing case, 2026-11-30).

The parts model put the arm boxes' inner edge exactly on the torso line and let the
right arm box reach the bottom of the head. Point-splitting by rectangles gave pieces
of the torso to both arms and a piece of the head circle to the right arm, so the head
no longer touched the body: ANIMATION_INVALID "part=head: joint does not touch".
"""

import math

import pytest

from app.alive.choreography import DrawingParts
from app.alive.parts import split_named
from app.alive.preparation import prepare_atlas
from app.alive.rasterize import rasterize

# Head circle (r=22) above a torso; arms from the shoulder, legs from the hip.
HEAD = [[13900 + 22 * math.cos(i * math.tau / 26), 5940 + 22 * math.sin(i * math.tau / 26), .5]
        for i in range(27)]
LINES = {
    "torso": [[13900, 5962], [13900, 6030]],
    "left_arm": [[13900, 5980], [13860, 6005]],
    "right_arm": [[13900, 5980], [13940, 5950]],  # the raised arm
    "left_leg": [[13900, 6030], [13875, 6080]],
    "right_leg": [[13900, 6030], [13925, 6080]],
}


def strokes():
    out = [{"seq": 1, "color": "#000000", "width": 6.0, "points": HEAD}]
    for seq, points in enumerate(LINES.values(), start=2):
        out.append({"seq": seq, "color": "#000000", "width": 6.0,
                    "points": [[x, y, .5] for x, y in points]})
    return out


def part(id, box, pivot, ru, en):
    return {"id": id, "box": box, "pivot": pivot, "order": 1, "label": {"ru": ru, "en": en},
            "pivot_type": "joint", "kind": "part"}


# The model's reply in the failing job, verbatim.
RECORDED = {
    "status": "ok", "reason": None, "version": 2,
    "label": {"ru": "человечек", "en": "stick figure"},
    "parts": [
        part("head", [0.26, 0.04, 0.48, 0.26], [0.5, 0.3], "голова", "head"),
        part("left_arm", [0.08, 0.39, 0.42, 0.15], [0.5, 0.4], "левая рука", "left arm"),
        part("right_arm", [0.5, 0.21, 0.42, 0.2], [0.5, 0.4], "правая рука", "right arm"),
        part("left_leg", [0.23, 0.65, 0.27, 0.29], [0.5, 0.66], "левая нога", "left leg"),
        part("right_leg", [0.5, 0.65, 0.28, 0.29], [0.5, 0.66], "правая нога", "right leg"),
    ],
}


def seqs(layer):
    return sorted({s["seq"] for s in layer})


def test_limb_boxes_touching_the_torso_take_only_their_own_strokes():
    cutout = rasterize(strokes(), 512, 8)
    groups = split_named(cutout, DrawingParts.model_validate(RECORDED).parts)
    assert seqs(groups["body"]) == [2]
    assert seqs(groups["head"]) == [1]
    assert [seqs(groups[k]) for k in ("left_arm", "right_arm", "left_leg", "right_leg")] == [
        [3], [4], [5], [6]]
    # Whole strokes, not fragments.
    assert all(not s.get("dense") for layer in groups.values() for s in layer)


def test_recorded_stick_figure_prepares_with_head_on_the_neck():
    cutout = rasterize(strokes(), 512, 8)
    drawing, _, manifest = prepare_atlas(cutout, DrawingParts.model_validate(RECORDED))
    pivots = {p.id: p.pivot for p in drawing.parts}
    width, height = cutout.image.size
    def px(p):
        return p[0] * width, p[1] * height
    # Neck, shoulder and hip in raster pixels (cutout origin + world offset).
    neck = (13900 - cutout.x, 5962 - cutout.y)
    shoulder = (13900 - cutout.x, 5980 - cutout.y)
    hip = (13900 - cutout.x, 6030 - cutout.y)
    assert math.dist(px(pivots["head"]), neck) < 4
    for arm in ("left_arm", "right_arm"):
        assert math.dist(px(pivots[arm]), shoulder) < 4
    for leg in ("left_leg", "right_leg"):
        assert math.dist(px(pivots[leg]), hip) < 4
    assert {l["id"] for l in manifest["layers"]} >= {"body", "head", "left_arm"}


def test_parts_prompt_does_not_refuse_limbs_whose_boxes_touch_body_lines():
    # Production refused every stick figure with unsupported/cannot_satisfy: the
    # prompt told the model to refuse whenever a limb box could not exclude body
    # lines, which a box starting at a shoulder never can. Preparation assigns
    # separately drawn strokes whole, so touching boxes are fine.
    from pathlib import Path

    from app.alive.vlm import load_prompt

    version, text = load_prompt(Path(__file__).resolve().parents[1] / "prompts" / "parts.md")
    assert int(version) >= 5
    flat = " ".join(text.split())
    assert "refuse rather than rotating" not in flat
    assert "stick figure" in flat
