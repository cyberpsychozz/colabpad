import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

from app.alive.select import select_strokes
from tests.conftest import payload


def test_edits_are_owned_idempotent_and_do_not_override_fates(client, application):
    state = application.state
    realtime, repo = state.realtime, state.repo
    realtime.sio.emit = AsyncMock()
    for who in ("author", "peer"):
        realtime.sessions[who] = repo.create_session("en")["id"]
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
    snapshot = client.get("/api/canvases/world/chunks/0/0?afterSeq=2").json()
    assert snapshot["strokes"] == [] and snapshot["ownSeqs"] == []
    assert snapshot["visibility"][0]["hidden"] is False
    assert snapshot["fates"][0]["fate"] == "destroyed"
