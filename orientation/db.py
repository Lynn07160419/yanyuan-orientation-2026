from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .config import Settings


SCHEMA = """
CREATE TABLE IF NOT EXISTS event_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    captain_student_id TEXT NOT NULL UNIQUE,
    captain_phone TEXT NOT NULL,
    members_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    actor_type TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_label TEXT NOT NULL,
    csrf_token TEXT NOT NULL,
    expires_at REAL NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS login_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_key TEXT NOT NULL,
    succeeded INTEGER NOT NULL DEFAULT 0,
    attempted_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS team_runs (
    team_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'ready',
    started_at REAL,
    finished_at REAL,
    timed_out_at REAL,
    start_operation_id TEXT,
    finish_operation_id TEXT,
    updated_at REAL NOT NULL,
    FOREIGN KEY(team_id) REFERENCES teams(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS checkpoint_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL,
    checkpoint_id TEXT NOT NULL,
    answer_correct INTEGER NOT NULL DEFAULT 0,
    answer_correct_at REAL,
    cooldown_until REAL,
    story_revealed INTEGER NOT NULL DEFAULT 0,
    photo_status TEXT NOT NULL DEFAULT 'none',
    latest_photo_id INTEGER,
    abandoned INTEGER NOT NULL DEFAULT 0,
    points_awarded INTEGER NOT NULL DEFAULT 0,
    completed_at REAL,
    updated_at REAL NOT NULL,
    UNIQUE(team_id, checkpoint_id),
    FOREIGN KEY(team_id) REFERENCES teams(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS photo_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL,
    checkpoint_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    storage_name TEXT NOT NULL UNIQUE,
    mime_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    uploaded_at REAL NOT NULL,
    reviewed_at REAL,
    reviewed_by TEXT,
    claimed_at REAL,
    claimed_by TEXT,
    rejection_reason TEXT,
    rejection_note TEXT,
    selected_for_archive INTEGER NOT NULL DEFAULT 0,
    deleted_at REAL,
    UNIQUE(team_id, checkpoint_id, version),
    FOREIGN KEY(team_id) REFERENCES teams(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS activity_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL,
    activity_id TEXT NOT NULL,
    points INTEGER NOT NULL,
    staff_role TEXT NOT NULL,
    staff_nickname TEXT NOT NULL,
    operation_id TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    corrected_at REAL,
    correction_reason TEXT,
    UNIQUE(team_id, activity_id),
    FOREIGN KEY(team_id) REFERENCES teams(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS activity_todos (
    team_id INTEGER NOT NULL,
    activity_id TEXT NOT NULL,
    checked INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    PRIMARY KEY(team_id, activity_id),
    FOREIGN KEY(team_id) REFERENCES teams(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS story_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    cooldown_until REAL,
    points_awarded INTEGER NOT NULL DEFAULT 0,
    completed_at REAL,
    updated_at REAL NOT NULL,
    UNIQUE(team_id, kind),
    FOREIGN KEY(team_id) REFERENCES teams(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS score_adjustments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL,
    points INTEGER NOT NULL,
    reason TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    operation_id TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    FOREIGN KEY(team_id) REFERENCES teams(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS photo_consents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    team_id INTEGER NOT NULL,
    member_name TEXT NOT NULL,
    consent INTEGER NOT NULL,
    source TEXT NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(team_id, member_name),
    FOREIGN KEY(team_id) REFERENCES teams(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS operations (
    operation_id TEXT PRIMARY KEY,
    actor_key TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_type TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_login_attempts_key_time ON login_attempts(attempt_key, attempted_at);
CREATE INDEX IF NOT EXISTS idx_checkpoint_team ON checkpoint_attempts(team_id, checkpoint_id);
CREATE INDEX IF NOT EXISTS idx_photos_status_time ON photo_submissions(status, uploaded_at);
CREATE INDEX IF NOT EXISTS idx_activity_team ON activity_results(team_id, activity_id);
CREATE INDEX IF NOT EXISTS idx_activity_todo_team ON activity_todos(team_id, activity_id);
CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_logs(created_at DESC);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(db_path), timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 8000")
    return con


def init_db(settings: Settings) -> None:
    with connect(settings.db_path) as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript(SCHEMA)
        photo_columns = {
            row["name"] for row in con.execute("PRAGMA table_info(photo_submissions)").fetchall()
        }
        # Small forward-only migrations keep an existing rehearsal database usable.
        if "claimed_at" not in photo_columns:
            con.execute("ALTER TABLE photo_submissions ADD COLUMN claimed_at REAL")
        if "claimed_by" not in photo_columns:
            con.execute("ALTER TABLE photo_submissions ADD COLUMN claimed_by TEXT")
        now = time.time()
        defaults = {
            "event_gate": settings.event.get("gate_default", "setup"),
            "results_published": "0",
            "field_test_team_code": "",
            "field_test_until": "0",
        }
        for key, value in defaults.items():
            con.execute(
                "INSERT OR IGNORE INTO event_meta(key, value, updated_at) VALUES (?, ?, ?)",
                (key, str(value), now),
            )
        con.execute("PRAGMA optimize")
    settings.db_path.chmod(0o600)


@contextmanager
def transaction(settings: Settings, immediate: bool = False) -> Iterator[sqlite3.Connection]:
    con = connect(settings.db_path)
    try:
        con.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


@contextmanager
def read_connection(settings: Settings) -> Iterator[sqlite3.Connection]:
    con = connect(settings.db_path)
    try:
        yield con
    finally:
        con.close()


def get_meta(con: sqlite3.Connection, key: str, default: str = "") -> str:
    row = con.execute("SELECT value FROM event_meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute(
        """
        INSERT INTO event_meta(key, value, updated_at) VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, value, time.time()),
    )


def audit(
    con: sqlite3.Connection,
    actor_type: str,
    actor_id: str,
    action: str,
    target_type: str,
    target_id: str,
    detail: dict[str, Any] | None = None,
) -> None:
    con.execute(
        """
        INSERT INTO audit_logs(actor_type, actor_id, action, target_type, target_id, detail_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (actor_type, actor_id, action, target_type, target_id, json.dumps(detail or {}, ensure_ascii=False), time.time()),
    )


def operation_result(
    con: sqlite3.Connection, operation_id: str, actor_key: str, endpoint: str
) -> dict[str, Any] | None:
    row = con.execute(
        "SELECT response_json, actor_key, endpoint FROM operations WHERE operation_id = ?",
        (operation_id,),
    ).fetchone()
    if not row:
        return None
    if row["actor_key"] != actor_key or row["endpoint"] != endpoint:
        raise ValueError("操作编号已被其他请求使用。")
    return json.loads(row["response_json"])


def save_operation(
    con: sqlite3.Connection,
    operation_id: str,
    actor_key: str,
    endpoint: str,
    response: dict[str, Any],
) -> None:
    con.execute(
        "INSERT INTO operations(operation_id, actor_key, endpoint, response_json, created_at) VALUES (?, ?, ?, ?, ?)",
        (operation_id, actor_key, endpoint, json.dumps(response, ensure_ascii=False), time.time()),
    )
