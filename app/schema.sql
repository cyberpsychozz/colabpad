-- Fresh Living Canvas schema (docs/spec.md §5). ids are TEXT, times are unix ms,
-- JSON is TEXT. There is no migration from the legacy database.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS app_user (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    display_name TEXT,
    locale TEXT CHECK (locale IN ('ru','en')),
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS world_moderation (
    user_id TEXT PRIMARY KEY NOT NULL REFERENCES app_user(id),
    strike_count INTEGER NOT NULL CHECK (strike_count >= 0),
    banned_until INTEGER
);

CREATE TABLE IF NOT EXISTS session (
    id TEXT PRIMARY KEY,
    user_id TEXT REFERENCES app_user(id),
    nickname TEXT,
    locale TEXT CHECK (locale IN ('ru','en')),
    created_at INTEGER NOT NULL,
    last_seen_at INTEGER
);

CREATE TABLE IF NOT EXISTS subscription (
    id TEXT PRIMARY KEY,
    user_id TEXT UNIQUE NOT NULL REFERENCES app_user(id),
    plan TEXT CHECK (plan IN ('free','plus')),
    status TEXT CHECK (status IN ('active','past_due','canceled')),
    current_period_end INTEGER,
    -- Robokassa: the paid invoice (sent with Recurring=true) that renewals repeat.
    parent_inv_id INTEGER
);

CREATE TABLE IF NOT EXISTS payment (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES app_user(id),
    -- Robokassa's InvId: chosen by us, never reused.
    inv_id INTEGER UNIQUE NOT NULL CHECK (inv_id > 0),
    plan TEXT NOT NULL,
    amount_kop INTEGER NOT NULL,
    currency TEXT NOT NULL,
    recurring INTEGER NOT NULL DEFAULT 0 CHECK (recurring IN (0,1)),
    status TEXT CHECK (status IN ('pending','succeeded','canceled')),
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS canvas (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('world','private')),
    owner_user_id TEXT REFERENCES app_user(id),
    title TEXT,
    link_role TEXT NOT NULL CHECK (link_role IN ('none','viewer','player','editor')),
    frozen INTEGER NOT NULL DEFAULT 0 CHECK (frozen IN (0,1)),
    bounds_w INTEGER NOT NULL CHECK (bounds_w > 0),
    bounds_h INTEGER NOT NULL CHECK (bounds_h > 0),
    stroke_count INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    deleted_at INTEGER,
    CHECK (kind = 'world' OR owner_user_id IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS canvas_member (
    canvas_id TEXT REFERENCES canvas(id),
    user_id TEXT REFERENCES app_user(id),
    role TEXT CHECK (role IN ('viewer','player','editor')),
    invited_by TEXT,
    created_at INTEGER,
    PRIMARY KEY (canvas_id, user_id)
);

CREATE TABLE IF NOT EXISTS quota (
    subject TEXT,
    day TEXT,
    alive_used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (subject, day)
);

-- Strokes: append-only and IMMUTABLE. Points are in world coordinates and every
-- stroke lies inside one chunk (the client splits strokes at chunk borders).
CREATE TABLE IF NOT EXISTS stroke (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canvas_id TEXT NOT NULL REFERENCES canvas(id),
    seq INTEGER NOT NULL,
    client_id TEXT NOT NULL,
    session_id TEXT,
    color TEXT NOT NULL,
    width REAL NOT NULL,
    kind TEXT NOT NULL DEFAULT 'ink' CHECK (kind IN ('ink','fill','marks')),
    gesture_id TEXT,
    points TEXT NOT NULL,
    chunk_x INTEGER NOT NULL,
    chunk_y INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE (canvas_id, seq),
    UNIQUE (canvas_id, client_id)
);
CREATE INDEX IF NOT EXISTS stroke_chunk ON stroke (canvas_id, chunk_x, chunk_y, seq);
CREATE INDEX IF NOT EXISTS stroke_gesture ON stroke (canvas_id, gesture_id) WHERE gesture_id IS NOT NULL;

-- Reversible edits keep the original ink and its simulation fates immutable.
CREATE TABLE IF NOT EXISTS stroke_edit (
    id INTEGER PRIMARY KEY,
    canvas_id TEXT NOT NULL REFERENCES canvas(id),
    session_id TEXT NOT NULL,
    client_id TEXT NOT NULL,
    hidden INTEGER NOT NULL CHECK (hidden IN (0, 1)),
    UNIQUE (canvas_id, session_id, client_id)
);
CREATE TABLE IF NOT EXISTS stroke_visibility (
    canvas_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    edit_id INTEGER NOT NULL REFERENCES stroke_edit(id),
    PRIMARY KEY (canvas_id, seq, edit_id),
    FOREIGN KEY (canvas_id, seq) REFERENCES stroke (canvas_id, seq)
);
CREATE INDEX IF NOT EXISTS stroke_visibility_edit ON stroke_visibility (edit_id);

-- A stroke's fate: append-only and IMMUTABLE. Forward only:
-- (none) -> consumed -> fossil, or (none) -> destroyed.
-- Current state = latest fate for (canvas_id, seq); no row = static.
CREATE TABLE IF NOT EXISTS stroke_fate (
    canvas_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    fate TEXT NOT NULL CHECK (fate IN ('consumed','destroyed','fossil')),
    entity_id TEXT,
    at INTEGER NOT NULL,
    PRIMARY KEY (canvas_id, seq, fate),
    FOREIGN KEY (canvas_id, seq) REFERENCES stroke (canvas_id, seq)
);

CREATE TRIGGER IF NOT EXISTS stroke_no_update BEFORE UPDATE ON stroke
    BEGIN SELECT RAISE(ABORT, 'strokes are immutable'); END;
CREATE TRIGGER IF NOT EXISTS stroke_no_delete BEFORE DELETE ON stroke
    BEGIN SELECT RAISE(ABORT, 'strokes are immutable'); END;
CREATE TRIGGER IF NOT EXISTS stroke_fate_no_update BEFORE UPDATE ON stroke_fate
    BEGIN SELECT RAISE(ABORT, 'stroke fates are immutable'); END;
CREATE TRIGGER IF NOT EXISTS stroke_fate_no_delete BEFORE DELETE ON stroke_fate
    BEGIN SELECT RAISE(ABORT, 'stroke fates are immutable'); END;
CREATE TRIGGER IF NOT EXISTS stroke_edit_no_update BEFORE UPDATE ON stroke_edit
    BEGIN SELECT RAISE(ABORT, 'stroke edits are immutable'); END;
CREATE TRIGGER IF NOT EXISTS stroke_edit_no_delete BEFORE DELETE ON stroke_edit
    BEGIN SELECT RAISE(ABORT, 'stroke edits are immutable'); END;
CREATE TRIGGER IF NOT EXISTS stroke_visibility_no_update BEFORE UPDATE ON stroke_visibility
    BEGIN SELECT RAISE(ABORT, 'stroke visibility is immutable'); END;
CREATE TRIGGER IF NOT EXISTS stroke_visibility_no_delete BEFORE DELETE ON stroke_visibility
    BEGIN SELECT RAISE(ABORT, 'stroke visibility is immutable'); END;
CREATE TRIGGER IF NOT EXISTS stroke_fate_forward_only BEFORE INSERT ON stroke_fate
    BEGIN
        SELECT RAISE(ABORT, 'invalid stroke fate transition')
        WHERE (NEW.fate IN ('consumed', 'destroyed') AND EXISTS (
                SELECT 1 FROM stroke_fate
                WHERE canvas_id = NEW.canvas_id AND seq = NEW.seq))
           OR (NEW.fate = 'fossil' AND NOT EXISTS (
                SELECT 1 FROM stroke_fate
                WHERE canvas_id = NEW.canvas_id AND seq = NEW.seq AND fate = 'consumed'));
    END;

CREATE TABLE IF NOT EXISTS alive_job (
    id TEXT PRIMARY KEY,
    canvas_id TEXT,
    session_id TEXT,
    lasso TEXT,
    stroke_seqs TEXT,
    status TEXT CHECK (status IN ('queued','raster','classify','choose','rig','spawned','failed')),
    vlm_result TEXT,
    chosen_type TEXT,
    error_code TEXT,
    timings TEXT,
    created_at INTEGER
);

CREATE TABLE IF NOT EXISTS sprite (
    id TEXT PRIMARY KEY,
    job_id TEXT UNIQUE,
    cutout_path TEXT,
    sheet_path TEXT,
    manifest TEXT
);

CREATE TABLE IF NOT EXISTS entity (
    id TEXT PRIMARY KEY,
    canvas_id TEXT,
    sprite_id TEXT,
    archetype TEXT,
    label TEXT,
    x REAL, y REAL, vx REAL, vy REAL,
    facing TEXT,
    state TEXT,
    hp REAL, hunger REAL, thirst REAL, energy REAL,
    params TEXT,
    origin_x REAL, origin_y REAL,
    death_x REAL, death_y REAL,
    parent_id TEXT,
    bound_to TEXT,
    summoner_session_id TEXT,
    born_at INTEGER,
    died_at INTEGER
);
CREATE INDEX IF NOT EXISTS entity_alive ON entity (canvas_id) WHERE died_at IS NULL;

CREATE TABLE IF NOT EXISTS world_event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canvas_id TEXT,
    tick INTEGER,
    at INTEGER,
    type TEXT,
    actors TEXT,
    payload TEXT
);
-- Retention and "my events" both read by time.
CREATE INDEX IF NOT EXISTS world_event_at ON world_event (at);

-- An unused table from an earlier sign-in; dropped so existing databases match this schema.
DROP TABLE IF EXISTS magic_token;

-- One pending sign-in code per browser session: only the session that asked for it can use it.
-- A newer request from the same session replaces the code and resets the attempts.
CREATE TABLE IF NOT EXISTS login_code (
    session_id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    locale TEXT,
    code_hash TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS metric (
    key TEXT PRIMARY KEY,
    value INTEGER NOT NULL DEFAULT 0
);

-- A separate credential lets sign-in rotate the cookie while retaining session ownership.
CREATE TABLE IF NOT EXISTS login_cookie (
    digest TEXT PRIMARY KEY,
    session_id TEXT NOT NULL UNIQUE REFERENCES session(id)
);

-- Roles granted directly in the database (e.g. moderators of community places).
CREATE TABLE IF NOT EXISTS user_role (
    user_id TEXT NOT NULL REFERENCES app_user(id),
    role TEXT NOT NULL CHECK (role IN ('moderator','admin')),
    created_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, role)
);

-- Separate bounded worlds created in or downloaded from the community gallery (/places).
CREATE TABLE IF NOT EXISTS place_world (
    canvas_id TEXT PRIMARY KEY REFERENCES canvas(id),
    origin TEXT NOT NULL CHECK (origin IN ('draft','cloned')),
    source_place_id TEXT,
    dirty INTEGER NOT NULL DEFAULT 1 CHECK (dirty IN (0,1)),
    updated_at INTEGER NOT NULL
);

-- Community places: immutable snapshots published to the moderated catalog.
CREATE TABLE IF NOT EXISTS place (
    id TEXT PRIMARY KEY,
    author_user_id TEXT NOT NULL REFERENCES app_user(id),
    source_canvas_id TEXT REFERENCES canvas(id),
    title TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('other','race','park','battle','art','puzzle')),
    preview_path TEXT,
    snapshot TEXT NOT NULL,
    author_plus INTEGER NOT NULL DEFAULT 0 CHECK (author_plus IN (0,1)),
    status TEXT NOT NULL CHECK (status IN ('pending','approved','rejected')) DEFAULT 'pending',
    remoderation INTEGER NOT NULL DEFAULT 0 CHECK (remoderation IN (0,1)),
    moderation_note TEXT,
    moderated_by TEXT REFERENCES app_user(id),
    moderated_at INTEGER,
    likes_count INTEGER NOT NULL DEFAULT 0,
    plays_count INTEGER NOT NULL DEFAULT 0,
    reports_count INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS place_gallery ON place (status, likes_count DESC, created_at DESC);
CREATE INDEX IF NOT EXISTS place_queue ON place (status, remoderation DESC, author_plus DESC, created_at ASC);

CREATE TABLE IF NOT EXISTS place_like (
    place_id TEXT NOT NULL REFERENCES place(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES app_user(id),
    created_at INTEGER NOT NULL,
    PRIMARY KEY (place_id, user_id)
);

CREATE TABLE IF NOT EXISTS place_report (
    place_id TEXT NOT NULL REFERENCES place(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES app_user(id),
    reason TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (place_id, user_id)
);

-- World backups: daily automatic snapshots (all users) and 30-day manual snapshots (Plus).
CREATE TABLE IF NOT EXISTS canvas_backup (
    id TEXT PRIMARY KEY,
    canvas_id TEXT NOT NULL REFERENCES canvas(id),
    owner_user_id TEXT NOT NULL REFERENCES app_user(id),
    kind TEXT NOT NULL CHECK (kind IN ('daily','manual')),
    snapshot TEXT NOT NULL,
    stroke_count INTEGER NOT NULL DEFAULT 0,
    entity_count INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS canvas_backup_canvas ON canvas_backup (canvas_id, created_at DESC);
CREATE INDEX IF NOT EXISTS canvas_backup_expires ON canvas_backup (expires_at);

-- Keeps sprites referenced by published places or active backups from being purged on entity death.
CREATE TABLE IF NOT EXISTS snapshot_sprite (
    sprite_id TEXT NOT NULL REFERENCES sprite(id),
    ref_kind TEXT NOT NULL CHECK (ref_kind IN ('place','backup')),
    ref_id TEXT NOT NULL,
    PRIMARY KEY (sprite_id, ref_kind, ref_id)
);
