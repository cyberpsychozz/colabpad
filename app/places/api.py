"""REST endpoints for community places, bounded gallery worlds and moderation."""

import asyncio
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from nanoid import generate

from app.auth.sessions import ensure_session
from app.errors import AppError
from app.models import (
    CanvasIn,
    ModerationIn,
    PlaceCategory,
    PlaceIn,
    PlayIn,
    ReportIn,
    check_id,
    check_place_id,
)
from app.places.preview import render_place_preview
from app.realtime.ratelimit import SlidingWindow

Session = Annotated[dict[str, Any], Depends(ensure_session)]


def _write_preview(places_dir: Path, filename: str, png_bytes: bytes) -> None:
    places_dir.mkdir(parents=True, exist_ok=True)
    target = (places_dir / filename).resolve()
    if target.parent != places_dir.resolve():
        raise ValueError("Invalid preview path")
    target.write_bytes(png_bytes)


def _delete_preview(places_dir: Path, filename: str | None) -> None:
    if not filename:
        return
    root = places_dir.resolve()
    target = (root / filename).resolve()
    if target.parent == root and target.is_file():
        target.unlink(missing_ok=True)


def places_router(limits: dict[str, Any]) -> APIRouter:
    router = APIRouter(prefix="/api")
    publish_limit = SlidingWindow(limits["publish_rate"])
    clone_limit = SlidingWindow(limits["clone_rate"])
    report_limit = SlidingWindow(limits["report_rate"])
    like_limit = SlidingWindow("60/60")

    def require_signed_in(session: dict[str, Any]) -> str:
        if not session["user_id"]:
            raise AppError("UNAUTHENTICATED")
        return session["user_id"]

    def require_moderator(request: Request, session: dict[str, Any]) -> str:
        user_id = require_signed_in(session)
        if not request.app.state.repo.is_moderator(user_id):
            raise AppError("FORBIDDEN_ROLE")
        return user_id

    # ---- gallery catalog

    @router.get("/places")
    async def list_places(
        request: Request,
        session: Session,
        q: Annotated[str, Query(max_length=60)] = "",
        category: Annotated[PlaceCategory | Literal[""], Query()] = "",
        sort: Annotated[Literal["popular", "new"], Query()] = "popular",
        limit: Annotated[int, Query(ge=1, le=48)] = 24,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, Any]:
        items = request.app.state.repo.list_places(
            query=q.strip(),
            category=category,
            sort=sort,
            limit=limit,
            offset=offset,
            user_id=session["user_id"],
        )
        return {"places": items}

    @router.get("/places/mine")
    async def my_places(request: Request, session: Session) -> dict[str, Any]:
        user_id = require_signed_in(session)
        return {"places": request.app.state.repo.my_places(user_id)}

    # ---- bounded gallery worlds ("My worlds" inside /places)

    @router.get("/places/worlds")
    async def my_place_worlds(request: Request, session: Session) -> dict[str, Any]:
        state = request.app.state
        user_id = require_signed_in(session)
        now = state.billing.now()
        plus = state.repo.plan_of(session, now) == "plus"
        return state.repo.my_place_worlds(user_id, plus, limits, now)

    @router.post("/places/worlds", status_code=201)
    async def create_place_world(
        body: CanvasIn, request: Request, session: Session
    ) -> dict[str, Any]:
        state = request.app.state
        user_id = require_signed_in(session)
        title = body.title.strip()
        if not title:
            raise AppError("VALIDATION_FAILED", "title")
        now = state.billing.now()
        plus = state.repo.plan_of(session, now) == "plus"
        max_unpub = limits["max_unpublished_plus" if plus else "max_unpublished_free"]
        canvas = state.repo.create_place_draft(
            owner_user_id=user_id,
            title=title,
            bounds_w=limits["bounds_w"],
            bounds_h=limits["bounds_h"],
            max_unpublished=max_unpub,
            now=now,
        )
        state.sim.ensure_world(canvas)
        return {"id": canvas["id"], "kind": "private", "placeWorld": True}

    @router.post("/places/worlds/{canvas_id}/activate")
    async def activate_place_world(
        canvas_id: str,
        request: Request,
        session: Session,
        body: PlayIn | None = None,
    ) -> dict[str, Any]:
        state = request.app.state
        user_id = require_signed_in(session)
        check_id(canvas_id)
        now = state.billing.now()
        plus = state.repo.plan_of(session, now) == "plus"
        confirm = bool(body.confirm_replace) if body else False
        canvas, replaced_id = state.repo.activate_cloned_world(
            canvas_id=canvas_id,
            owner_user_id=user_id,
            plus=plus,
            confirm_replace=confirm,
            now=now,
        )
        if replaced_id:
            await state.realtime.recheck(replaced_id)
            state.sim.drop_world(replaced_id)
        state.sim.send({"op": "freeze", "canvas": canvas["id"], "frozen": False})
        await state.realtime.frozen(canvas["id"], False)
        return {"id": canvas["id"], "kind": "private", "placeWorld": True}

    # ---- publishing, liking, reporting & cloning

    @router.post("/places", status_code=201)
    async def publish_place(body: PlaceIn, request: Request, session: Session) -> dict[str, Any]:
        state = request.app.state
        user_id = require_signed_in(session)
        title = body.title.strip()
        if not title:
            raise AppError("VALIDATION_FAILED", "title")
        canvas = state.repo.get_canvas(check_id(body.canvas_id))
        if canvas["kind"] != "private" or canvas["owner_user_id"] != user_id:
            raise AppError("FORBIDDEN_ROLE")
        pw_meta = state.repo.place_world_meta(canvas["id"])
        if pw_meta is None or pw_meta["origin"] != "draft":
            # Only bounded gallery draft worlds can be published to /places (never ordinary private rooms or downloaded copies).
            raise AppError("FORBIDDEN_ROLE")

        now = state.billing.now()
        plus = state.repo.plan_of(session, now) == "plus"
        monthly_limit = limits["monthly_publish_plus" if plus else "monthly_publish_free"]
        cooldown_s = int(limits.get("publish_cooldown_s", 0))
        state.repo.check_publish_cooldown(canvas["id"], cooldown_s, now)
        if state.repo.monthly_publishes_count(user_id, now) >= monthly_limit:
            # Allow replacing an existing pending submission of this same world even at the monthly cap.
            has_pending = state.repo.db.execute(
                "SELECT 1 FROM place WHERE source_canvas_id=? AND status='pending' LIMIT 1",
                (canvas["id"],),
            ).fetchone()
            if not has_pending:
                raise AppError("PUBLISH_LIMIT", details={"limit": monthly_limit})

        snapshot = state.repo.capture_snapshot(
            canvas["id"],
            max_strokes=limits["max_strokes"],
            max_entities=limits["max_entities"],
        )
        if not snapshot["strokes"] and not snapshot["entities"]:
            raise AppError("PLACE_EMPTY")
        if not publish_limit.consume(user_id):
            raise AppError("RATE_LIMITED")

        sprite_ids = [
            ent["sprite_id"] for ent in snapshot["entities"] if ent.get("sprite_id")
        ]
        cutouts: dict[str, str] = {}
        if sprite_ids:
            marks = ",".join("?" for _ in sprite_ids)
            for sid, cutout_path in state.repo.db.execute(
                f"SELECT id, cutout_path FROM sprite WHERE id IN ({marks})", sprite_ids
            ):
                if cutout_path:
                    cutouts[sid] = cutout_path

        preview_name = f"{generate(size=12)}.png"
        png_bytes = await asyncio.to_thread(
            render_place_preview,
            snapshot,
            state.settings.sprites_dir,
            cutouts,
            limits["preview_w"],
            limits["preview_h"],
        )
        try:
            await asyncio.to_thread(_write_preview, state.settings.places_dir, preview_name, png_bytes)
            created, replaced_previews = state.repo.create_place(
                author_user_id=user_id,
                source_canvas_id=canvas["id"],
                title=title,
                category=body.category,
                preview_path=preview_name,
                snapshot=snapshot,
                author_plus=plus,
                monthly_limit=monthly_limit,
                cooldown_s=cooldown_s,
                now=now,
            )
        except BaseException:
            await asyncio.to_thread(_delete_preview, state.settings.places_dir, preview_name)
            raise
        for old_preview in replaced_previews:
            await asyncio.to_thread(_delete_preview, state.settings.places_dir, old_preview)
        return created

    @router.post("/places/{place_id}/like")
    async def like_place(place_id: str, request: Request, session: Session) -> dict[str, Any]:
        user_id = require_signed_in(session)
        check_place_id(place_id)
        if not like_limit.consume(user_id):
            raise AppError("RATE_LIMITED")
        return request.app.state.repo.toggle_place_like(
            place_id, user_id, request.app.state.billing.now()
        )

    @router.post("/places/{place_id}/report", status_code=204)
    async def report_place(
        place_id: str, body: ReportIn, request: Request, session: Session
    ) -> Response:
        user_id = require_signed_in(session)
        reason = body.reason.strip()
        if len(reason) < 3:
            raise AppError("VALIDATION_FAILED", "reason")
        check_place_id(place_id)
        if not report_limit.consume(user_id):
            raise AppError("RATE_LIMITED")
        request.app.state.repo.report_place(
            place_id,
            user_id,
            reason,
            request.app.state.billing.now(),
            remoderation_threshold=limits["remoderation_reports"],
        )
        return Response(status_code=204)

    @router.post("/places/{place_id}/play", status_code=201)
    async def play_place(
        place_id: str,
        request: Request,
        session: Session,
        body: PlayIn | None = None,
    ) -> dict[str, Any]:
        state = request.app.state
        user_id = require_signed_in(session)
        check_place_id(place_id)
        now = state.billing.now()
        plus = state.repo.plan_of(session, now) == "plus"
        max_cloned = limits["max_cloned_plus" if plus else "max_cloned_free"]
        confirm = bool(body.confirm_replace) if body else False
        canvas, replaced_id = state.repo.clone_place_to_user(
            place_id=place_id,
            owner_user_id=user_id,
            plus=plus,
            max_cloned=max_cloned,
            confirm_replace=confirm,
            now=now,
        )
        if not clone_limit.consume(user_id):
            raise AppError("RATE_LIMITED")
        if replaced_id:
            await state.realtime.recheck(replaced_id)
            state.sim.drop_world(replaced_id)
        state.sim.ensure_world(canvas)
        for row in state.repo.sim_rows(canvas["id"]):
            state.sim.add(row)
        return {"id": canvas["id"], "kind": "private", "placeWorld": True}

    @router.delete("/places/{place_id}", status_code=204)
    async def remove_place(place_id: str, request: Request, session: Session) -> Response:
        state = request.app.state
        user_id = require_signed_in(session)
        check_place_id(place_id)
        row = state.repo.db.execute(
            "SELECT author_user_id FROM place WHERE id=?", (place_id,)
        ).fetchone()
        if row is None:
            raise AppError("NOT_FOUND")
        if row["author_user_id"] != user_id and not state.repo.is_moderator(user_id):
            raise AppError("FORBIDDEN_ROLE")
        preview_path = state.repo.delete_place(place_id)
        await asyncio.to_thread(_delete_preview, state.settings.places_dir, preview_path)
        return Response(status_code=204)

    # ---- moderation

    @router.get("/moderation/places")
    async def moderation_list(
        request: Request,
        session: Session,
        mode: Annotated[Literal["pending", "reported"], Query()] = "pending",
    ) -> dict[str, Any]:
        require_moderator(request, session)
        return {"places": request.app.state.repo.moderation_queue(mode)}

    @router.post("/moderation/places/{place_id}/decision")
    async def moderation_decision(
        place_id: str, body: ModerationIn, request: Request, session: Session
    ) -> dict[str, Any]:
        mod_id = require_moderator(request, session)
        state = request.app.state
        updated, replaced_previews = state.repo.moderate_place(
            check_place_id(place_id),
            mod_id,
            body.status,
            body.note.strip(),
            state.billing.now(),
        )
        for old_preview in replaced_previews:
            await asyncio.to_thread(_delete_preview, state.settings.places_dir, old_preview)
        return updated

    @router.delete("/moderation/places/{place_id}/purge", status_code=204)
    async def moderation_purge(
        place_id: str, request: Request, session: Session
    ) -> Response:
        require_moderator(request, session)
        state = request.app.state
        preview_path, dropped_canvas = state.repo.purge_place_and_world(
            check_place_id(place_id), state.billing.now()
        )
        if dropped_canvas:
            await state.realtime.recheck(dropped_canvas)
            state.sim.drop_world(dropped_canvas)
        await asyncio.to_thread(_delete_preview, state.settings.places_dir, preview_path)
        return Response(status_code=204)

    return router
