"""Stroke SQL. There are deliberately no stroke mutation methods."""

import json
import sqlite3
from collections.abc import Callable
from typing import Any

from app.models import StrokeEditIn, StrokeIn
from app.repo.canvases import now_ms


class StrokeRepo:
    db: sqlite3.Connection

    @staticmethod
    def _stroke(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "seq": row["seq"],
            "color": row["color"],
            "width": row["width"],
            "kind": row["kind"],
            "points": json.loads(row["points"]),
            "cx": row["chunk_x"],
            "cy": row["chunk_y"],
            "createdAt": row["created_at"],
        }

    def chunk_strokes(
        self, canvas_id: str, cx: int, cy: int, after_seq: int = 0
    ) -> list[dict[str, Any]]:
        return [
            self._stroke(row)
            for row in self.db.execute(
                "SELECT * FROM stroke WHERE canvas_id=? AND chunk_x=? AND chunk_y=?"
                " AND seq>? ORDER BY seq",
                (canvas_id, cx, cy, after_seq),
            )
        ]

    def chunk_own_strokes(self, canvas_id: str, cx: int, cy: int, session_id: str, after_seq: int) -> list[int]:
        return [row[0] for row in self.db.execute(
            "SELECT seq FROM stroke WHERE canvas_id=? AND chunk_x=? AND chunk_y=? AND session_id=? AND seq>?",
            (canvas_id, cx, cy, session_id, after_seq),
        )]

    def chunk_visibility(self, canvas_id: str, cx: int, cy: int) -> list[dict[str, Any]]:
        return [dict(row) for row in self.db.execute(
            "SELECT s.seq, e.id AS editId, e.hidden FROM stroke s JOIN stroke_edit e ON e.id = ("
            " SELECT MAX(v.edit_id) FROM stroke_visibility v WHERE v.canvas_id=s.canvas_id AND v.seq=s.seq"
            ") WHERE s.canvas_id=? AND s.chunk_x=? AND s.chunk_y=?",
            (canvas_id, cx, cy),
        )]

    def edit_strokes(
        self, edit: StrokeEditIn, session_id: str, is_locked: Callable[[int], bool]
    ) -> tuple[list[dict[str, Any]], bool]:
        """Apply one idempotent editing gesture to the caller's static strokes.

        Every piece of a touched drawing gesture (gesture_id) is edited with it. Returns the
        changes and whether any of the caller's pieces were left alone because ALIVE holds
        them or they have a simulation fate."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            key = (edit.canvas_id, session_id, str(edit.client_id))
            seq_marks = ",".join("?" for _ in edit.seqs)
            id_marks = ",".join("?" for _ in edit.stroke_ids)
            picked = (*edit.seqs, *(str(value) for value in edit.stroke_ids))
            pieces = self.db.execute(
                "SELECT s.seq,"
                " EXISTS (SELECT 1 FROM stroke_fate f WHERE f.canvas_id=s.canvas_id AND f.seq=s.seq) AS fated,"
                " COALESCE((SELECT e.hidden FROM stroke_edit e WHERE e.id = ("
                " SELECT MAX(v.edit_id) FROM stroke_visibility v WHERE v.canvas_id=s.canvas_id AND v.seq=s.seq"
                ")), 0) AS hidden"
                " FROM stroke s WHERE s.canvas_id=? AND s.session_id=?"
                f" AND (s.seq IN ({seq_marks}) OR s.client_id IN ({id_marks}) OR s.gesture_id IN ("
                " SELECT g.gesture_id FROM stroke g WHERE g.canvas_id=s.canvas_id AND g.session_id=s.session_id"
                f" AND g.gesture_id IS NOT NULL AND (g.seq IN ({seq_marks}) OR g.client_id IN ({id_marks}))))",
                (*key[:2], *picked, *picked),
            ).fetchall()
            held = {row["seq"] for row in pieces if row["fated"] or is_locked(row["seq"])}
            receipt = self.db.execute(
                "INSERT INTO stroke_edit(canvas_id,session_id,client_id,hidden) VALUES(?,?,?,?)"
                " ON CONFLICT DO NOTHING RETURNING id,hidden", (*key, edit.hidden),
            ).fetchone()
            if receipt is not None:
                self.db.executemany(
                    "INSERT INTO stroke_visibility(canvas_id,seq,edit_id) VALUES(?,?,?)",
                    [(edit.canvas_id, row["seq"], receipt["id"]) for row in pieces
                     if row["seq"] not in held and bool(row["hidden"]) != edit.hidden],
                )
                if any(row["seq"] not in held and bool(row["hidden"]) != edit.hidden for row in pieces):
                    self.db.execute(
                        "UPDATE place_world SET dirty=1, updated_at=? WHERE canvas_id=?",
                        (now_ms(), edit.canvas_id),
                    )
            else:
                receipt = self.db.execute(
                    "SELECT id,hidden FROM stroke_edit WHERE canvas_id=? AND session_id=? AND client_id=?", key,
                ).fetchone()
            changes = [
                {"seq": row["seq"], "editId": receipt["id"], "hidden": bool(receipt["hidden"]),
                 "cx": row["chunk_x"], "cy": row["chunk_y"]}
                for row in self.db.execute(
                    "SELECT s.seq, s.chunk_x, s.chunk_y FROM stroke_visibility v"
                    " JOIN stroke s ON s.canvas_id=v.canvas_id AND s.seq=v.seq WHERE v.edit_id=?",
                    (receipt["id"],),
                )
            ]
            self.db.execute("COMMIT")
            return changes, bool(held)
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def insert_stroke(
        self, stroke: StrokeIn, chunk: tuple[int, int], session_id: str | None = None
    ) -> tuple[dict[str, Any], bool]:
        # This function is synchronous: never yield while assigning seq.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            existing = self.db.execute(
                "SELECT * FROM stroke WHERE canvas_id=? AND client_id=?",
                (stroke.canvas_id, stroke.client_id),
            ).fetchone()
            if existing is not None:
                self.db.execute("COMMIT")
                return self._stroke(existing), False
            canvas = self.get_canvas(stroke.canvas_id)  # type: ignore[attr-defined]
            seq = canvas["stroke_count"] + 1
            created_at = now_ms()
            self.db.execute(
                "INSERT INTO stroke(canvas_id,seq,client_id,session_id,gesture_id,color,width,kind,points,"
                "chunk_x,chunk_y,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    stroke.canvas_id,
                    seq,
                    stroke.client_id,
                    session_id,
                    stroke.gesture_id and str(stroke.gesture_id),
                    stroke.color,
                    stroke.width,
                    stroke.kind,
                    json.dumps(stroke.points, separators=(",", ":")),
                    chunk[0],
                    chunk[1],
                    created_at,
                ),
            )
            self.db.execute(
                "UPDATE canvas SET stroke_count=stroke_count+1 WHERE id=?",
                (stroke.canvas_id,),
            )
            self.db.execute(
                "UPDATE place_world SET dirty=1, updated_at=? WHERE canvas_id=?",
                (created_at, stroke.canvas_id),
            )
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise
        return {
            "seq": seq,
            "color": stroke.color,
            "width": stroke.width,
            "kind": stroke.kind,
            "points": stroke.points,
            "cx": chunk[0],
            "cy": chunk[1],
            "createdAt": created_at,
        }, True

    def strokes_by_seq(self, canvas_id: str, seqs: list[int]) -> list[dict[str, Any]]:
        if not seqs:
            return []
        marks = ",".join("?" * len(seqs))
        return [
            self._stroke(row)
            for row in self.db.execute(
                f"SELECT * FROM stroke WHERE canvas_id=? AND seq IN ({marks}) ORDER BY seq",
                (canvas_id, *seqs),
            )
        ]
