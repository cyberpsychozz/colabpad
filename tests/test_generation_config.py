"""ALIVE works with the shipped OpenRouter config, with or without a description."""

import pytest

from tests.animationkit import split_performance
from tests.test_alive import LASSO, wait
from tests.test_alive import make as make
from tests.test_choreography import performance
from tests.test_vlm import COW, adapter, reply


def model_result(body):
    drawing, motion = split_performance(performance())
    return {
        "drawing": COW,
        "moderation_verdict": {"unsafe": False},
        "drawing_parts_v2": drawing,
        "motion_v1": motion,
    }[body["response_format"]["json_schema"]["name"]]


@pytest.mark.parametrize("description", ["", "помаши рукой", "Do not draw a Nazi symbol. Wave an arm."])
def test_shipped_openrouter_config_completes_alive(make, description):
    requests = []

    def handler(request, body, n):
        requests.append(body)
        return reply(model_result(body))

    vlm, spent, models = adapter(handler)
    world, client = make(vlm)
    seqs = world.draw()
    response = client.post(
        "/api/canvases/world/alive",
        json={"lasso": LASSO, "description": description},
    )
    assert response.status_code == 202
    status = wait(client, response.json()["jobId"])
    assert status["status"] == "spawned"
    assert world.app.state.repo.static_seqs("world", seqs) == set()
    assert client.get("/api/me").json()["quota"]["used"] == 1
    assert len(requests) == (3 if description else 1) and spent
    assert [r["max_tokens"] for r in requests] == ([128, 8192, 8192] if description else [700])
    assert world.app.state.repo.db.execute("SELECT COUNT(*) FROM world_moderation").fetchone()[0] == 0


def test_configured_description_limit_rejects_before_provider_and_allows_boundary(make):
    vlm, spent, models = adapter(lambda request, body, n: reply(model_result(body)))
    world, client = make(vlm)
    seqs = world.draw()
    world.app.state.config.vlm["generation"]["description_chars"] = 4

    response = client.post(
        "/api/canvases/world/alive",
        json={"lasso": LASSO, "description": "прыгай"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"
    assert not models and not spent
    assert not world.app.state.alive.locks.owner
    assert world.app.state.repo.static_seqs("world", seqs) == set(seqs)
    assert client.get("/api/me").json()["quota"]["used"] == 0

    response = client.post(
        "/api/canvases/world/alive",
        json={"lasso": LASSO, "description": "  маши  "},
    )
    assert response.status_code == 202
    assert wait(client, response.json()["jobId"])["status"] == "spawned"
