import asyncio
import sqlite3
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.alive.select import select_strokes
from tests.accounts import sign_in
from tests.conftest import payload


def account_session(repo) -> str:
    """A signed-in session: drawing and editing need an account with world access."""
    session = repo.create_session("en")
    user = repo.user_by_email(f"{uuid4()}@example.test")
    repo.db.execute("UPDATE session SET user_id=? WHERE id=?", (user["id"], session["id"]))
    return session["id"]


def test_edits_are_owned_idempotent_and_do_not_override_fates(client, application):
    state = application.state
    realtime, repo = state.realtime, state.repo
    realtime.sio.emit = AsyncMock()
    for who in ("author", "peer"):
        realtime.sessions[who] = account_session(repo)
        realtime.rooms.set_viewport(who, "world", frozenset({(0, 0)}))

    async def scenario():
        ink, other = payload(), payload()
        await realtime.add("author", ink)
        await realtime.add("peer", other)
        edit = {"canvasId": "world", "clientId": str(uuid4()), "hidden": True,
                "strokeIds": [ink["clientId"]], "seqs": [2]}
        hidden = await realtime.edit("author", edit)
        assert [change["seq"] for change in hidden["changes"]] == [1]
        assert repo.static_seqs("world", [1, 2]) == {2}
        area = [(0, 0), (50, 0), (50, 50), (0, 50)]
        selected = select_strokes(repo, repo.get_canvas("world"), area, state.config.limits, 1024)
        assert [stroke["seq"] for stroke in selected] == [2]
        restored = await realtime.edit("author", {**edit, "clientId": str(uuid4()), "hidden": False})
        assert restored["changes"][0]["editId"] > hidden["changes"][0]["editId"]
        assert await realtime.edit("author", edit) == hidden
        assert repo.static_seqs("world", [1, 2]) == {1, 2}
        state.alive.locks.acquire("world", [1], "pending")
        assert not (await realtime.edit("author", {**edit, "clientId": str(uuid4())}))["changes"]
        state.alive.locks.release("pending")
        repo.insert_fates("world", [1], "destroyed")
        assert not (await realtime.edit("author", {**edit, "clientId": str(uuid4())}))["changes"]

    asyncio.run(scenario())
    sign_in(application, client)  # another account: none of this ink is its own
    snapshot = client.get("/api/canvases/world/chunks/0/0?afterSeq=2").json()
    assert snapshot["strokes"] == [] and snapshot["ownSeqs"] == []
    assert snapshot["visibility"][0]["hidden"] is False
    assert snapshot["fates"][0]["fate"] == "destroyed"


def test_visibility_edits_are_append_only(client, application):
    state = application.state
    realtime, repo = state.realtime, state.repo
    realtime.sio.emit = AsyncMock()
    realtime.sessions["author"] = account_session(repo)
    realtime.rooms.set_viewport("author", "world", frozenset({(0, 0)}))

    async def scenario():
        ink = payload()
        await realtime.add("author", ink)
        await realtime.edit("author", {"canvasId": "world", "clientId": str(uuid4()), "hidden": True,
                                       "strokeIds": [ink["clientId"]]})

    asyncio.run(scenario())
    for statement in (
        "UPDATE stroke_edit SET hidden=0",
        "DELETE FROM stroke_edit",
        "UPDATE stroke_visibility SET seq=seq",
        "DELETE FROM stroke_visibility",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            repo.db.execute(statement)
    assert repo.static_seqs("world", [1]) == set()


def test_an_edit_reaches_every_piece_of_the_same_gesture(client, application):
    state = application.state
    realtime, repo = state.realtime, state.repo
    realtime.sio.emit = AsyncMock()
    realtime.sessions["author"] = account_session(repo)
    realtime.rooms.set_viewport("author", "world", frozenset({(0, 0), (1, 0)}))
    gesture = str(uuid4())

    async def scenario():
        # One drag across the chunk border at x=1024 is saved as two pieces; a third
        # stroke from another gesture and an old stroke without a gesture stay apart.
        await realtime.add("author", payload(gestureId=gesture, points=[[1000, 20, 0.5], [1024, 20, 0.5]]))
        await realtime.add("author", payload(gestureId=gesture, points=[[1024, 20, 0.5], [1050, 20, 0.5]]))
        await realtime.add("author", payload(gestureId=str(uuid4())))
        await realtime.add("author", payload())
        erase = {"canvasId": "world", "clientId": str(uuid4()), "hidden": True, "seqs": [2]}
        erased = await realtime.edit("author", erase)
        assert sorted(change["seq"] for change in erased["changes"]) == [1, 2]
        assert erased["skipped"] is False
        assert repo.static_seqs("world", [1, 2, 3, 4]) == {3, 4}
        restored = await realtime.edit("author", {**erase, "clientId": str(uuid4()), "hidden": False})
        assert sorted(change["seq"] for change in restored["changes"]) == [1, 2]
        # A piece that ALIVE holds is left alone and the player is told.
        state.alive.locks.acquire("world", [1], "pending")
        partly = await realtime.edit("author", {**erase, "clientId": str(uuid4())})
        assert [change["seq"] for change in partly["changes"]] == [2]
        assert partly["skipped"] is True

    asyncio.run(scenario())
