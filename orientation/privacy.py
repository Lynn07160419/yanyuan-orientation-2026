from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timedelta

from .config import Settings
from .db import audit
from .uploads import delete_photo_file


class RetentionWindowOpen(RuntimeError):
    def __init__(self, deadline: datetime):
        super().__init__(f"留档确认期尚未结束：{deadline.isoformat(timespec='minutes')}。")
        self.deadline = deadline


def retention_deadline(settings: Settings) -> datetime:
    return settings.end_at + timedelta(days=int(settings.event.get("photo_retention_days", 7)))


def cleanup_photos(
    con: sqlite3.Connection,
    settings: Settings,
    *,
    actor_type: str,
    actor_id: str,
    force: bool = False,
) -> dict[str, int | bool]:
    deadline = retention_deadline(settings)
    if not force and datetime.now(deadline.tzinfo) < deadline:
        raise RetentionWindowOpen(deadline)

    deleted = 0
    kept = 0
    photos = con.execute(
        "SELECT * FROM photo_submissions WHERE deleted_at IS NULL"
    ).fetchall()
    for photo in photos:
        team = con.execute(
            "SELECT members_json FROM teams WHERE id = ?", (photo["team_id"],)
        ).fetchone()
        members = json.loads(team["members_json"])
        consents = {
            item["member_name"]: bool(item["consent"])
            for item in con.execute(
                "SELECT * FROM photo_consents WHERE team_id = ?", (photo["team_id"],)
            ).fetchall()
        }
        all_consented = bool(members) and all(
            consents.get(member, False) for member in members
        )
        if photo["selected_for_archive"] and all_consented:
            kept += 1
            continue
        if delete_photo_file(settings, photo["storage_name"]):
            deleted += 1
        con.execute(
            "UPDATE photo_submissions SET deleted_at = ? WHERE id = ?",
            (time.time(), photo["id"]),
        )
    audit(
        con,
        actor_type,
        actor_id,
        "photos_cleanup",
        "event",
        settings.event["id"],
        {"deleted": deleted, "kept": kept, "force": force},
    )
    return {"ok": True, "deleted": deleted, "kept": kept}

