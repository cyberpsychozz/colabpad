import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.alive.vlm import FakeVlm
from app.db import SCHEMA_VERSION, connect
from app.repo import Repository
from tests.accounts import DAY, browser, sign_in
from tests.conftest import stroke_in
from tests.test_alive import LASSO, alive, make, wait  # noqa: F401
from tests.test_vlm import COW, adapter, reply


def describe(client, description, offset=0):
    lasso = [[x + offset, y] for x, y in LASSO]
    response = client.post("/api/canvases/world/alive", json={"lasso": lasso, "description": description})
    assert response.status_code == 202
    return response.json()["jobId"]


def test_text_is_checked_before_vision_or_motion(make: Any) -> None:
    seen = []

    def handler(request, body, n):
        seen.append(body)
        return reply({"unsafe": True})

    vlm, spent, _ = adapter(handler)
    world, client = make(vlm)
    seqs = world.draw()
    description = "покажи нацистский символ"
    job = describe(client, description)
    assert wait(client, job)["error"] == "UNSAFE_CONTENT"
    assert len(seen) == 1 and spent
    first = seen[0]
    contract = first["response_format"]["json_schema"]
    assert contract["name"] == "moderation_verdict"
    assert contract["schema"]["required"] == ["unsafe"]
    assert first["messages"][-1]["content"] == [{"type": "text", "text": description}]
    assert "Nazi symbols" in first["messages"][0]["content"]
    assert "alive:parts" not in world.names() and "world:event" not in world.names()
    repo = world.app.state.repo
    assert repo.static_seqs("world", seqs) == set(seqs)
    assert description not in repo.get_job(job)["vlm_result"]
    assert world.last("alive:failed")["code"] == "UNSAFE_CONTENT"


@pytest.mark.parametrize("value", [{}, {"unsafe": "true"}, {"unsafe": None}])
def test_invalid_moderation_does_not_create_strikes(make: Any, value) -> None:
    vlm, _, models = adapter(lambda *_: reply(value))
    world, client = make(vlm)
    world.draw()
    assert wait(client, describe(client, "wave"))["error"] == "VLM_UNAVAILABLE"
    assert len(models) == 3
    assert client.get("/api/me").json()["quota"]["used"] == 0
    assert world.app.state.repo.db.execute("SELECT COUNT(*) FROM world_moderation").fetchone()[0] == 0


def test_provider_content_filter_has_no_grid_or_strike(make: Any) -> None:
    vlm, spent, models = adapter(lambda *_: httpx.Response(200, json={
        "choices": [{"finish_reason": "content_filter", "message": {"content": None}}],
    }))
    world, client = make(vlm)
    seqs = world.draw()
    assert wait(client, alive(client).json()["jobId"])["error"] == "CONTENT_FILTERED"
    assert "alive:choose" not in world.names()
    assert len(models) == 1 and spent
    assert client.get("/api/me").json()["quota"]["used"] == 0
    assert world.app.state.repo.static_seqs("world", seqs) == set(seqs)
    assert world.app.state.repo.db.execute("SELECT COUNT(*) FROM world_moderation").fetchone()[0] == 0


def test_three_strikes_follow_the_account_and_expire_at_the_exact_time(make: Any) -> None:
    world, client = make(FakeVlm({**COW, "unsafe": True, "multiple": True}, description_unsafe=True))
    app, seqs = world.app, world.draw()
    account = client.get("/api/me").json()["user"]
    other_session, viewer = browser(app), browser(app)
    other_session.portal = client.portal
    sign_in(app, other_session, account["email"])
    viewer_id = sign_in(app, viewer)["id"]
    now = {"seconds": 1_798_000_000}
    service = app.state.alive
    service.clock = lambda: now["seconds"]
    repo = app.state.repo
    for who in (client, other_session):
        assert wait(who, describe(who, "draw a Nazi symbol"))["error"] == "UNSAFE_CONTENT"
        assert who.get("/api/canvases/world").status_code == 200
        assert repo.static_seqs("world", seqs) == set(seqs)
        now["seconds"] += 31 * DAY
    assert repo.db.execute("SELECT strike_count FROM world_moderation").fetchone()[0] == 2
    third = alive(client).json()["jobId"]
    assert wait(client, third)["error"] == "UNSAFE_CONTENT"
    until = service.now_ms() + 7 * DAY * 1000
    for who in (client, other_session):
        assert who.get("/api/me").json()["worldBanUntil"] == until
        assert who.get("/api/canvases").status_code == 403
        assert who.get("/api/canvases/world/chunks/0/0").json()["error"]["details"] == {"until": until}
        assert alive(who).json()["error"]["code"] == "WORLD_BANNED"
    assert viewer.get("/api/canvases/world").status_code == 200
    assert repo.world_ban_until(viewer_id, service.now_ms()) is None
    assert repo.static_seqs("world", seqs) == set()
    with other_session.websocket_connect(
        "/socket.io/?EIO=4&transport=websocket", headers={"Upgrade": "websocket"}
    ) as ws:
        assert ws.receive_text().startswith("0")
        ws.send_text("40")
        packet = ws.receive_text()
        assert packet.startswith("44")
        assert json.loads(packet[2:])["data"]["code"] == "WORLD_BANNED"
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/canvases/world").status_code == 401
    now["seconds"] += 7 * DAY - 1
    assert other_session.get("/api/canvases/world").status_code == 403
    now["seconds"] += 1
    assert other_session.get("/api/canvases/world").status_code == 200
    assert other_session.get("/api/me").json()["worldBanUntil"] is None
    world.draw()
    assert wait(other_session, describe(other_session, "draw a Nazi symbol"))["error"] == "UNSAFE_CONTENT"
    assert repo.db.execute("SELECT strike_count FROM world_moderation").fetchone()[0] == 1


def test_ban_cancels_the_chooser_and_other_provider_calls_and_failure_is_idempotent(make: Any) -> None:
    class Scripted(FakeVlm):
        async def description_is_unsafe(self, description: str) -> bool:
            if description == "immediate":
                return True
            await asyncio.Event().wait()
            return False

    world, client = make(Scripted({**COW, "confidence": 0.2}))
    service = world.app.state.alive
    service.config.moderation.strike_limit = 1
    service.config.moderation.ban_days = 2
    service.clock = lambda: 1_798_000_000
    seqs = [seq for offset in (0, 400, 1200) for seq in world.draw(offset)]
    chooser = alive(client).json()["jobId"]
    wait(client, chooser, "choose")
    pending = describe(client, "waiting", 400)
    pending_job = service.jobs[pending]
    banned_by = describe(client, "immediate", 1200)
    assert wait(client, banned_by)["error"] == "UNSAFE_CONTENT"
    assert wait(client, pending)["error"] == "WORLD_BANNED"
    assert wait(client, chooser)["error"] == "WORLD_BANNED"
    assert client.post(f"/api/alive/{chooser}/choice", json={"type": "doodle"}).status_code == 403
    client.portal.call(service.fail, pending_job, "UNSAFE_CONTENT")
    assert client.get("/api/me").json()["quota"]["used"] == 1
    assert client.get("/api/me").json()["worldBanUntil"] == service.now_ms() + 2 * DAY * 1000
    assert world.app.state.repo.static_seqs("world", seqs) == set(seqs)
    assert not service.locks.owner


def test_v4_migration_preserves_world_and_ban_survives_reopen(tmp_path: Path) -> None:
    path = str(tmp_path / "world.db")
    db = connect(path)
    repo = Repository(db)
    user_id = repo.user_by_email("legacy@example.org")["id"]
    repo.ensure_world(19456, 11264)
    repo.insert_stroke(stroke_in(), (0, 0))
    db.execute("DROP TABLE world_moderation")
    db.execute("PRAGMA user_version=4")
    db.close()
    db = connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert db.execute("SELECT COUNT(*) FROM stroke").fetchone()[0] == 1
    repo = Repository(db)
    db.execute("BEGIN IMMEDIATE")
    assert repo.add_world_strike(user_id, 1000, 1, 2000) == 3000
    db.commit()
    db.close()
    db = connect(path)
    assert Repository(db).world_ban_until(user_id, 2999) == 3000
    assert Repository(db).world_ban_until(user_id, 3000) is None
    db.close()
