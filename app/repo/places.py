"""Community places, bounded place worlds, moderator roles, likes, reports and world backups."""

import copy
from datetime import UTC, datetime, timedelta
import json
import sqlite3
from typing import Any
from uuid import uuid4

from nanoid import generate

from app.errors import AppError
from app.repo.canvases import now_ms

_STALE_CLOCK_KEYS = ("mate_after", "shaken_after", "hit_after", "attacker")
_MSK = timedelta(hours=3)


def _month_start_msk_ms(now: int) -> int:
    msk = datetime.fromtimestamp(now / 1000.0, UTC) + _MSK
    start_msk = datetime(msk.year, msk.month, 1, tzinfo=UTC) - _MSK
    return int(start_msk.timestamp() * 1000)


def _allocate_id(db: sqlite3.Connection, table: str) -> str:
    for _ in range(5):
        slug = generate(size=10)
        if db.execute(f"SELECT 1 FROM {table} WHERE id=?", (slug,)).fetchone() is None:
            return slug
    raise RuntimeError(f"Could not allocate {table} ID")


class PlaceRepo:
    db: sqlite3.Connection

    # ---- roles (DB-managed moderators)

    def is_moderator(self, user_id: str | None) -> bool:
        if not user_id:
            return False
        row = self.db.execute(
            "SELECT 1 FROM user_role WHERE user_id=? AND role IN ('moderator','admin')",
            (user_id,),
        ).fetchone()
        return row is not None

    def grant_role(self, user_id: str, role: str = "moderator") -> None:
        self.db.execute(
            "INSERT INTO user_role(user_id, role, created_at) VALUES(?,?,?)"
            " ON CONFLICT(user_id, role) DO NOTHING",
            (user_id, role, now_ms()),
        )

    # ---- bounded place worlds (drafts & cloned gallery copies)

    def place_world_meta(self, canvas_id: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT * FROM place_world WHERE canvas_id=?", (canvas_id,)
        ).fetchone()
        return dict(row) if row else None

    def unpublished_drafts_count(self, user_id: str, exclude_canvas_id: str | None = None) -> int:
        sql = (
            "SELECT count(*) FROM canvas c JOIN place_world pw ON pw.canvas_id = c.id"
            " WHERE c.owner_user_id=? AND c.deleted_at IS NULL AND pw.origin='draft' AND pw.dirty=1"
        )
        args: list[Any] = [user_id]
        if exclude_canvas_id:
            sql += " AND c.id != ?"
            args.append(exclude_canvas_id)
        return int(self.db.execute(sql, args).fetchone()[0])

    def monthly_publishes_count(self, user_id: str, now: int) -> int:
        since = _month_start_msk_ms(now)
        return int(
            self.db.execute(
                "SELECT count(*) FROM place WHERE author_user_id=? AND created_at >= ?",
                (user_id, since),
            ).fetchone()[0]
        )

    def check_draft_editable(self, canvas_id: str, now: int, place_limits: dict[str, Any]) -> None:
        """Enforce max simultaneous unpublished drafts when an unchanged published draft is edited again."""
        meta = self.place_world_meta(canvas_id)
        if not meta or meta["origin"] != "draft" or meta["dirty"]:
            return
        canvas = self.get_canvas(canvas_id)  # type: ignore[attr-defined]
        owner_id = canvas["owner_user_id"]
        if not owner_id:
            return
        plus = self.plan_of({"user_id": owner_id}, now) == "plus"  # type: ignore[attr-defined]
        limit = place_limits["max_unpublished_plus" if plus else "max_unpublished_free"]
        if self.unpublished_drafts_count(owner_id, exclude_canvas_id=canvas_id) >= limit:
            raise AppError("DRAFT_LIMIT", details={"limit": limit})

    def touch_place_world_dirty(self, canvas_id: str, now: int | None = None) -> None:
        self.db.execute(
            "UPDATE place_world SET dirty=1, updated_at=? WHERE canvas_id=?",
            (now if now is not None else now_ms(), canvas_id),
        )

    def create_place_draft(
        self,
        *,
        owner_user_id: str,
        title: str,
        bounds_w: int,
        bounds_h: int,
        max_unpublished: int,
        now: int,
    ) -> dict[str, Any]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.unpublished_drafts_count(owner_user_id) >= max_unpublished:
                raise AppError("DRAFT_LIMIT", details={"limit": max_unpublished})
            canvas_id = _allocate_id(self.db, "canvas")
            self.db.execute(
                "INSERT INTO canvas(id, kind, owner_user_id, title, link_role,"
                " bounds_w, bounds_h, created_at) VALUES(?, 'private', ?, ?, 'none', ?, ?, ?)",
                (canvas_id, owner_user_id, title, bounds_w, bounds_h, now),
            )
            self.db.execute(
                "INSERT INTO place_world(canvas_id, origin, dirty, updated_at)"
                " VALUES(?, 'draft', 1, ?)",
                (canvas_id, now),
            )
            self.db.execute("COMMIT")
            return self.get_canvas(canvas_id)  # type: ignore[attr-defined]
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def my_place_worlds(
        self, user_id: str, plus: bool, place_limits: dict[str, Any], now: int
    ) -> dict[str, Any]:
        rows = self.db.execute(
            "SELECT c.*, pw.origin, pw.source_place_id, pw.dirty, pw.updated_at"
            " FROM canvas c JOIN place_world pw ON pw.canvas_id = c.id"
            " WHERE c.owner_user_id=? AND c.deleted_at IS NULL"
            " ORDER BY pw.updated_at DESC, c.created_at DESC, c.id DESC",
            (user_id,),
        ).fetchall()

        drafts: list[dict[str, Any]] = []
        cloned: list[dict[str, Any]] = []
        for r in rows:
            item: dict[str, Any] = {
                "id": r["id"],
                "title": r["title"] or r["id"],
                "origin": r["origin"],
                "dirty": bool(r["dirty"]),
                "frozen": bool(r["frozen"]),
                "linkRole": r["link_role"],
                "updatedAt": r["updated_at"],
            }
            if r["origin"] == "draft":
                latest = self.db.execute(
                    "SELECT id, status, moderation_note, remoderation, likes_count, plays_count"
                    " FROM place WHERE source_canvas_id=? ORDER BY created_at DESC LIMIT 1",
                    (r["id"],),
                ).fetchone()
                item["latestPlace"] = (
                    {
                        "id": latest["id"],
                        "status": latest["status"],
                        "moderationNote": latest["moderation_note"] or "",
                        "remoderation": bool(latest["remoderation"]),
                        "likes": latest["likes_count"],
                        "plays": latest["plays_count"],
                    }
                    if latest
                    else None
                )
                drafts.append(item)
            else:
                item["sourcePlaceId"] = r["source_place_id"]
                cloned.append(item)

        max_unpub = place_limits["max_unpublished_plus" if plus else "max_unpublished_free"]
        max_pub = place_limits["monthly_publish_plus" if plus else "monthly_publish_free"]
        max_cloned = place_limits["max_cloned_plus" if plus else "max_cloned_free"]
        return {
            "drafts": drafts,
            "cloned": cloned,
            "quotas": {
                "unpublishedUsed": sum(1 for d in drafts if d["dirty"]),
                "unpublishedMax": max_unpub,
                "monthlyPublishesUsed": self.monthly_publishes_count(user_id, now),
                "monthlyPublishesMax": max_pub,
                "clonedMax": max_cloned,
                "plus": plus,
            },
        }

    # ---- world snapshots (shared by places and backups)

    def capture_snapshot(
        self,
        canvas_id: str,
        *,
        max_strokes: int | None = None,
        max_entities: int | None = None,
    ) -> dict[str, Any]:
        canvas = self.get_canvas(canvas_id)  # type: ignore[attr-defined]
        entities_raw = self.db.execute(
            "SELECT * FROM entity WHERE canvas_id=? AND died_at IS NULL ORDER BY born_at, id",
            (canvas_id,),
        ).fetchall()
        if max_entities is not None and len(entities_raw) > max_entities:
            raise AppError("PAYLOAD_TOO_LARGE")

        alive_ids = {row["id"] for row in entities_raw}
        consumed_map: dict[int, str] = {}
        if alive_ids:
            marks = ",".join("?" for _ in alive_ids)
            for seq, entity_id in self.db.execute(
                f"SELECT seq, entity_id FROM stroke_fate WHERE canvas_id=? AND fate='consumed'"
                f" AND entity_id IN ({marks})",
                (canvas_id, *alive_ids),
            ):
                consumed_map[int(seq)] = entity_id

        stroke_rows = self.db.execute(
            "SELECT s.seq, s.color, s.width, s.kind, s.points, s.chunk_x, s.chunk_y,"
            " EXISTS (SELECT 1 FROM stroke_fate f WHERE f.canvas_id=s.canvas_id AND f.seq=s.seq) AS fated,"
            " COALESCE((SELECT e.hidden FROM stroke_edit e WHERE e.id = ("
            "   SELECT MAX(v.edit_id) FROM stroke_visibility v WHERE v.canvas_id=s.canvas_id AND v.seq=s.seq"
            " )), 0) AS hidden"
            " FROM stroke s WHERE s.canvas_id=? ORDER BY s.seq",
            (canvas_id,),
        ).fetchall()

        kept_strokes: list[dict[str, Any]] = []
        seq_remap: dict[int, int] = {}
        for row in stroke_rows:
            old_seq = int(row["seq"])
            is_living_consumed = old_seq in consumed_map
            is_visible_static = not row["fated"] and not row["hidden"]
            if not (is_visible_static or is_living_consumed):
                continue
            new_seq = len(kept_strokes) + 1
            seq_remap[old_seq] = new_seq
            kept_strokes.append(
                {
                    "seq": new_seq,
                    "color": row["color"],
                    "width": row["width"],
                    "kind": row["kind"],
                    "points": json.loads(row["points"]),
                    "cx": row["chunk_x"],
                    "cy": row["chunk_y"],
                    "static": is_visible_static,
                }
            )
        if max_strokes is not None and len(kept_strokes) > max_strokes:
            raise AppError("PAYLOAD_TOO_LARGE")

        entity_seqs: dict[str, list[int]] = {eid: [] for eid in alive_ids}
        for old_seq, eid in consumed_map.items():
            if old_seq in seq_remap:
                entity_seqs[eid].append(seq_remap[old_seq])

        entities: list[dict[str, Any]] = []
        for row in entities_raw:
            entities.append(
                {
                    "id": row["id"],
                    "sprite_id": row["sprite_id"],
                    "archetype": row["archetype"],
                    "label": json.loads(row["label"] or "{}"),
                    "x": row["x"],
                    "y": row["y"],
                    "facing": row["facing"],
                    "state": row["state"],
                    "hp": row["hp"],
                    "hunger": row["hunger"],
                    "thirst": row["thirst"],
                    "energy": row["energy"],
                    "params": json.loads(row["params"] or "{}"),
                    "origin_x": row["origin_x"],
                    "origin_y": row["origin_y"],
                    "parent_id": row["parent_id"],
                    "bound_to": row["bound_to"],
                    "seqs": sorted(entity_seqs.get(row["id"], ())),
                }
            )

        return {
            "bounds": [canvas["bounds_w"], canvas["bounds_h"]],
            "strokes": kept_strokes,
            "entities": entities,
        }

    def _hydrate_snapshot_in_tx(self, canvas_id: str, snapshot: dict[str, Any], now: int) -> None:
        strokes = snapshot.get("strokes") or []
        entities = snapshot.get("entities") or []
        for idx, st in enumerate(strokes, start=1):
            self.db.execute(
                "INSERT INTO stroke(canvas_id,seq,client_id,session_id,gesture_id,color,width,kind,points,"
                "chunk_x,chunk_y,created_at) VALUES(?,?,?,?,NULL,?,?,?,?,?,?,?)",
                (
                    canvas_id,
                    idx,
                    str(uuid4()),
                    None,
                    st["color"],
                    st["width"],
                    st.get("kind", "ink"),
                    json.dumps(st["points"], separators=(",", ":")),
                    st["cx"],
                    st["cy"],
                    now,
                ),
            )
        self.db.execute("UPDATE canvas SET stroke_count=? WHERE id=?", (len(strokes), canvas_id))

        id_map = {ent["id"]: str(uuid4()) for ent in entities}
        for ent in entities:
            new_id = id_map[ent["id"]]
            bound = id_map.get(ent["bound_to"]) if ent.get("bound_to") else None
            parent = id_map.get(ent["parent_id"]) if ent.get("parent_id") else None
            params = copy.deepcopy(ent.get("params") or {})
            data = params.get("data")
            if isinstance(data, dict):
                for key in _STALE_CLOCK_KEYS:
                    data.pop(key, None)
                if "host" in data:
                    data["host"] = id_map.get(data["host"])
                if "burning" in data:
                    data["burning"] = id_map.get(data["burning"])
                    if data["burning"] is None and isinstance(data.get("view"), dict):
                        data["view"].pop("burning", None)
                if ent.get("parent_id") and parent is None and isinstance(data.get("view"), dict):
                    data["view"].pop("scale", None)
                if ent["archetype"] == "remote" or (
                    isinstance(data.get("view"), dict) and "bound" in data["view"]
                ):
                    data.setdefault("view", {})["bound"] = bound

            sprite_id = ent.get("sprite_id")
            if sprite_id and not self.db.execute(
                "SELECT 1 FROM sprite WHERE id=? AND sheet_path IS NOT NULL", (sprite_id,)
            ).fetchone():
                sprite_id = None
            self.db.execute(
                "INSERT INTO entity(id,canvas_id,sprite_id,archetype,label,x,y,vx,vy,facing,state,"
                "hp,hunger,thirst,energy,params,origin_x,origin_y,parent_id,bound_to,born_at)"
                " VALUES(?,?,?,?,?,?,?,0,0,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    new_id,
                    canvas_id,
                    sprite_id,
                    ent["archetype"],
                    json.dumps(ent.get("label") or {}, ensure_ascii=False),
                    ent["x"],
                    ent["y"],
                    ent.get("facing") or "right",
                    ent.get("state") or "idle",
                    ent.get("hp"),
                    ent.get("hunger"),
                    ent.get("thirst"),
                    ent.get("energy"),
                    json.dumps(params, ensure_ascii=False),
                    ent.get("origin_x"),
                    ent.get("origin_y"),
                    parent,
                    bound,
                    now,
                ),
            )
            for seq in ent.get("seqs") or ():
                if 1 <= int(seq) <= len(strokes):
                    self.db.execute(
                        "INSERT INTO stroke_fate(canvas_id,seq,fate,entity_id,at) VALUES(?,?,'consumed',?,?)",
                        (canvas_id, int(seq), new_id, now),
                    )

    def _register_sprites_in_tx(self, ref_kind: str, ref_id: str, snapshot: dict[str, Any]) -> None:
        sprite_ids = {ent["sprite_id"] for ent in snapshot.get("entities") or () if ent.get("sprite_id")}
        for sid in sprite_ids:
            if self.db.execute(
                "SELECT 1 FROM sprite WHERE id=? AND sheet_path IS NOT NULL", (sid,)
            ).fetchone():
                self.db.execute(
                    "INSERT INTO snapshot_sprite(sprite_id,ref_kind,ref_id) VALUES(?,?,?)"
                    " ON CONFLICT DO NOTHING",
                    (sid, ref_kind, ref_id),
                )

    def _soft_delete_canvas_in_tx(self, canvas_id: str, now: int) -> None:
        self.db.execute(
            "UPDATE canvas SET deleted_at=?, link_role='none' WHERE id=? AND deleted_at IS NULL",
            (now, canvas_id),
        )
        self.db.execute("DELETE FROM canvas_member WHERE canvas_id=?", (canvas_id,))
        self.db.execute("DELETE FROM place_world WHERE canvas_id=?", (canvas_id,))
        self.db.execute(
            "UPDATE entity SET died_at=?, state='dead' WHERE canvas_id=? AND died_at IS NULL",
            (now, canvas_id),
        )

    # ---- places

    @staticmethod
    def _place_wire(row: sqlite3.Row, user_id: str | None = None, liked: bool = False) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "category": row["category"],
            "previewUrl": f"/places-media/{row['preview_path']}" if row["preview_path"] else None,
            "authorPlus": bool(row["author_plus"]),
            "status": row["status"],
            "remoderation": bool(row["remoderation"]),
            "moderationNote": row["moderation_note"] or "",
            "likes": row["likes_count"],
            "plays": row["plays_count"],
            "reports": row["reports_count"],
            "liked": liked,
            "mine": bool(user_id and row["author_user_id"] == user_id),
            "createdAt": row["created_at"],
        }

    def check_publish_cooldown(self, source_canvas_id: str, cooldown_s: int, now: int) -> None:
        if cooldown_s <= 0:
            return
        row = self.db.execute(
            "SELECT status, created_at FROM place WHERE source_canvas_id=?"
            " ORDER BY created_at DESC LIMIT 1",
            (source_canvas_id,),
        ).fetchone()
        if row is None or row["status"] == "rejected":
            return
        rem_ms = cooldown_s * 1000 - (now - int(row["created_at"]))
        if rem_ms > 0:
            minutes = max(1, (rem_ms + 59_999) // 60_000)
            raise AppError("PUBLISH_COOLDOWN", details={"minutes": minutes})

    def create_place(
        self,
        *,
        author_user_id: str,
        source_canvas_id: str,
        title: str,
        category: str,
        preview_path: str | None,
        snapshot: dict[str, Any],
        author_plus: bool,
        monthly_limit: int,
        cooldown_s: int = 0,
        now: int,
    ) -> tuple[dict[str, Any], list[str]]:
        self.db.execute("BEGIN IMMEDIATE")
        replaced_previews: list[str] = []
        try:
            self.check_publish_cooldown(source_canvas_id, cooldown_s, now)
            # Replace any prior pending/rejected submissions for this same world;
            # keep any existing approved version live in the gallery until the new one is approved.
            stale_rows = self.db.execute(
                "SELECT id, preview_path FROM place"
                " WHERE source_canvas_id=? AND status IN ('pending', 'rejected')",
                (source_canvas_id,),
            ).fetchall()
            for stale in stale_rows:
                if stale["preview_path"]:
                    replaced_previews.append(stale["preview_path"])
                self.db.execute(
                    "DELETE FROM snapshot_sprite WHERE ref_kind='place' AND ref_id=?",
                    (stale["id"],),
                )
                self.db.execute("DELETE FROM place WHERE id=?", (stale["id"],))

            if self.monthly_publishes_count(author_user_id, now) >= monthly_limit:
                raise AppError("PUBLISH_LIMIT", details={"limit": monthly_limit})
            place_id = _allocate_id(self.db, "place")
            self.db.execute(
                "INSERT INTO place(id,author_user_id,source_canvas_id,title,category,preview_path,"
                "snapshot,author_plus,status,remoderation,created_at) VALUES(?,?,?,?,?,?,?,?,'pending',0,?)",
                (
                    place_id,
                    author_user_id,
                    source_canvas_id,
                    title,
                    category,
                    preview_path,
                    json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")),
                    int(author_plus),
                    now,
                ),
            )
            self.db.execute(
                "UPDATE place_world SET dirty=0, updated_at=? WHERE canvas_id=?",
                (now, source_canvas_id),
            )
            self._register_sprites_in_tx("place", place_id, snapshot)
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise
        return self.get_place(place_id, author_user_id), replaced_previews

    def get_place(self, place_id: str, user_id: str | None = None) -> dict[str, Any]:
        row = self.db.execute("SELECT * FROM place WHERE id=?", (place_id,)).fetchone()
        if row is None:
            raise AppError("NOT_FOUND")
        liked = bool(
            user_id
            and self.db.execute(
                "SELECT 1 FROM place_like WHERE place_id=? AND user_id=?", (place_id, user_id)
            ).fetchone()
        )
        return self._place_wire(row, user_id, liked)

    @staticmethod
    def _trigrams(text: str) -> set[str]:
        padded = f" {text} "
        return {padded[i : i + 3] for i in range(max(0, len(padded) - 2))}

    @classmethod
    def _search_score(cls, title: str, query: str) -> float:
        t_norm = title.casefold()
        q_norm = query.strip().casefold()
        if not q_norm:
            return 1.0
        if t_norm.startswith(q_norm):
            return 3.0
        if q_norm in t_norm:
            return 2.0
        if len(q_norm) < 3:
            return 0.0
        q_tri = cls._trigrams(q_norm)
        t_tri = cls._trigrams(t_norm)
        if not q_tri or not t_tri:
            return 0.0
        overlap = len(q_tri & t_tri) / len(q_tri)
        return overlap if overlap >= 0.45 else 0.0

    def list_places(
        self,
        *,
        query: str = "",
        category: str = "",
        sort: str = "popular",
        limit: int = 24,
        offset: int = 0,
        user_id: str | None = None,
    ) -> list[dict[str, Any]]:
        # Note: approved places stay accessible even while remoderation=1 (>=5 reports)!
        where = ["status='approved'"]
        args: list[Any] = []
        if category:
            where.append("category=?")
            args.append(category)
        order = "likes_count DESC, created_at DESC" if sort == "popular" else "created_at DESC"
        q_clean = query.strip()
        if q_clean:
            all_rows = self.db.execute(
                f"SELECT * FROM place WHERE {' AND '.join(where)} ORDER BY {order}",
                args,
            ).fetchall()
            scored = []
            for idx, r in enumerate(all_rows):
                score = self._search_score(r["title"], q_clean)
                if score > 0:
                    scored.append((score, -idx, r))
            scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
            rows = [item[2] for item in scored[offset : offset + limit]]
        else:
            rows = self.db.execute(
                f"SELECT * FROM place WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ).fetchall()
        liked_ids: set[str] = set()
        if user_id and rows:
            marks = ",".join("?" for _ in rows)
            liked_ids = {
                r[0]
                for r in self.db.execute(
                    f"SELECT place_id FROM place_like WHERE user_id=? AND place_id IN ({marks})",
                    (user_id, *(r["id"] for r in rows)),
                )
            }
        return [self._place_wire(r, user_id, r["id"] in liked_ids) for r in rows]

    def my_places(self, user_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM place WHERE author_user_id=? ORDER BY created_at DESC LIMIT 50",
            (user_id,),
        ).fetchall()
        liked_ids: set[str] = set()
        if rows:
            marks = ",".join("?" for _ in rows)
            liked_ids = {
                r[0]
                for r in self.db.execute(
                    f"SELECT place_id FROM place_like WHERE user_id=? AND place_id IN ({marks})",
                    (user_id, *(r["id"] for r in rows)),
                )
            }
        return [self._place_wire(r, user_id, r["id"] in liked_ids) for r in rows]

    def toggle_place_like(self, place_id: str, user_id: str, now: int) -> dict[str, Any]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute("SELECT status FROM place WHERE id=?", (place_id,)).fetchone()
            if row is None or row["status"] != "approved":
                raise AppError("NOT_FOUND")
            deleted = self.db.execute(
                "DELETE FROM place_like WHERE place_id=? AND user_id=?", (place_id, user_id)
            ).rowcount
            if deleted:
                self.db.execute(
                    "UPDATE place SET likes_count=MAX(0, likes_count-1) WHERE id=?", (place_id,)
                )
                liked = False
            else:
                self.db.execute(
                    "INSERT INTO place_like(place_id,user_id,created_at) VALUES(?,?,?)",
                    (place_id, user_id, now),
                )
                self.db.execute(
                    "UPDATE place SET likes_count=likes_count+1 WHERE id=?", (place_id,)
                )
                liked = True
            likes = self.db.execute("SELECT likes_count FROM place WHERE id=?", (place_id,)).fetchone()[0]
            self.db.execute("COMMIT")
            return {"liked": liked, "likes": likes}
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def report_place(
        self, place_id: str, user_id: str, reason: str, now: int, remoderation_threshold: int = 5
    ) -> None:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute("SELECT status FROM place WHERE id=?", (place_id,)).fetchone()
            if row is None or row["status"] != "approved":
                raise AppError("NOT_FOUND")
            self.db.execute(
                "INSERT INTO place_report(place_id,user_id,reason,created_at) VALUES(?,?,?,?)"
                " ON CONFLICT(place_id,user_id) DO UPDATE SET reason=excluded.reason, created_at=excluded.created_at",
                (place_id, user_id, reason, now),
            )
            reports_count = int(
                self.db.execute(
                    "SELECT count(*) FROM place_report WHERE place_id=?", (place_id,)
                ).fetchone()[0]
            )
            remoderation = 1 if reports_count >= remoderation_threshold else 0
            self.db.execute(
                "UPDATE place SET reports_count=?, remoderation=MAX(remoderation, ?) WHERE id=?",
                (reports_count, remoderation, place_id),
            )
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def delete_place(self, place_id: str) -> str | None:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute("SELECT preview_path FROM place WHERE id=?", (place_id,)).fetchone()
            if row is None:
                raise AppError("NOT_FOUND")
            self.db.execute(
                "DELETE FROM snapshot_sprite WHERE ref_kind='place' AND ref_id=?", (place_id,)
            )
            self.db.execute("DELETE FROM place WHERE id=?", (place_id,))
            self.db.execute("COMMIT")
            return row["preview_path"]
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def purge_place_and_world(self, place_id: str, now: int) -> tuple[str | None, str | None]:
        """Moderator hard-delete: deletes the place entry AND soft-deletes the offending source world."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute(
                "SELECT preview_path, source_canvas_id FROM place WHERE id=?", (place_id,)
            ).fetchone()
            if row is None:
                raise AppError("NOT_FOUND")
            source_id = row["source_canvas_id"]
            self.db.execute(
                "DELETE FROM snapshot_sprite WHERE ref_kind='place' AND ref_id=?", (place_id,)
            )
            self.db.execute("DELETE FROM place WHERE id=?", (place_id,))
            dropped_canvas: str | None = None
            if source_id:
                exists = self.db.execute(
                    "SELECT 1 FROM canvas WHERE id=? AND deleted_at IS NULL", (source_id,)
                ).fetchone()
                if exists:
                    self._soft_delete_canvas_in_tx(source_id, now)
                    dropped_canvas = source_id
            self.db.execute("COMMIT")
            return row["preview_path"], dropped_canvas
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def clone_place_to_user(
        self,
        *,
        place_id: str,
        owner_user_id: str,
        plus: bool,
        max_cloned: int,
        confirm_replace: bool,
        now: int,
    ) -> tuple[dict[str, Any], str | None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute("SELECT * FROM place WHERE id=?", (place_id,)).fetchone()
            if row is None or row["status"] != "approved":
                raise AppError("NOT_FOUND")
            cloned_rows = self.db.execute(
                "SELECT c.id, c.title, c.frozen FROM canvas c"
                " JOIN place_world pw ON pw.canvas_id = c.id"
                " WHERE c.owner_user_id=? AND c.deleted_at IS NULL AND pw.origin='cloned'"
                " ORDER BY pw.updated_at DESC, c.created_at DESC, c.id DESC",
                (owner_user_id,),
            ).fetchall()

            replaced_id: str | None = None
            if plus:
                if len(cloned_rows) >= max_cloned:
                    raise AppError("WORLD_LIMIT", details={"limit": max_cloned})
            else:
                active = next((r for r in cloned_rows if not r["frozen"]), None)
                if active is not None:
                    if not confirm_replace:
                        raise AppError(
                            "REPLACE_CONFIRM_REQUIRED",
                            details={
                                "activeId": active["id"],
                                "activeTitle": active["title"] or active["id"],
                            },
                        )
                    self._soft_delete_canvas_in_tx(active["id"], now)
                    replaced_id = active["id"]

            snapshot = json.loads(row["snapshot"])
            bounds_w, bounds_h = snapshot["bounds"]
            canvas_id = _allocate_id(self.db, "canvas")
            self.db.execute(
                "INSERT INTO canvas(id, kind, owner_user_id, title, link_role, frozen,"
                " bounds_w, bounds_h, created_at) VALUES(?, 'private', ?, ?, 'none', 0, ?, ?, ?)",
                (canvas_id, owner_user_id, row["title"], bounds_w, bounds_h, now),
            )
            self.db.execute(
                "INSERT INTO place_world(canvas_id, origin, source_place_id, dirty, updated_at)"
                " VALUES(?, 'cloned', ?, 0, ?)",
                (canvas_id, place_id, now),
            )
            self._hydrate_snapshot_in_tx(canvas_id, snapshot, now)
            self.db.execute("UPDATE place SET plays_count=plays_count+1 WHERE id=?", (place_id,))
            self.db.execute("COMMIT")
            return self.get_canvas(canvas_id), replaced_id  # type: ignore[attr-defined]
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def activate_cloned_world(
        self,
        *,
        canvas_id: str,
        owner_user_id: str,
        plus: bool,
        confirm_replace: bool,
        now: int,
    ) -> tuple[dict[str, Any], str | None]:
        """Open a frozen downloaded world: without Plus, replaces the current active downloaded world after confirmation."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            target = self.db.execute(
                "SELECT c.*, pw.origin FROM canvas c JOIN place_world pw ON pw.canvas_id = c.id"
                " WHERE c.id=? AND c.deleted_at IS NULL",
                (canvas_id,),
            ).fetchone()
            if target is None or target["origin"] != "cloned":
                raise AppError("NOT_FOUND")
            if target["owner_user_id"] != owner_user_id:
                raise AppError("FORBIDDEN_ROLE")

            replaced_id: str | None = None
            if not plus and target["frozen"]:
                active = self.db.execute(
                    "SELECT c.id, c.title FROM canvas c JOIN place_world pw ON pw.canvas_id = c.id"
                    " WHERE c.owner_user_id=? AND c.deleted_at IS NULL AND pw.origin='cloned'"
                    " AND c.frozen=0 AND c.id != ?"
                    " ORDER BY pw.updated_at DESC, c.created_at DESC LIMIT 1",
                    (owner_user_id, canvas_id),
                ).fetchone()
                if active is not None:
                    if not confirm_replace:
                        raise AppError(
                            "REPLACE_CONFIRM_REQUIRED",
                            details={
                                "activeId": active["id"],
                                "activeTitle": active["title"] or active["id"],
                            },
                        )
                    self._soft_delete_canvas_in_tx(active["id"], now)
                    replaced_id = active["id"]

            self.db.execute("UPDATE canvas SET frozen=0 WHERE id=?", (canvas_id,))
            self.db.execute("UPDATE place_world SET updated_at=? WHERE canvas_id=?", (now, canvas_id))
            self.db.execute("COMMIT")
            return self.get_canvas(canvas_id), replaced_id  # type: ignore[attr-defined]
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    # ---- moderation queue

    def moderation_queue(self, mode: str = "pending") -> list[dict[str, Any]]:
        if mode == "reported":
            rows = self.db.execute(
                "SELECT * FROM place WHERE status='approved' AND reports_count > 0"
                " ORDER BY remoderation DESC, reports_count DESC, created_at DESC LIMIT 100"
            ).fetchall()
        else:
            # Unified queue: remoderation (>=5 reports) at the VERY TOP, then Plus, then FIFO!
            rows = self.db.execute(
                "SELECT * FROM place WHERE status='pending' OR remoderation=1"
                " ORDER BY remoderation DESC, reports_count DESC, author_plus DESC, created_at ASC LIMIT 100"
            ).fetchall()
        items: list[dict[str, Any]] = []
        for r in rows:
            snap = json.loads(r["snapshot"])
            reasons = [
                rep["reason"]
                for rep in self.db.execute(
                    "SELECT reason FROM place_report WHERE place_id=? ORDER BY created_at DESC",
                    (r["id"],),
                )
            ]
            wire = self._place_wire(r)
            wire["strokeCount"] = len(snap.get("strokes") or ())
            wire["entityCount"] = len(snap.get("entities") or ())
            wire["reportReasons"] = reasons
            items.append(wire)
        return items

    def moderate_place(
        self, place_id: str, moderator_user_id: str, status: str, note: str, now: int
    ) -> tuple[dict[str, Any], list[str]]:
        self.db.execute("BEGIN IMMEDIATE")
        replaced_previews: list[str] = []
        try:
            row = self.db.execute(
                "SELECT source_canvas_id FROM place WHERE id=?", (place_id,)
            ).fetchone()
            if row is None:
                raise AppError("NOT_FOUND")
            if status == "approved":
                self.db.execute("DELETE FROM place_report WHERE place_id=?", (place_id,))
                # If an older approved version of this same world exists in the gallery,
                # carry over its likes/plays and replace it with this newly approved version.
                extra_plays = 0
                if row["source_canvas_id"]:
                    old_approved = self.db.execute(
                        "SELECT id, preview_path, plays_count FROM place"
                        " WHERE source_canvas_id=? AND status='approved' AND id != ?",
                        (row["source_canvas_id"], place_id),
                    ).fetchall()
                    for old in old_approved:
                        extra_plays += int(old["plays_count"] or 0)
                        if old["preview_path"]:
                            replaced_previews.append(old["preview_path"])
                        self.db.execute(
                            "INSERT OR IGNORE INTO place_like(place_id, user_id, created_at)"
                            " SELECT ?, user_id, created_at FROM place_like WHERE place_id=?",
                            (place_id, old["id"]),
                        )
                        self.db.execute(
                            "DELETE FROM snapshot_sprite WHERE ref_kind='place' AND ref_id=?",
                            (old["id"],),
                        )
                        self.db.execute("DELETE FROM place WHERE id=?", (old["id"],))
                likes_count = int(
                    self.db.execute(
                        "SELECT count(*) FROM place_like WHERE place_id=?", (place_id,)
                    ).fetchone()[0]
                )
                self.db.execute(
                    "UPDATE place SET status='approved', remoderation=0, moderation_note=?,"
                    " moderated_by=?, moderated_at=?, reports_count=0,"
                    " likes_count=?, plays_count=plays_count+? WHERE id=?",
                    (note, moderator_user_id, now, likes_count, extra_plays, place_id),
                )
            else:
                self.db.execute(
                    "UPDATE place SET status='rejected', remoderation=0, moderation_note=?,"
                    " moderated_by=?, moderated_at=? WHERE id=?",
                    (note, moderator_user_id, now, place_id),
                )
                if row["source_canvas_id"]:
                    self.db.execute(
                        "UPDATE place_world SET dirty=1, updated_at=? WHERE canvas_id=?",
                        (now, row["source_canvas_id"]),
                    )
            self.db.execute("COMMIT")
            return self.get_place(place_id), replaced_previews
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    # ---- backups (daily automatic & 30-day manual)

    @staticmethod
    def _backup_wire(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "kind": row["kind"],
            "strokeCount": row["stroke_count"],
            "entityCount": row["entity_count"],
            "createdAt": row["created_at"],
            "expiresAt": row["expires_at"],
        }

    def list_backups(self, canvas_id: str, now: int) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM canvas_backup WHERE canvas_id=? AND expires_at > ? ORDER BY created_at DESC",
            (canvas_id, now),
        ).fetchall()
        return [self._backup_wire(r) for r in rows]

    def create_backup(
        self,
        *,
        canvas_id: str,
        owner_user_id: str,
        kind: str,
        snapshot: dict[str, Any],
        now: int,
        ttl_ms: int,
        max_manual: int | None = None,
    ) -> dict[str, Any]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if kind == "manual" and max_manual is not None:
                count = self.db.execute(
                    "SELECT count(*) FROM canvas_backup WHERE canvas_id=? AND kind='manual' AND expires_at > ?",
                    (canvas_id, now),
                ).fetchone()[0]
                if count >= max_manual:
                    raise AppError("WORLD_LIMIT", details={"limit": max_manual})
            if kind == "daily":
                stale_ids = [
                    r[0]
                    for r in self.db.execute(
                        "SELECT id FROM canvas_backup WHERE canvas_id=? AND kind='daily'"
                        " ORDER BY created_at DESC LIMIT -1 OFFSET 1",
                        (canvas_id,),
                    )
                ]
                for old_id in stale_ids:
                    self.db.execute(
                        "DELETE FROM snapshot_sprite WHERE ref_kind='backup' AND ref_id=?", (old_id,)
                    )
                    self.db.execute("DELETE FROM canvas_backup WHERE id=?", (old_id,))
            backup_id = _allocate_id(self.db, "canvas_backup")
            stroke_count = len(snapshot.get("strokes") or ())
            entity_count = len(snapshot.get("entities") or ())
            expires_at = now + ttl_ms
            self.db.execute(
                "INSERT INTO canvas_backup(id,canvas_id,owner_user_id,kind,snapshot,stroke_count,"
                "entity_count,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    backup_id,
                    canvas_id,
                    owner_user_id,
                    kind,
                    json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")),
                    stroke_count,
                    entity_count,
                    now,
                    expires_at,
                ),
            )
            self._register_sprites_in_tx("backup", backup_id, snapshot)
            row = self.db.execute("SELECT * FROM canvas_backup WHERE id=?", (backup_id,)).fetchone()
            self.db.execute("COMMIT")
            return self._backup_wire(row)
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def delete_backup(self, canvas_id: str, backup_id: str) -> bool:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            removed = bool(
                self.db.execute(
                    "DELETE FROM canvas_backup WHERE id=? AND canvas_id=?", (backup_id, canvas_id)
                ).rowcount
            )
            if removed:
                self.db.execute(
                    "DELETE FROM snapshot_sprite WHERE ref_kind='backup' AND ref_id=?", (backup_id,)
                )
            self.db.execute("COMMIT")
            return removed
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def restore_backup(self, canvas_id: str, backup_id: str, now: int) -> dict[str, Any]:
        """Restore a backup into a fresh replacement canvas so immutable stroke triggers stay intact."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            old_canvas = self.get_canvas(canvas_id)  # type: ignore[attr-defined]
            backup = self.db.execute(
                "SELECT * FROM canvas_backup WHERE id=? AND canvas_id=? AND expires_at > ?",
                (backup_id, canvas_id, now),
            ).fetchone()
            if backup is None:
                raise AppError("NOT_FOUND")
            pw_meta = self.place_world_meta(canvas_id)
            snapshot = json.loads(backup["snapshot"])
            bounds_w, bounds_h = snapshot["bounds"]
            new_id = _allocate_id(self.db, "canvas")
            self.db.execute(
                "INSERT INTO canvas(id, kind, owner_user_id, title, link_role, frozen,"
                " bounds_w, bounds_h, created_at) VALUES(?, 'private', ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_id,
                    old_canvas["owner_user_id"],
                    old_canvas["title"],
                    old_canvas["link_role"],
                    old_canvas["frozen"],
                    bounds_w,
                    bounds_h,
                    now,
                ),
            )
            if pw_meta is not None:
                self.db.execute(
                    "INSERT INTO place_world(canvas_id, origin, source_place_id, dirty, updated_at)"
                    " VALUES(?, ?, ?, 1, ?)",
                    (new_id, pw_meta["origin"], pw_meta["source_place_id"], now),
                )
            self.db.execute(
                "INSERT INTO canvas_member(canvas_id,user_id,role,invited_by,created_at)"
                " SELECT ?,user_id,role,invited_by,created_at FROM canvas_member WHERE canvas_id=?",
                (new_id, canvas_id),
            )
            self.db.execute(
                "UPDATE canvas_backup SET canvas_id=? WHERE canvas_id=?", (new_id, canvas_id)
            )
            self.db.execute(
                "UPDATE place SET source_canvas_id=? WHERE source_canvas_id=?", (new_id, canvas_id)
            )
            self._hydrate_snapshot_in_tx(new_id, snapshot, now)
            self._soft_delete_canvas_in_tx(canvas_id, now)
            self.db.execute("COMMIT")
            return self.get_canvas(new_id)  # type: ignore[attr-defined]
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def ensure_daily_backups(
        self, now: int, ttl_ms: int, initial_delay_ms: int = 30 * 60_000
    ) -> int:
        """Take a first backup 30 min after world creation, then every 24h when changed."""
        cutoff = now - 24 * 3_600_000
        canvases = self.db.execute(
            "SELECT c.id, c.owner_user_id, c.created_at,"
            " COALESCE((SELECT MAX(b.created_at) FROM canvas_backup b"
            "           WHERE b.canvas_id=c.id AND b.kind='daily'), 0) AS last_daily"
            " FROM canvas c"
            " WHERE c.kind='private' AND c.deleted_at IS NULL AND c.frozen=0"
            " AND NOT EXISTS ("
            "   SELECT 1 FROM canvas_backup b WHERE b.canvas_id=c.id AND b.kind='daily' AND b.created_at > ?)",
            (cutoff,),
        ).fetchall()
        created = 0
        for row in canvases:
            cid, last_daily = row["id"], int(row["last_daily"])
            if last_daily == 0 and (now - int(row["created_at"])) < initial_delay_ms:
                continue
            changed = self.db.execute(
                "SELECT EXISTS (SELECT 1 FROM stroke WHERE canvas_id=? AND created_at > ?)"
                " OR EXISTS (SELECT 1 FROM entity WHERE canvas_id=? AND (born_at > ? OR died_at > ?))"
                " OR EXISTS (SELECT 1 FROM stroke_fate WHERE canvas_id=? AND at > ?)"
                " OR (? = 0 AND EXISTS (SELECT 1 FROM stroke WHERE canvas_id=?))",
                (cid, last_daily, cid, last_daily, last_daily, cid, last_daily, last_daily, cid),
            ).fetchone()[0]
            if not changed:
                continue
            snap = self.capture_snapshot(cid)
            if snap["strokes"] or snap["entities"]:
                self.create_backup(
                    canvas_id=cid,
                    owner_user_id=row["owner_user_id"],
                    kind="daily",
                    snapshot=snap,
                    now=now,
                    ttl_ms=ttl_ms,
                )
                created += 1
        return created
