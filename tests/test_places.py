"""Community places: bounded gallery worlds, quotas, freeze-on-lapse, remoderation, purge, and backups."""

import asyncio
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.models import StrokeEditIn, StrokeIn
from tests.accounts import browser, give_plus, set_clock, sign_in


def _add_stroke(
    application: FastAPI,
    canvas_id: str,
    session_id: str,
    points: list[tuple[float, float, float]] = [(120.0, 120.0, 0.5), (240.0, 220.0, 0.5)],
    color: str = "#1E88E5",
) -> dict[str, Any]:
    canvas = application.state.repo.get_canvas(canvas_id)
    chunk_size = application.state.config.limits["world"]["chunk_size"]
    stroke = StrokeIn.model_validate(
        {
            "canvasId": canvas_id,
            "clientId": str(uuid4()),
            "color": color,
            "width": 6.0,
            "points": points,
        },
        context={"bounds": (canvas["bounds_w"], canvas["bounds_h"]), "chunk": chunk_size},
    )
    saved, _ = application.state.repo.insert_stroke(stroke, (0, 0), session_id)
    return saved


def test_publish_priority_moderation_gallery_and_cloning(
    application: FastAPI, client: TestClient
) -> None:
    repo = application.state.repo
    free_client, plus_client, mod_client, player_client = (
        client,
        browser(application),
        browser(application),
        browser(application),
    )
    now = {"t": 1_800_000_000.0}
    set_clock(application, now)
    sign_in(application, free_client, "free.creator@example.org")
    plus_user = sign_in(application, plus_client, "plus.creator@example.org")
    give_plus(application, plus_user["id"])
    mod_user = sign_in(application, mod_client, "mod@example.org")
    player_user = sign_in(application, player_client, "player@example.org")

    assert not mod_client.get("/api/me").json().get("moderator")
    repo.grant_role(mod_user["id"], "moderator")
    assert mod_client.get("/api/me").json()["moderator"] is True

    # Ordinary private rooms (Plus) are separate and CANNOT be published to /places.
    private_room = plus_client.post("/api/canvases", json={"title": "Private Room"}).json()["id"]
    plus_sid = repo.cookie_session(plus_client.cookies["cp_session"])["id"]
    _add_stroke(application, private_room, plus_sid)
    assert (
        plus_client.post(
            "/api/places", json={"canvasId": private_room, "title": "Nope", "category": "art"}
        ).status_code
        == 403
    )

    # Free creator creates a bounded gallery draft world (3072x2048); empty world cannot be published.
    free_world = free_client.post("/api/places/worlds", json={"title": "Free Track"}).json()["id"]
    free_cfg = free_client.get(f"/api/canvases/{free_world}").json()
    assert free_cfg["bounds"] == {"w": 3072, "h": 2048}
    assert free_cfg["placeWorld"] is True and free_cfg["placeOrigin"] == "draft"
    # Bounded gallery worlds do not appear in ordinary Private Rooms (/api/canvases).
    assert free_client.get("/api/canvases").json()["owned"] == []

    assert (
        free_client.post(
            "/api/places", json={"canvasId": free_world, "title": "Empty", "category": "race"}
        ).json()["error"]["code"]
        == "PLACE_EMPTY"
    )
    free_sid = repo.cookie_session(free_client.cookies["cp_session"])["id"]
    visible = _add_stroke(application, free_world, free_sid)
    erased = _add_stroke(
        application, free_world, free_sid, [(300.0, 300.0, 0.5), (360.0, 360.0, 0.5)], "#E53935"
    )
    repo.edit_strokes(
        StrokeEditIn(canvasId=free_world, clientId=uuid4(), seqs=[erased["seq"]], hidden=True),
        free_sid,
        lambda _: False,
    )

    # Free submits first; Plus submits second with a linked vehicle + remote pair (including persisted view.bound).
    sub_free = free_client.post(
        "/api/places", json={"canvasId": free_world, "title": "Free Drift", "category": "race"}
    )
    assert sub_free.status_code == 201 and sub_free.json()["status"] == "pending"
    free_place_id = sub_free.json()["id"]

    now["t"] += 30
    plus_world = plus_client.post("/api/places/worlds", json={"title": "Plus Arena"}).json()["id"]
    car_stroke = _add_stroke(application, plus_world, plus_sid)
    car_id, remote_id = str(uuid4()), str(uuid4())
    sprite_id = repo.db.execute("SELECT id FROM sprite LIMIT 1").fetchone()[0]
    repo.insert_entity(
        {
            "id": car_id,
            "canvas_id": plus_world,
            "sprite_id": sprite_id,
            "archetype": "vehicle",
            "label": {"ru": "машина", "en": "car"},
            "x": 20.0,
            "y": 20.0,
            "vx": 0.0,
            "vy": 0.0,
            "facing": "right",
            "state": "idle",
            "hp": 100.0,
            "params": {"w": 80, "h": 50, "variant": "car", "data": {"hit_after": 99999.0}},
            "origin_x": 20.0,
            "origin_y": 20.0,
        }
    )
    repo.db.execute(
        "INSERT INTO stroke_fate(canvas_id,seq,fate,entity_id,at) VALUES(?,?,'consumed',?,?)",
        (plus_world, car_stroke["seq"], car_id, int(now["t"] * 1000)),
    )
    repo.insert_entity(
        {
            "id": remote_id,
            "canvas_id": plus_world,
            "sprite_id": sprite_id,
            "archetype": "remote",
            "label": {"ru": "пульт", "en": "remote"},
            "x": 80.0,
            "y": 20.0,
            "vx": 0.0,
            "vy": 0.0,
            "facing": "right",
            "state": "idle",
            "hp": 60.0,
            "params": {"w": 40, "h": 40, "data": {"view": {"bound": car_id}}},
            "bound_to": car_id,
            "origin_x": 80.0,
            "origin_y": 20.0,
        }
    )
    sub_plus = plus_client.post(
        "/api/places", json={"canvasId": plus_world, "title": "Turbo Circuit", "category": "race"}
    )
    assert sub_plus.status_code == 201 and sub_plus.json()["authorPlus"] is True
    plus_place_id = sub_plus.json()["id"]

    # Preview PNG is rendered and served cleanly even with edge-positioned entities.
    preview_resp = client.get(sub_plus.json()["previewUrl"])
    assert preview_resp.status_code == 200 and preview_resp.content[:8] == b"\x89PNG\r\n\x1a\n"

    # Unapproved places do not appear in the public gallery and cannot be played yet.
    assert client.get("/api/places").json()["places"] == []
    assert player_client.post(f"/api/places/{plus_place_id}/play").status_code == 404

    # Non-moderators are blocked; moderators see Plus submissions FIRST in the queue.
    assert free_client.get("/api/moderation/places").status_code == 403
    queue = mod_client.get("/api/moderation/places").json()["places"]
    assert [p["id"] for p in queue] == [plus_place_id, free_place_id]
    assert queue[0]["authorPlus"] is True and queue[1]["authorPlus"] is False

    # Moderator approves both.
    assert (
        mod_client.post(
            f"/api/moderation/places/{plus_place_id}/decision",
            json={"status": "approved", "note": "Great track"},
        ).status_code
        == 200
    )
    assert (
        mod_client.post(
            f"/api/moderation/places/{free_place_id}/decision",
            json={"status": "approved"},
        ).status_code
        == 200
    )

    # Search and likes.
    assert len(client.get("/api/places?q=turbo").json()["places"]) == 1
    like_res = player_client.post(f"/api/places/{plus_place_id}/like").json()
    assert like_res == {"liked": True, "likes": 1}
    top = player_client.get("/api/places?sort=popular").json()["places"]
    assert [p["id"] for p in top] == [plus_place_id, free_place_id] and top[0]["liked"] is True

    # Cloning Free Drift copies only visible strokes (not erased ones).
    cloned_free = plus_client.post(f"/api/places/{free_place_id}/play")
    assert cloned_free.status_code == 201
    chunk_free = plus_client.get(f"/api/canvases/{cloned_free.json()['id']}/chunks/0/0").json()
    assert len(chunk_free["strokes"]) == 1 and chunk_free["strokes"][0]["color"] == visible["color"]

    # Free player clones Turbo Circuit into their 1 downloaded slot; car <-> remote link & view.bound are remapped!
    cloned = player_client.post(f"/api/places/{plus_place_id}/play")
    assert cloned.status_code == 201
    copy_id = cloned.json()["id"]
    assert repo.get_canvas(copy_id)["owner_user_id"] == player_user["id"]
    rows = repo.sim_rows(copy_id)
    assert len(rows) == 2
    by_type = {r["type"]: r for r in rows}
    new_car_id = by_type["vehicle"]["id"]
    assert new_car_id != car_id
    assert "hit_after" not in by_type["vehicle"]["params"].get("data", {})
    assert by_type["remote"]["bound_to"] == new_car_id
    assert by_type["remote"]["params"]["data"]["view"]["bound"] == new_car_id

    # Free player's 1 downloaded slot is occupied: cloning another asks for replacement confirmation first!
    need_confirm = player_client.post(f"/api/places/{free_place_id}/play")
    assert need_confirm.status_code == 409
    assert need_confirm.json()["error"]["code"] == "REPLACE_CONFIRM_REQUIRED"
    assert need_confirm.json()["error"]["details"]["activeTitle"] == "Turbo Circuit"
    # With confirmReplace=True, old active downloaded world is erased and new one opens.
    replaced = player_client.post(f"/api/places/{free_place_id}/play", json={"confirmReplace": True})
    assert replaced.status_code == 201
    new_copy_id = replaced.json()["id"]
    assert player_client.get(f"/api/canvases/{copy_id}").status_code == 404
    assert (
        player_client.put(f"/api/canvases/{new_copy_id}/access", json={"linkRole": "viewer"}).status_code
        == 402
    )
    # Billing sweep does NOT freeze a Free player's single active downloaded world!
    asyncio.run(application.state.billing.sweep())
    assert player_client.get(f"/api/canvases/{new_copy_id}").json()["frozen"] is False


def test_draft_and_monthly_publish_quotas_and_rejection_vs_purge(
    application: FastAPI, client: TestClient
) -> None:
    repo = application.state.repo
    mod_client = browser(application)
    now = {"t": 1_800_000_000.0}
    set_clock(application, now)
    sign_in(application, client, "author@example.org")
    mod_user = sign_in(application, mod_client, "mod2@example.org")
    repo.grant_role(mod_user["id"], "moderator")
    sid = repo.cookie_session(client.cookies["cp_session"])["id"]

    # Free user can hold at most 3 unpublished drafts simultaneously.
    d1 = client.post("/api/places/worlds", json={"title": "D1"}).json()["id"]
    d2 = client.post("/api/places/worlds", json={"title": "D2"}).json()["id"]
    d3 = client.post("/api/places/worlds", json={"title": "D3"}).json()["id"]
    d4 = client.post("/api/places/worlds", json={"title": "D4"})
    assert d4.status_code == 409 and d4.json()["error"]["code"] == "DRAFT_LIMIT"

    # Publishing D1 marks it clean (dirty=0), freeing a draft slot!
    _add_stroke(application, d1, sid)
    p1 = client.post("/api/places", json={"canvasId": d1, "title": "P1", "category": "art"})
    assert p1.status_code == 201
    p1_id = p1.json()["id"]

    d4_ok = client.post("/api/places/worlds", json={"title": "D4"})
    assert d4_ok.status_code == 201

    # Now 3 drafts are dirty (D2, D3, D4): editing clean D1 must be blocked by DRAFT_LIMIT!
    try:
        repo.check_draft_editable(d1, int(now["t"] * 1000), application.state.config.limits["places"])
        assert False, "expected DRAFT_LIMIT"
    except Exception as exc:
        assert getattr(exc, "code", None) == "DRAFT_LIMIT"

    # Rejecting P1 keeps D1 intact with moderationNote visible in /api/places/worlds!
    assert (
        mod_client.post(
            f"/api/moderation/places/{p1_id}/decision",
            json={"status": "rejected", "note": "Please add obstacles"},
        ).status_code
        == 200
    )
    my_worlds = client.get("/api/places/worlds").json()
    d1_meta = next(d for d in my_worlds["drafts"] if d["id"] == d1)
    assert d1_meta["latestPlace"]["status"] == "rejected"
    assert d1_meta["latestPlace"]["moderationNote"] == "Please add obstacles"
    assert d1_meta["dirty"] is True

    # Monthly publish limit for Free is 3: P1 already used 1; publish D2 and D3 -> 4th fails with PUBLISH_LIMIT (429).
    _add_stroke(application, d2, sid)
    _add_stroke(application, d3, sid)
    p2 = client.post("/api/places", json={"canvasId": d2, "title": "P2", "category": "art"})
    p3 = client.post("/api/places", json={"canvasId": d3, "title": "P3", "category": "art"})
    assert p2.status_code == 201 and p3.status_code == 201
    p4 = client.post("/api/places", json={"canvasId": d1, "title": "P4", "category": "art"})
    assert p4.status_code == 429 and p4.json()["error"]["code"] == "PUBLISH_LIMIT"

    # Moderator purge permanently deletes BOTH the place AND the source world!
    assert mod_client.delete(f"/api/moderation/places/{p3.json()['id']}/purge").status_code == 204
    assert client.get(f"/api/canvases/{d3}").status_code == 404
    assert all(p["id"] != p3.json()["id"] for p in mod_client.get("/api/moderation/places").json()["places"])


def test_plus_lapse_freezes_four_of_five_cloned_worlds_and_unfreeze_warns(
    application: FastAPI, client: TestClient
) -> None:
    repo = application.state.repo
    mod_client, fan_client = browser(application), browser(application)
    now = {"t": 1_800_000_000.0}
    set_clock(application, now)
    sign_in(application, client, "maker@example.org")
    mod_user = sign_in(application, mod_client, "mod3@example.org")
    repo.grant_role(mod_user["id"], "moderator")
    fan = sign_in(application, fan_client, "fan@example.org")
    give_plus(application, fan["id"], days=1)

    # Create & approve 1 gallery place, then Plus fan downloads 5 copies over time.
    draft = client.post("/api/places/worlds", json={"title": "Base"}).json()["id"]
    sid = repo.cookie_session(client.cookies["cp_session"])["id"]
    _add_stroke(application, draft, sid)
    place_id = client.post("/api/places", json={"canvasId": draft, "title": "Fun Map", "category": "park"}).json()["id"]
    assert mod_client.post(f"/api/moderation/places/{place_id}/decision", json={"status": "approved"}).status_code == 200

    cloned_ids: list[str] = []
    for i in range(5):
        now["t"] += 10
        res = fan_client.post(f"/api/places/{place_id}/play")
        assert res.status_code == 201
        cloned_ids.append(res.json()["id"])
    # 6th download hits WORLD_LIMIT (5)
    assert fan_client.post(f"/api/places/{place_id}/play").status_code == 409

    # Plus subscription expires (past period + past_due grace) -> sweep freezes 4 older downloaded worlds and keeps ONLY the newest active!
    now["t"] += 5 * 86400
    asyncio.run(application.state.billing.sweep())
    worlds = fan_client.get("/api/places/worlds").json()["cloned"]
    by_id = {w["id"]: w for w in worlds}
    assert by_id[cloned_ids[-1]]["frozen"] is False
    for old_id in cloned_ids[:-1]:
        assert by_id[old_id]["frozen"] is True

    # Activating a frozen world without Plus requires confirmation, then erases the previous active one!
    target = cloned_ids[0]
    warn = fan_client.post(f"/api/places/worlds/{target}/activate")
    assert warn.status_code == 409 and warn.json()["error"]["code"] == "REPLACE_CONFIRM_REQUIRED"
    ok = fan_client.post(f"/api/places/worlds/{target}/activate", json={"confirmReplace": True})
    assert ok.status_code == 200
    assert fan_client.get(f"/api/canvases/{cloned_ids[-1]}").status_code == 404
    assert fan_client.get(f"/api/canvases/{target}").json()["frozen"] is False


def test_five_distinct_reports_trigger_remoderation_at_top_while_staying_playable(
    application: FastAPI, client: TestClient
) -> None:
    repo = application.state.repo
    mod_client, plus_client = browser(application), browser(application)
    now = {"t": 1_800_000_000.0}
    set_clock(application, now)
    sign_in(application, client, "author5@example.org")
    plus_user = sign_in(application, plus_client, "plus5@example.org")
    give_plus(application, plus_user["id"])
    mod_user = sign_in(application, mod_client, "mod5@example.org")
    repo.grant_role(mod_user["id"], "moderator")

    # Approved world by free user
    d1 = client.post("/api/places/worlds", json={"title": "Reported World"}).json()["id"]
    _add_stroke(application, d1, repo.cookie_session(client.cookies["cp_session"])["id"])
    reported_id = client.post("/api/places", json={"canvasId": d1, "title": "Reported World", "category": "battle"}).json()["id"]
    assert mod_client.post(f"/api/moderation/places/{reported_id}/decision", json={"status": "approved"}).status_code == 200

    # Pending world by Plus user
    d2 = plus_client.post("/api/places/worlds", json={"title": "Plus Pending"}).json()["id"]
    _add_stroke(application, d2, repo.cookie_session(plus_client.cookies["cp_session"])["id"])
    plus_pending_id = plus_client.post("/api/places", json={"canvasId": d2, "title": "Plus Pending", "category": "art"}).json()["id"]

    # 5 distinct users submit reports
    for i in range(5):
        reporter = browser(application)
        sign_in(application, reporter, f"rep{i}@example.org")
        assert reporter.post(f"/api/places/{reported_id}/report", json={"reason": f"Reason #{i}"}).status_code == 204

    # World STAYS available in the public gallery!
    public_ids = [p["id"] for p in client.get("/api/places").json()["places"]]
    assert reported_id in public_ids

    # In /api/moderation/places, it jumps to index 0 ABOVE the Plus pending submission with remoderation=True & all 5 reasons!
    queue = mod_client.get("/api/moderation/places").json()["places"]
    assert [p["id"] for p in queue] == [reported_id, plus_pending_id]
    assert queue[0]["remoderation"] is True
    assert queue[0]["reports"] == 5
    assert len(queue[0]["reportReasons"]) == 5


def test_daily_and_manual_world_backups_and_restore(
    application: FastAPI, client: TestClient
) -> None:
    repo = application.state.repo
    now = {"t": 1_800_000_000.0}
    set_clock(application, now)
    application.state.retention.clock = lambda: now["t"]

    free_user = sign_in(application, client, "solo@example.org")
    world = client.post("/api/places/worlds", json={"title": "My Sandbox"}).json()["id"]
    sid = repo.cookie_session(client.cookies["cp_session"])["id"]
    _add_stroke(application, world, sid, [(100.0, 100.0, 0.5), (180.0, 180.0, 0.5)], "#43A047")

    # Free user cannot create manual 30-day snapshots; initial auto-backup waits 30 minutes after creation.
    assert client.post(f"/api/canvases/{world}/backups").status_code == 402
    assert asyncio.run(application.state.retention.run_once())["daily_backups"] == 0
    now["t"] += 30 * 60
    counts = asyncio.run(application.state.retention.run_once())
    assert counts["daily_backups"] == 1
    backups = client.get(f"/api/canvases/{world}/backups").json()
    assert backups["canManual"] is False and len(backups["backups"]) == 1
    daily_id = backups["backups"][0]["id"]
    assert backups["backups"][0]["kind"] == "daily"

    # Upgrade to Plus: manual 30-day backup works, and cross-canvas delete cannot unpin sprites.
    give_plus(application, free_user["id"])
    other_world = client.post("/api/canvases", json={"title": "Other"}).json()["id"]
    manual = client.post(f"/api/canvases/{world}/backups")
    assert manual.status_code == 201 and manual.json()["kind"] == "manual"
    manual_id = manual.json()["id"]
    assert client.delete(f"/api/canvases/{other_world}/backups/{manual_id}").status_code == 404
    assert len(client.get(f"/api/canvases/{world}/backups").json()["backups"]) == 2

    # Add two extra strokes that the user wants to roll back.
    _add_stroke(application, world, sid, [(400.0, 400.0, 0.5), (500.0, 500.0, 0.5)], "#000000")
    _add_stroke(application, world, sid, [(600.0, 600.0, 0.5), (700.0, 700.0, 0.5)], "#FB8C00")
    assert len(client.get(f"/api/canvases/{world}/chunks/0/0").json()["strokes"]) == 3

    # Restoring the daily backup replaces the canvas cleanly with the original 1 stroke (immutable stroke history preserved).
    restored = client.post(f"/api/canvases/{world}/backups/{daily_id}/restore")
    assert restored.status_code == 200
    new_id = restored.json()["id"]
    assert new_id != world
    assert len(client.get(f"/api/canvases/{new_id}/chunks/0/0").json()["strokes"]) == 1
    assert client.get(f"/api/canvases/{world}").status_code == 404


def test_publish_cooldown_and_version_replacement(
    application: FastAPI, client: TestClient
) -> None:
    repo = application.state.repo
    mod_client, fan_client = browser(application), browser(application)
    now = {"t": 1_800_000_000.0}
    set_clock(application, now)
    author = sign_in(application, client, "ver.author@example.org")
    give_plus(application, author["id"])
    mod_user = sign_in(application, mod_client, "ver.mod@example.org")
    repo.grant_role(mod_user["id"], "moderator")
    sign_in(application, fan_client, "ver.fan@example.org")

    draft = client.post("/api/places/worlds", json={"title": "Racing Map"}).json()["id"]
    sid = repo.cookie_session(client.cookies["cp_session"])["id"]
    _add_stroke(application, draft, sid)

    # 1. Submit v1 -> immediate resubmission is blocked by 2-hour cooldown.
    v1 = client.post("/api/places", json={"canvasId": draft, "title": "Racing Map", "category": "race"})
    assert v1.status_code == 201
    v1_id = v1.json()["id"]
    spam = client.post("/api/places", json={"canvasId": draft, "title": "Racing Map", "category": "race"})
    assert spam.status_code == 429 and spam.json()["error"]["code"] == "PUBLISH_COOLDOWN"
    assert spam.json()["error"]["details"]["minutes"] >= 119

    # 2. After cooldown, resubmitting replaces the old pending submission (no duplicates in moderation queue).
    now["t"] += 7201
    _add_stroke(application, draft, sid, [(200.0, 200.0, 0.5), (260.0, 260.0, 0.5)], "#43A047")
    v2 = client.post("/api/places", json={"canvasId": draft, "title": "Racing Map", "category": "race"})
    assert v2.status_code == 201
    v2_id = v2.json()["id"]
    assert v2_id != v1_id
    queue = mod_client.get("/api/moderation/places").json()["places"]
    assert [p["id"] for p in queue] == [v2_id]

    # 3. Moderator approves v2 -> v2 is live in gallery and gets a like.
    assert mod_client.post(f"/api/moderation/places/{v2_id}/decision", json={"status": "approved"}).status_code == 200
    assert fan_client.post(f"/api/places/{v2_id}/like").json() == {"liked": True, "likes": 1}

    # 4. Author edits and submits v3 after cooldown -> v2 STAYS live in the gallery while v3 is pending!
    now["t"] += 7201
    _add_stroke(application, draft, sid, [(300.0, 300.0, 0.5), (360.0, 360.0, 0.5)], "#FB8C00")
    v3 = client.post("/api/places", json={"canvasId": draft, "title": "Racing Map v3", "category": "race"})
    assert v3.status_code == 201
    v3_id = v3.json()["id"]
    gallery_while_pending = client.get("/api/places").json()["places"]
    assert [p["id"] for p in gallery_while_pending] == [v2_id]

    # 5. Moderator approves v3 -> v2 is replaced by v3 in the gallery, carrying over likes!
    assert mod_client.post(f"/api/moderation/places/{v3_id}/decision", json={"status": "approved"}).status_code == 200
    gallery_after = client.get("/api/places").json()["places"]
    assert [p["id"] for p in gallery_after] == [v3_id]
    assert gallery_after[0]["title"] == "Racing Map v3"
    assert gallery_after[0]["likes"] == 1

    # 6. Cyrillic case-insensitive prefix, substring, and trigram fuzzy search all work.
    d_ru = client.post("/api/places/worlds", json={"title": "Гоночки"}).json()["id"]
    _add_stroke(application, d_ru, sid)
    ru_place = client.post("/api/places", json={"canvasId": d_ru, "title": "Гоночки", "category": "race"}).json()["id"]
    assert mod_client.post(f"/api/moderation/places/{ru_place}/decision", json={"status": "approved"}).status_code == 200
    for q in ("Го", "го", "ГОНОЧКИ", "ночк", "гоначки"):
        found = [p["id"] for p in client.get("/api/places", params={"q": q}).json()["places"]]
        assert found == [ru_place], f"Cyrillic/trigram search failed for query={q!r}"
