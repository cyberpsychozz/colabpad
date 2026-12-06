"""Account access shared by the world API and the realtime gateway."""

from typing import Annotated, Any

from fastapi import Depends, Request

from app.auth.sessions import COOKIE
from app.errors import AppError
from app.repo import Repository


def require_world_access(
    repo: Repository, session: dict[str, Any] | None, now: int
) -> None:
    if not session or not session["user_id"]:
        raise AppError("UNAUTHENTICATED")
    until = repo.world_ban_until(session["user_id"], now)
    if until is not None:
        raise AppError("WORLD_BANNED", details={"until": until})


async def account_session(request: Request) -> dict[str, Any]:
    session = request.app.state.repo.cookie_session(request.cookies.get(COOKIE))
    if not session or not session["user_id"]:
        raise AppError("UNAUTHENTICATED")
    return session


async def world_session(
    request: Request,
    session: Annotated[dict[str, Any], Depends(account_session)],
) -> dict[str, Any]:
    state = request.app.state
    require_world_access(state.repo, session, state.realtime.now_ms())
    return session
