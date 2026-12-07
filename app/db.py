"""One connection, one process, explicit synchronous transactions."""

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 7

# 2 → 3 moved payments from YooKassa to Robokassa (docs/spec.md §5).
# 3 → 4 adds soft-delete for private canvases. 4 → 5 adds stroke geometry.
# 5 → 6 adds the gesture a stroke piece belongs to. 6 → 7 adds world moderation.
MIGRATIONS = {
    2: """
        ALTER TABLE payment RENAME TO payment_yookassa;
        ALTER TABLE subscription DROP COLUMN yk_payment_method_id;
        ALTER TABLE subscription ADD COLUMN parent_inv_id INTEGER;
    """,
    3: """
        ALTER TABLE canvas ADD COLUMN deleted_at INTEGER;
    """,
    4: """
        ALTER TABLE stroke ADD COLUMN kind TEXT NOT NULL DEFAULT 'ink' CHECK (kind IN ('ink','fill','marks'));
    """,
    5: """
        ALTER TABLE stroke ADD COLUMN gesture_id TEXT;
    """,
    6: """
        CREATE TABLE world_moderation (
            user_id TEXT PRIMARY KEY NOT NULL REFERENCES app_user(id),
            strike_count INTEGER NOT NULL CHECK (strike_count >= 0),
            banned_until INTEGER
        );
    """,
}


class LegacyDatabase(RuntimeError):
    pass


def connect(path: str) -> sqlite3.Connection:
    if path != ":memory:":
        Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        str(Path(path).expanduser()) if path != ":memory:" else path,
        check_same_thread=False,
        isolation_level=None,
    )
    connection.row_factory = sqlite3.Row
    connection.create_function(
        "py_lower", 1, lambda s: s.casefold() if isinstance(s, str) else s, deterministic=True
    )
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=5000")
    connection.execute("PRAGMA synchronous=NORMAL")
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    has_tables = connection.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
    if version in MIGRATIONS and has_tables:
        connection.execute("BEGIN IMMEDIATE")
        try:
            while version in MIGRATIONS:
                for statement in filter(str.strip, MIGRATIONS[version].split(";")):
                    connection.execute(statement)
                version += 1
            connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            connection.close()
            raise
    if version != SCHEMA_VERSION and has_tables:
        connection.close()
        # Anything else has no migration: the old file is discarded by a human, never by us.
        raise LegacyDatabase(
            f"{path} was created by another version of CollabPad. "
            "Move or delete it and start again (see docs/deploy.md)."
        )
    connection.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
    place_cols = {row[1] for row in connection.execute("PRAGMA table_info(place)").fetchall()}
    if place_cols and "remoderation" not in place_cols:
        connection.execute(
            "ALTER TABLE place ADD COLUMN remoderation INTEGER NOT NULL DEFAULT 0 CHECK (remoderation IN (0,1))"
        )
    connection.execute("DROP INDEX IF EXISTS place_queue")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS place_queue ON place (status, remoderation DESC, author_plus DESC, created_at ASC)"
    )
    connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    return connection
