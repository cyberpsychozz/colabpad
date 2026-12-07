import pytest
from pydantic import ValidationError

from app.alive.rasterize import render
from app.sim.bridge import reaches
from tests.accounts import sign_in
from tests.conftest import stroke_in


def test_fill_and_marks_keep_their_geometry_in_storage_and_rendering(client, application):
    repo = application.state.repo
    sign_in(application, client)
    fill = stroke_in(kind="fill", width=1, color="#E53935",
                     points=[[10, 10, .5], [80, 42, .5], [10, 42, .5], [30, 80, .5]])
    marks = stroke_in(kind="marks", width=6, color="#000000",
                      points=[[20, 90, .5], [40, 90, .5], [60, 90, .5], [60, 90, .5]])
    for stroke in (fill, marks):
        repo.insert_stroke(stroke, (0, 0))
    strokes = client.get("/api/canvases/world/chunks/0/0").json()["strokes"]
    assert [stroke["kind"] for stroke in strokes] == ["fill", "marks"]
    pixels = render(strokes, 0, 0, 100, 100)
    assert tuple(pixels[30, 60]) == (229, 57, 53, 255)
    assert pixels[58, 50, 3] == 0
    assert pixels[90, 30, 3] == pixels[90, 60, 3] == 255
    assert pixels[90, 50, 3] == 0
    assert reaches(strokes[0]["points"], 70, 35, 1, "fill")
    assert not reaches(strokes[1]["points"], 50, 90, 1, "marks")


def test_pair_geometry_rejects_malformed_rectangles_and_unpaired_marks():
    with pytest.raises(ValidationError, match="positive area"):
        stroke_in(kind="fill", points=[[50, 20, .5], [50, 60, .5]])
    with pytest.raises(ValidationError, match="point pairs"):
        stroke_in(kind="marks", points=[[30, 20, .5], [50, 60, .5], [60, 70, .5]])
