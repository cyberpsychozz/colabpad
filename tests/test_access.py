"""T20: private worlds and the role matrix, over REST and over the socket."""

import asyncio
from typing import Any
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.accounts import FakeMailbox, browser, give_plus, sign_in
from tests.conftest import payload

LASSO = {"lasso": [[100, 100], [320, 100], [320, 320], [100, 320]]}


def make_world(application: FastAPI, client: TestClient, title: str = "Farm") -> tuple[dict[str, Any], str]:
    host = sign_in(application, client, "host@example.org")
    give_plus(application, host["id"])
    created = client.post("/api/canvases", json={"title": title})
    assert created.status_code == 201 and created.json()["kind"] == "private"
    return host, created.json()["id"]


def test_only_plus_accounts_create_worlds_and_only_five(application: FastAPI, client: TestClient) -> None:
    assert client.post("/api/canvases", json={"title": "x"}).json()["error"]["code"] == "UNAUTHENTICATED"
    host = sign_in(application, client, "host@example.org")
    assert client.post("/api/canvases", json={"title": "x"}).json()["error"]["code"] == "PAYMENT_REQUIRED"
    give_plus(application, host["id"])
    assert client.post("/api/canvases", json={"title": ""}).json()["error"]["field"] == "title"
    ids = [client.post("/api/canvases", json={"title": f"w{n}"}).json()["id"] for n in range(5)]
    over = client.post("/api/canvases", json={"title": "six"})
    assert over.status_code == 409 and over.json()["error"]["details"] == {"limit": 5}
    mine = client.get("/api/canvases").json()
    assert [w["id"] for w in mine["owned"]] == ids and mine["owned"][0]["role"] == "editor"
    assert client.get(f"/api/canvases/{ids[0]}").json()["title"] == "w0"


def test_rest_role_matrix(application: FastAPI, client: TestClient) -> None:
    mailbox = application.state.mailer = FakeMailbox()
    host, world = make_world(application, client)
    guest, stranger = browser(application), browser(application)
    friend = sign_in(application, guest, "friend@example.org")
    sign_in(application, stranger)

    def can(who: TestClient) -> tuple[int, int, int]:
        return (who.get(f"/api/canvases/{world}").status_code,
                who.get(f"/api/canvases/{world}/chunks/0/0").status_code,
                who.post(f"/api/canvases/{world}/alive", json=LASSO).status_code)  # fmt: skip

    # A new world is closed: no link role, no members.
    assert can(stranger) == (403, 403, 403) and can(guest) == (403, 403, 403)
    assert can(client) == (200, 200, 422)  # the owner edits; 422 = nothing inside the lasso

    # Only the owner manages access.
    for who in (guest, stranger):
        assert who.get(f"/api/canvases/{world}/access").status_code == 403
        assert who.put(f"/api/canvases/{world}/access", json={"linkRole": "editor"}).status_code == 403
        assert who.post(f"/api/canvases/{world}/members", json={"email": "x@example.org", "role": "editor"}).status_code == 403
    assert client.put(f"/api/canvases/{world}/access", json={"linkRole": "boss"}).status_code == 400

    # Link role viewer: anyone with the link watches, nobody else edits.
    assert client.put(f"/api/canvases/{world}/access", json={"linkRole": "viewer"}).json()["linkRole"] == "viewer"
    assert can(stranger) == (200, 200, 403)
    assert stranger.get(f"/api/canvases/{world}").json()["role"] == "viewer"

    # A member role above the link role wins; the invitation is mailed in the guest's language.
    invited = client.post(f"/api/canvases/{world}/members", json={"email": "Friend@Example.org", "role": "player"})
    assert invited.status_code == 201 and invited.json() == {
        "userId": friend["id"], "email": "friend@example.org", "role": "player", "mailed": True}
    assert mailbox.messages[-1][0] == "friend@example.org" and f"/p/{world}" in mailbox.messages[-1][2]
    assert guest.get(f"/api/canvases/{world}").json()["role"] == "player"
    assert can(guest) == (200, 200, 403)
    assert guest.get("/api/canvases").json()["shared"][0]["id"] == world
    assert client.post(f"/api/canvases/{world}/members", json={"email": "host@example.org", "role": "player"}).status_code == 400

    # Promote to editor, then a link role above the member role wins too.
    changed = client.patch(f"/api/canvases/{world}/members/{friend['id']}", json={"role": "editor"})
    assert changed.json()["members"] == [{"userId": friend["id"], "email": "friend@example.org", "role": "editor"}]
    assert can(guest) == (200, 200, 422)
    client.patch(f"/api/canvases/{world}/members/{friend['id']}", json={"role": "viewer"})
    client.put(f"/api/canvases/{world}/access", json={"linkRole": "editor"})
    assert can(guest) == (200, 200, 422) and can(stranger) == (200, 200, 422)

    # Removing the member and closing the link shuts the world again.
    assert client.delete(f"/api/canvases/{world}/members/{friend['id']}").status_code == 204
    assert client.delete(f"/api/canvases/{world}/members/{friend['id']}").status_code == 404
    client.put(f"/api/canvases/{world}/access", json={"linkRole": "none"})
    assert can(guest) == (403, 403, 403)

    # Frozen: everyone who could come in watches, the owner included.
    client.put(f"/api/canvases/{world}/access", json={"linkRole": "editor"})
    application.state.repo.set_frozen(world, True)
    assert client.get(f"/api/canvases/{world}").json()["role"] == "viewer"
    assert can(client) == (200, 200, 403) and can(stranger) == (200, 200, 403)


def test_socket_role_matrix(application: FastAPI, client: TestClient) -> None:
    host, world = make_world(application, client)
    realtime, repo = application.state.realtime, application.state.repo
    realtime.sio.emit = AsyncMock()
    realtime.sio.enter_room = AsyncMock()
    realtime.sio.leave_room = AsyncMock()
    realtime.sio.disconnect = AsyncMock()
    guest, visitor = browser(application), browser(application)
    friend = sign_in(application, guest, "friend@example.org")
    sign_in(application, visitor)
    realtime.sessions["guest"] = repo.cookie_session(guest.cookies["cp_session"])["id"]
    realtime.sessions["owner"] = repo.cookie_session(client.cookies["cp_session"])["id"]
    realtime.sessions["visitor"] = repo.cookie_session(visitor.cookies["cp_session"])["id"]
    view = {"canvasId": world, "chunks": [[0, 0]]}
    interact = realtime.acked("entity:interact", realtime.control.interact)
    claim = realtime.acked("control:claim", realtime.control.claim)

    async def code(reply: Any) -> str:
        reply = await reply
        return "ok" if reply.get("ok") else reply["error"]["code"]

    async def allowed(sid: str) -> tuple[str, str, str, str]:
        realtime.stroke_limit.buckets.clear()
        realtime.viewport_limit.buckets.clear()
        realtime.control.interact_limit.buckets.clear()
        return (await code(realtime.viewport(sid, view)),
                await code(interact(sid, {"entityId": "nobody", "action": "pet"})),
                await code(claim(sid, {"controllerId": "nobody"})),
                await code(realtime.add(sid, payload(world))))  # fmt: skip

    async def scenario() -> None:
        # NOT_FOUND / NOT_JOINED below mean "the role check passed".
        assert await allowed("owner") == ("ok", "NOT_FOUND", "NOT_FOUND", "ok")
        assert await allowed("guest") == ("FORBIDDEN_ROLE", "NOT_JOINED", "NOT_JOINED", "NOT_JOINED")
        assert await allowed("anon") == ("UNAUTHENTICATED",) * 4
        repo.set_link_role(world, "viewer")
        assert await allowed("visitor") == ("ok", "FORBIDDEN_ROLE", "FORBIDDEN_ROLE", "FORBIDDEN_ROLE")
        repo.set_member(world, friend["id"], "player", host["id"])
        assert await allowed("guest") == ("ok", "NOT_FOUND", "NOT_FOUND", "FORBIDDEN_ROLE")
        repo.update_member(world, friend["id"], "editor")
        assert await allowed("guest") == ("ok", "NOT_FOUND", "NOT_FOUND", "ok")
        repo.set_frozen(world, True)
        assert await allowed("owner") == ("ok", "FORBIDDEN_ROLE", "FORBIDDEN_ROLE", "FORBIDDEN_ROLE")
        repo.set_frozen(world, False)
        # Losing access drops the sockets that were watching.
        repo.set_link_role(world, "none")
        repo.remove_member(world, friend["id"])
        await realtime.recheck(world)
        dropped = {call.args[0] for call in realtime.sio.disconnect.call_args_list}
        assert dropped == {"guest", "visitor"}

    asyncio.run(scenario())


def test_locale_is_saved_for_the_session_and_the_account(application: FastAPI, client: TestClient) -> None:
    assert client.put("/api/me/locale", json={"locale": "de"}).status_code == 400
    assert client.put("/api/me/locale", json={"locale": "ru"}, headers={"Accept-Language": "en"}).status_code == 204
    assert client.get("/api/me").json()["locale"] == "ru"
    user = sign_in(application, client, "a@example.org")
    assert "Код для входа" in application.state.mailer.messages[-1][1]
    client.put("/api/me/locale", json={"locale": "en"})
    row = application.state.repo.db.execute("SELECT locale FROM app_user WHERE id=?", (user["id"],)).fetchone()
    assert row[0] == "en" and client.get("/api/me").json()["locale"] == "en"


def test_rename_delete_and_leave_private_worlds(application: FastAPI, client: TestClient) -> None:
    _, world = make_world(application, client, title="Old Farm")
    guest, stranger = browser(application), browser(application)
    friend = sign_in(application, guest, "friend@example.org")
    client.post(f"/api/canvases/{world}/members", json={"email": "friend@example.org", "role": "editor"})

    # Rename: owner only, non-empty after strip, never the shared world.
    assert guest.patch(f"/api/canvases/{world}", json={"title": "Hack"}).status_code == 403
    assert client.patch("/api/canvases/world", json={"title": "Mine"}).status_code == 403
    assert client.patch(f"/api/canvases/{world}", json={"title": "   "}).status_code == 400
    renamed = client.patch(f"/api/canvases/{world}", json={"title": "  New Farm  "})
    assert renamed.status_code == 200 and renamed.json()["title"] == "New Farm"
    assert client.get(f"/api/canvases/{world}").json()["title"] == "New Farm"

    # Changing a member's role online triggers realtime.recheck.
    recheck = AsyncMock()
    application.state.realtime.recheck = recheck
    assert client.patch(f"/api/canvases/{world}/members/{friend['id']}", json={"role": "viewer"}).status_code == 200
    recheck.assert_awaited_once_with(world)

    # Leave: unauthenticated 401, owner 403, non-member 404, member 204 + kick.
    assert stranger.delete(f"/api/canvases/{world}/members/me").status_code == 401
    sign_in(application, stranger, "stranger@example.org")
    assert stranger.delete(f"/api/canvases/{world}/members/me").status_code == 404
    assert client.delete(f"/api/canvases/{world}/members/me").status_code == 403
    kick = AsyncMock()
    application.state.realtime.kick = kick
    assert guest.delete(f"/api/canvases/{world}/members/me").status_code == 204
    kick.assert_awaited_once_with(world, friend["id"])
    assert guest.get("/api/canvases").json()["shared"] == []

    # Delete: owner only, never the shared world; frees the slot and drops sockets.
    assert guest.delete(f"/api/canvases/{world}").status_code == 403
    assert client.delete("/api/canvases/world").status_code == 403
    recheck.reset_mock()
    assert client.delete(f"/api/canvases/{world}").status_code == 204
    recheck.assert_awaited_once_with(world)
    assert client.get(f"/api/canvases/{world}").status_code == 404
    assert client.get("/api/canvases").json()["owned"] == []


def test_kick_emits_and_disconnects_member(application: FastAPI, client: TestClient) -> None:
    _, world = make_world(application, client)
    realtime, repo = application.state.realtime, application.state.repo
    realtime.sio.emit = AsyncMock()
    realtime.sio.disconnect = AsyncMock()
    guest = browser(application)
    friend = sign_in(application, guest, "friend@example.org")
    realtime.sessions["guest"] = repo.cookie_session(guest.cookies["cp_session"])["id"]
    realtime.sessions["owner"] = repo.cookie_session(client.cookies["cp_session"])["id"]
    realtime.rooms.viewports["guest"] = (world, set())
    realtime.rooms.viewports["owner"] = (world, set())
    asyncio.run(realtime.kick(world, friend["id"]))
    realtime.sio.emit.assert_awaited_once_with("canvas:kicked", {"canvasId": world}, to="guest")
    realtime.sio.disconnect.assert_awaited_once_with("guest")


def sockets(application: FastAPI, **clients: TestClient) -> Any:
    """Pretend each named client has a socket watching nothing yet; emits are recorded."""
    realtime, repo = application.state.realtime, application.state.repo
    realtime.sio.emit = AsyncMock()
    realtime.sio.disconnect = AsyncMock()
    for sid, who in clients.items():
        realtime.sessions[sid] = repo.cookie_session(who.cookies["cp_session"])["id"]
    return realtime


def test_cursors_name_nobody_and_reach_only_the_same_private_world(application: FastAPI, client: TestClient) -> None:
    host, world = make_world(application, client)
    guest, watcher = browser(application), browser(application)
    sign_in(application, guest, "ivan.petrov@example.org")
    client.post(f"/api/canvases/{world}/members", json={"email": "ivan.petrov@example.org", "role": "player"})
    client.put(f"/api/canvases/{world}/access", json={"linkRole": "viewer"})
    sign_in(application, watcher)
    realtime = sockets(application, owner=client, guest=guest, watcher=watcher, other=watcher)
    for sid in ("owner", "guest", "watcher"):
        realtime.rooms.viewports[sid] = (world, frozenset())
    realtime.rooms.viewports["other"] = ("world", frozenset())

    asyncio.run(realtime.cursor("guest", {"x": 10, "y": 20.5}))
    sent = {call.kwargs["to"]: call.args for call in realtime.sio.emit.await_args_list}
    assert set(sent) == {"owner", "watcher"}  # not back to itself, not to another canvas
    event, data = sent["owner"]
    assert event == "cursor:move"
    assert data == {"id": "guest", "x": 10.0, "y": 20.5, "n": 1, "color": realtime.CURSOR_COLORS[0], "owner": False, "role": "player"}
    assert "ivan" not in str(data) and "example" not in str(data)  # no e-mail, not even its local part

    # Faster than the client's own 50 ms is dropped; the owner gets the next number and is marked.
    realtime.sio.emit.reset_mock()
    asyncio.run(realtime.cursor("guest", {"x": 11, "y": 21}))
    assert realtime.sio.emit.await_count == 0
    asyncio.run(realtime.cursor("owner", {"x": 1, "y": 1}))
    owner = realtime.sio.emit.await_args_list[0].args[1]
    assert (owner["n"], owner["owner"], owner["role"]) == (2, True, "editor")

    # A viewer's pointer and bad coordinates go nowhere; the shared world has no cursors.
    realtime.sio.emit.reset_mock()
    for sid, data in (("watcher", {"x": 1, "y": 1}), ("owner", {"x": float("nan"), "y": 1}), ("owner", {"x": True, "y": 1}), ("other", {"x": 1, "y": 1})):
        realtime.cursor_sent.clear()
        asyncio.run(realtime.cursor(sid, data))
    assert realtime.sio.emit.await_count == 0

    # Leaving tells the others to drop the cursor.
    asyncio.run(realtime.disconnect("guest"))
    assert ("cursor:leave", {"id": "guest"}) in [call.args for call in realtime.sio.emit.await_args_list]


def test_removing_a_member_keeps_what_the_link_gives(application: FastAPI, client: TestClient) -> None:
    _, world = make_world(application, client)
    guest, stranger = browser(application), browser(application)
    friend = sign_in(application, guest, "friend@example.org")
    client.post(f"/api/canvases/{world}/members", json={"email": "friend@example.org", "role": "editor"})
    client.put(f"/api/canvases/{world}/access", json={"linkRole": "player"})
    realtime = sockets(application, guest=guest)
    realtime.rooms.viewports["guest"] = (world, frozenset())

    # The better role wins: a viewer member still plays through a player link.
    client.patch(f"/api/canvases/{world}/members/{friend['id']}", json={"role": "viewer"})
    assert guest.get(f"/api/canvases/{world}").json()["role"] == "player"
    realtime.sio.emit.reset_mock()
    assert client.delete(f"/api/canvases/{world}/members/{friend['id']}").status_code == 204
    realtime.sio.emit.assert_awaited_once_with("canvas:role", {"role": "player"}, to="guest")
    realtime.sio.disconnect.assert_not_awaited()

    # With the link closed, losing access disconnects the socket.
    client.post(f"/api/canvases/{world}/members", json={"email": "friend@example.org", "role": "player"})
    realtime.sio.emit.reset_mock()
    client.put(f"/api/canvases/{world}/access", json={"linkRole": "none"})
    client.delete(f"/api/canvases/{world}/members/{friend['id']}")
    realtime.sio.emit.assert_any_await("canvas:kicked", {"canvasId": world}, to="guest")
    realtime.sio.disconnect.assert_awaited_once_with("guest")
    assert stranger.get(f"/api/canvases/{world}").status_code == 401
