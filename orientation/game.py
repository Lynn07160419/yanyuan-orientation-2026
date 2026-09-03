from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import unicodedata
from datetime import datetime
from typing import Any

from .config import Settings, public_content_images, public_event
from .db import audit, get_meta
from .security import verify_signed_value


class GameError(ValueError):
    def __init__(self, message: str, status: int = 400, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.details = details or {}


REVIEW_ASSIGNMENT_LEASE_SECONDS = 180

# The activity's documented answers use this finite set of traditional forms.
# Mapping before comparison supports arbitrary simplified/traditional mixing
# without adding a heavyweight language-conversion dependency to the field app.
TRADITIONAL_TO_SIMPLIFIED = str.maketrans(
    {
        "區": "区",
        "學": "学",
        "園": "园",
        "爐": "炉",
        "蠟": "蜡",
        "簽": "签",
        "籤": "签",
        "寶": "宝",
        "載": "载",
        "濤": "涛",
        "愛": "爱",
        "覺": "觉",
        "羅": "罗",
        "鑄": "铸",
        "銅": "铜",
        "暢": "畅",
        "樹": "树",
        "會": "会",
    }
)

CONTRADICTION_MARKERS = ("不是", "不包括", "不包含", "不含", "没有", "沒有", "并非", "並非", "而非")


def now_ts() -> float:
    return time.time()


def normalize_answer(value: Any) -> str:
    normalized = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    normalized = normalized.translate(TRADITIONAL_TO_SIMPLIFIED)
    return "".join(
        char
        for char in normalized
        if not char.isspace()
        and not unicodedata.category(char).startswith("P")
        and not unicodedata.category(char).startswith("Z")
    )


def answer_matches(answer_config: dict[str, Any], answer: str) -> bool:
    normalized = normalize_answer(answer)
    if not normalized:
        return False
    if any(marker in normalized for marker in CONTRADICTION_MARKERS):
        return False
    mode = answer_config.get("mode", "aliases")
    values = answer_config.get("values", [])
    if mode == "aliases":
        return normalized in {normalize_answer(item) for item in values}
    if mode == "contains_all":
        for group in values:
            alternatives = [normalize_answer(item) for item in str(group).split("|")]
            if not any(item and item in normalized for item in alternatives):
                return False
        return True
    raise GameError("点位答案配置无效。", 500)


def team_answer_cooldown_until(con: sqlite3.Connection, team_id: int) -> float:
    """Return the latest answer cooldown across every team puzzle.

    Cooldown timestamps remain attached to the attempt that triggered them for
    auditability, while this aggregate is the authoritative team-wide lock.
    """
    row = con.execute(
        """
        SELECT MAX(cooldown_until) AS cooldown_until
        FROM (
            SELECT cooldown_until
            FROM checkpoint_attempts
            WHERE team_id = ?
            UNION ALL
            SELECT cooldown_until
            FROM story_results
            WHERE team_id = ?
        )
        """,
        (team_id, team_id),
    ).fetchone()
    return float(row["cooldown_until"] or 0) if row else 0.0


def require_team_answer_ready(
    con: sqlite3.Connection,
    team_id: int,
    current: float | None = None,
) -> None:
    now = now_ts() if current is None else current
    cooldown_until = team_answer_cooldown_until(con, team_id)
    if cooldown_until <= now:
        return
    remaining = max(1, int(cooldown_until - now + 0.999))
    raise GameError(
        f"全队答题冷却中，还需等待 {remaining} 秒；暂时不能提交其他题目。",
        429,
        {
            "cooldown_scope": "team",
            "cooldown_until": cooldown_until,
            "cooldown_remaining": remaining,
        },
    )


def checkpoint_by_id(settings: Settings, checkpoint_id: str) -> dict[str, Any]:
    for checkpoint in settings.checkpoints:
        if checkpoint["id"] == checkpoint_id:
            return checkpoint
    raise GameError("没有找到这个点位。", 404)


def activity_by_id(settings: Settings, activity_id: str) -> dict[str, Any]:
    for activity in settings.activities:
        if activity["id"] == activity_id:
            return activity
    raise GameError("没有找到这个游戏或 NPC 任务。", 404)


def get_or_create_run(con: sqlite3.Connection, team_id: int) -> sqlite3.Row:
    now = now_ts()
    con.execute(
        "INSERT OR IGNORE INTO team_runs(team_id, status, updated_at) VALUES (?, 'ready', ?)",
        (team_id, now),
    )
    return con.execute("SELECT * FROM team_runs WHERE team_id = ?", (team_id,)).fetchone()


def field_test_window(
    con: sqlite3.Connection,
    team_id: int | None = None,
    current: float | None = None,
) -> dict[str, Any]:
    """Return the short-lived field-test access state.

    The window is stored in private runtime metadata.  It never changes the
    public event schedule and only authorizes the exact team selected by an
    administrator.
    """
    now = now_ts() if current is None else current
    team_code = get_meta(con, "field_test_team_code", "").strip().upper()
    try:
        until = float(get_meta(con, "field_test_until", "0") or 0)
    except (TypeError, ValueError):
        until = 0.0
    active = bool(team_code) and until > now
    if team_id is not None:
        team = con.execute(
            "SELECT team_code FROM teams WHERE id = ?", (team_id,)
        ).fetchone()
        active = bool(active and team and team["team_code"] == team_code)
    return {
        "active": active,
        "team_code": team_code or None,
        "until": until if until > 0 else None,
        "remaining_seconds": max(0, int(until - now + 0.999)) if active else 0,
    }


def event_open_for_actions(
    con: sqlite3.Connection,
    settings: Settings,
    team_id: int | None = None,
) -> bool:
    if team_id is not None and field_test_window(con, team_id)["active"]:
        return True
    if settings.event.get("testing_mode"):
        return get_meta(con, "event_gate", "open") in {"open", "running"}
    current = datetime.now(settings.start_at.tzinfo)
    return (
        get_meta(con, "event_gate", "setup") in {"open", "running"}
        and settings.start_at <= current < settings.end_at
    )


def require_running(con: sqlite3.Connection, settings: Settings, team_id: int) -> sqlite3.Row:
    run = get_or_create_run(con, team_id)
    if run["status"] != "running":
        raise GameError("请先在集合点扫描起点二维码开始比赛。", 409)
    if not event_open_for_actions(con, settings, team_id):
        raise GameError("活动当前未开放提交，请联系总控。", 409)
    return run


def _attempts(con: sqlite3.Connection, team_id: int) -> dict[str, sqlite3.Row]:
    return {
        row["checkpoint_id"]: row
        for row in con.execute("SELECT * FROM checkpoint_attempts WHERE team_id = ?", (team_id,)).fetchall()
    }


def confirmed_score(con: sqlite3.Connection, team_id: int) -> int:
    checkpoint = con.execute(
        "SELECT COALESCE(SUM(points_awarded), 0) AS score FROM checkpoint_attempts WHERE team_id = ?",
        (team_id,),
    ).fetchone()["score"]
    activity = con.execute(
        "SELECT COALESCE(SUM(points), 0) AS score FROM activity_results WHERE team_id = ?",
        (team_id,),
    ).fetchone()["score"]
    story = con.execute(
        "SELECT COALESCE(SUM(points_awarded), 0) AS score FROM story_results WHERE team_id = ?",
        (team_id,),
    ).fetchone()["score"]
    adjustment = con.execute(
        "SELECT COALESCE(SUM(points), 0) AS score FROM score_adjustments WHERE team_id = ?",
        (team_id,),
    ).fetchone()["score"]
    return int(checkpoint + activity + story + adjustment)


def _duration_seconds(
    con: sqlite3.Connection,
    settings: Settings,
    run: sqlite3.Row,
    current: float,
) -> int | None:
    if not run["started_at"]:
        return None
    end = run["finished_at"] or run["timed_out_at"] or current
    if not settings.event.get("testing_mode") and not field_test_window(
        con, int(run["team_id"]), current
    )["active"]:
        end = min(end, settings.end_at.timestamp())
    return max(0, int(end - run["started_at"]))


def _apply_cutoff(
    con: sqlite3.Connection, settings: Settings, run: sqlite3.Row, current: float
) -> sqlite3.Row:
    if (
        run["status"] == "running"
        and not settings.event.get("testing_mode")
        and not field_test_window(con, int(run["team_id"]), current)["active"]
        and current >= settings.end_at.timestamp()
    ):
        con.execute(
            "UPDATE team_runs SET status = 'timed_out', timed_out_at = ?, updated_at = ? WHERE team_id = ?",
            (settings.end_at.timestamp(), current, run["team_id"]),
        )
        audit(
            con,
            "system",
            "noon-cutoff",
            "run_timed_out",
            "team",
            str(run["team_id"]),
            {"cutoff_at": settings.end_at.timestamp()},
        )
        return con.execute("SELECT * FROM team_runs WHERE team_id = ?", (run["team_id"],)).fetchone()
    return run


def finish_blockers(con: sqlite3.Connection, settings: Settings, team_id: int) -> list[dict[str, str]]:
    attempts = _attempts(con, team_id)
    blockers: list[dict[str, str]] = []
    for checkpoint in settings.checkpoints:
        attempt = attempts.get(checkpoint["id"])
        status = attempt["photo_status"] if attempt else "none"
        if checkpoint["kind"] == "mandatory" and (not attempt or attempt["points_awarded"] <= 0):
            if not attempt or not attempt["answer_correct"]:
                message = "观察题尚未答对"
            elif status == "pending":
                message = "合照正在审核"
            elif status == "rejected":
                message = "合照被驳回，请返回重拍"
            else:
                message = "尚未上传全队合照"
            blockers.append({"checkpoint_id": checkpoint["id"], "title": checkpoint["title"], "message": message})
        if checkpoint["kind"] == "hidden" and attempt and not attempt["abandoned"] and status in {"pending", "rejected"}:
            blockers.append(
                {
                    "checkpoint_id": checkpoint["id"],
                    "title": checkpoint["title"],
                    "message": "选做点仍在处理，可通过或主动放弃",
                }
            )
    return blockers


def _story_assignment(settings: Settings, team_code: str) -> dict[str, str]:
    """Assign story segments with a stable team-specific derangement."""
    canonical_ids = [
        checkpoint["id"]
        for checkpoint in settings.checkpoints
        if checkpoint["kind"] == "mandatory"
    ]
    shuffled_ids = canonical_ids.copy()
    # Sattolo's algorithm yields one cycle, so no checkpoint receives the
    # story segment with the same canonical position. Hash-derived swap
    # indexes make the assignment stable for refreshes without exposing order.
    for index in range(len(shuffled_ids) - 1, 0, -1):
        digest = hashlib.sha256(
            f"{settings.session_secret}:{team_code}:story-assignment:{index}".encode()
        ).digest()
        swap_index = int.from_bytes(digest[:8], "big") % index
        shuffled_ids[index], shuffled_ids[swap_index] = (
            shuffled_ids[swap_index],
            shuffled_ids[index],
        )
    return dict(zip(canonical_ids, shuffled_ids))


def set_activity_todo(
    con: sqlite3.Connection,
    settings: Settings,
    team_id: int,
    activity_id: str,
    checked: bool,
) -> dict[str, Any]:
    """Record a team's private paper-stamp checklist without changing score."""
    require_running(con, settings, team_id)
    activity_id = activity_id.strip().upper()
    activity = activity_by_id(settings, activity_id)
    scored = con.execute(
        "SELECT 1 FROM activity_results WHERE team_id = ? AND activity_id = ?",
        (team_id, activity_id),
    ).fetchone()
    effective_checked = bool(checked or scored)
    now = now_ts()
    con.execute(
        """
        INSERT INTO activity_todos(team_id, activity_id, checked, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(team_id, activity_id) DO UPDATE SET
            checked = excluded.checked,
            updated_at = excluded.updated_at
        """,
        (team_id, activity_id, int(effective_checked), now),
    )
    audit(
        con,
        "team",
        str(team_id),
        "activity_todo_checked" if effective_checked else "activity_todo_unchecked",
        "activity",
        activity_id,
        {"checked": effective_checked, "score_changed": False},
    )
    if scored:
        message = f'“{activity["title"]}”已由总控补录，保持完成状态。'
    elif effective_checked:
        message = f'已勾选“{activity["title"]}”，请确认纸质手册已经盖章。'
    else:
        message = f'已将“{activity["title"]}”移回待办。'
    return {"checked": effective_checked, "message": message}


def team_state(con: sqlite3.Connection, settings: Settings, team_id: int, base_url: str = "") -> dict[str, Any]:
    team = con.execute("SELECT * FROM teams WHERE id = ?", (team_id,)).fetchone()
    if not team:
        raise GameError("队伍不存在。", 404)
    run = get_or_create_run(con, team_id)
    current = now_ts()
    run = _apply_cutoff(con, settings, run, current)
    answer_cooldown_until = team_answer_cooldown_until(con, team_id)

    attempts = _attempts(con, team_id)
    story_by_id = {
        checkpoint["id"]: checkpoint.get("story")
        for checkpoint in settings.checkpoints
        if checkpoint["kind"] == "mandatory"
    }
    story_assignment = _story_assignment(settings, team["team_code"])
    checkpoint_states = []
    rejected_alerts = []
    for checkpoint in settings.checkpoints:
        attempt = attempts.get(checkpoint["id"])
        cooldown_until = float(attempt["cooldown_until"] or 0) if attempt else 0
        photo = None
        if attempt and attempt["latest_photo_id"]:
            photo = con.execute(
                "SELECT id, status, uploaded_at, reviewed_at, rejection_reason, rejection_note FROM photo_submissions WHERE id = ?",
                (attempt["latest_photo_id"],),
            ).fetchone()
        story_available = bool(
            attempt
            and attempt["story_revealed"]
            and (
                attempt["latest_photo_id"]
                or attempt["photo_status"] == "paper_approved"
                or attempt["points_awarded"] > 0
            )
        )
        assigned_story_id = story_assignment.get(checkpoint["id"])
        state = {
            "id": checkpoint["id"],
            "kind": checkpoint["kind"],
            "title": checkpoint["title"],
            "location_hint": checkpoint.get("location_hint", ""),
            "prompt": checkpoint["prompt"],
            "images": public_content_images(checkpoint),
            "points": checkpoint["points"],
            "answer_correct": bool(attempt and attempt["answer_correct"]),
            "cooldown_until": cooldown_until or None,
            "cooldown_remaining": max(0, int(cooldown_until - current + 0.999)),
            "photo_status": attempt["photo_status"] if attempt else "none",
            "abandoned": bool(attempt and attempt["abandoned"]),
            "completed": bool(attempt and attempt["points_awarded"] > 0),
            "points_awarded": int(attempt["points_awarded"] if attempt else 0),
            "story_id": assigned_story_id if story_available else None,
            "story": story_by_id.get(assigned_story_id) if story_available else None,
            "photo": dict(photo) if photo else None,
        }
        if state["photo_status"] == "rejected":
            rejected_alerts.append(
                {
                    "checkpoint_id": checkpoint["id"],
                    "title": checkpoint["title"],
                    "reason": state["photo"]["rejection_reason"] if state["photo"] else "合照未通过",
                    "note": state["photo"]["rejection_note"] if state["photo"] else "",
                }
            )
        checkpoint_states.append(state)

    activity_rows = {
        row["activity_id"]: row
        for row in con.execute("SELECT * FROM activity_results WHERE team_id = ?", (team_id,)).fetchall()
    }
    activity_todo_rows = {
        row["activity_id"]: row
        for row in con.execute("SELECT * FROM activity_todos WHERE team_id = ?", (team_id,)).fetchall()
    }
    activities = []
    for activity in settings.activities:
        result = activity_rows.get(activity["id"])
        todo = activity_todo_rows.get(activity["id"])
        public = {
            key: value
            for key, value in activity.items()
            if key not in {"answer", "images"}
        }
        public["images"] = public_content_images(activity)
        public.update(
            {
                "completed": bool(result),
                "todo_checked": bool(result or (todo and todo["checked"])),
                "todo_updated_at": todo["updated_at"] if todo else None,
                "points_awarded": int(result["points"] if result else 0),
                "recorded_at": result["created_at"] if result else None,
            }
        )
        activities.append(public)

    story_rows = {
        row["kind"]: row
        for row in con.execute("SELECT * FROM story_results WHERE team_id = ?", (team_id,)).fetchall()
    }
    stories_revealed = [item for item in checkpoint_states if item["kind"] == "mandatory" and item["story"]]
    story_state = {}
    for kind, points in (("order", settings.data["story"]["order_points"]), ("easter", settings.data["story"]["easter_points"])):
        row = story_rows.get(kind)
        cooldown_until = float(row["cooldown_until"] or 0) if row else 0
        story_state[kind] = {
            "unlocked": len(stories_revealed) == 6,
            "completed": bool(row and row["completed"]),
            "attempts": int(row["attempts"] if row else 0),
            "cooldown_until": cooldown_until or None,
            "cooldown_remaining": max(0, int(cooldown_until - current + 0.999)),
            "points": points,
        }

    story_cards = [
        {"id": item["story_id"], "title": item["title"], "text": item["story"]}
        for item in checkpoint_states
        if item["kind"] == "mandatory" and item["story"]
    ]
    # A stable team-specific shuffle keeps the puzzle order hidden while making
    # refreshes predictable for a team. The canonical order stays server-only.
    story_cards.sort(
        key=lambda item: hashlib.sha256(f"{team['team_code']}:{item['id']}".encode()).hexdigest()
    )

    blockers = finish_blockers(con, settings, team_id)
    test_window = field_test_window(con, team_id, current)
    results_published = get_meta(con, "results_published", "0") == "1"
    personal_result = None
    if results_published:
        personal_result = next(
            (item for item in ranking(con, settings) if item["team_id"] == team_id),
            None,
        )
    return {
        "server_time": current,
        "event": public_event(settings),
        "gate": get_meta(con, "event_gate", settings.event.get("gate_default", "setup")),
        "field_test": {
            "active": test_window["active"],
            "until": test_window["until"] if test_window["active"] else None,
            "remaining_seconds": test_window["remaining_seconds"],
        },
        "team": {
            "code": team["team_code"],
            "name": team["name"],
            "members": json.loads(team["members_json"]),
        },
        "run": {
            "status": run["status"],
            "started_at": run["started_at"],
            "finished_at": run["finished_at"],
            "timed_out_at": run["timed_out_at"],
            "duration_seconds": _duration_seconds(con, settings, run, current),
        },
        "score": confirmed_score(con, team_id),
        "max_score": 36,
        "answer_cooldown": {
            "until": answer_cooldown_until or None,
            "remaining": max(0, int(answer_cooldown_until - current + 0.999)),
        },
        "checkpoints": checkpoint_states,
        "activities": activities,
        "story": {
            "cards": story_cards,
            **story_state,
        },
        "finish": {
            "allowed": run["status"] == "running"
            and not blockers
            and event_open_for_actions(con, settings, team_id),
            "blockers": blockers,
        },
        "alerts": rejected_alerts,
        "results_published": results_published,
        "personal_result": personal_result,
    }


def ranking(con: sqlite3.Connection, settings: Settings) -> list[dict[str, Any]]:
    current = now_ts()
    rows = []
    for team in con.execute("SELECT * FROM teams ORDER BY team_code").fetchall():
        run = get_or_create_run(con, team["id"])
        run = _apply_cutoff(con, settings, run, current)
        score = confirmed_score(con, team["id"])
        duration = _duration_seconds(con, settings, run, current)
        finished = run["status"] == "finished"
        rows.append(
            {
                "team_id": team["id"],
                "team_code": team["team_code"],
                "team_name": team["name"],
                "finished": finished,
                "status": run["status"],
                "score": score,
                "duration_seconds": duration,
                "started_at": run["started_at"],
                "finished_at": run["finished_at"],
            }
        )
    rows.sort(key=lambda item: (not item["finished"], -item["score"], item["duration_seconds"] if item["duration_seconds"] is not None else 10**9, item["team_code"]))
    previous_key = None
    previous_rank = 0
    for index, item in enumerate(rows, 1):
        key = (item["finished"], item["score"], item["duration_seconds"])
        if key != previous_key:
            previous_rank = index
            previous_key = key
        item["rank"] = previous_rank
    return rows


def start_run(con: sqlite3.Connection, settings: Settings, team_id: int, token: str, operation_id: str) -> None:
    if not verify_signed_value(settings, "start", settings.event["id"], token):
        raise GameError("起点二维码无效，请扫描现场正式二维码。", 403)
    if not event_open_for_actions(con, settings, team_id):
        raise GameError("活动尚未开放起跑，请听从现场工作人员安排。", 409)
    run = get_or_create_run(con, team_id)
    if run["status"] == "finished":
        raise GameError("本队已经完成比赛。", 409)
    if run["status"] == "running":
        return
    now = now_ts()
    con.execute(
        """
        UPDATE team_runs
        SET status = 'running', started_at = COALESCE(started_at, ?), finished_at = NULL,
            timed_out_at = NULL, start_operation_id = ?, updated_at = ?
        WHERE team_id = ?
        """,
        (now, operation_id, now, team_id),
    )
    audit(con, "team", str(team_id), "start_run", "team", str(team_id), {"operation_id": operation_id})


def finish_run(
    con: sqlite3.Connection,
    settings: Settings,
    team_id: int,
    token: str,
    operation_id: str,
) -> str:
    if not verify_signed_value(settings, "finish", settings.event["id"], token):
        raise GameError("终点二维码无效，请扫描现场正式二维码。", 403)
    run = get_or_create_run(con, team_id)
    if run["status"] == "finished":
        return "finished"
    if run["status"] == "timed_out":
        return "timed_out"
    if run["status"] != "running":
        raise GameError("当前队伍不在比赛中。", 409)
    current = now_ts()
    if (
        not settings.event.get("testing_mode")
        and not field_test_window(con, team_id, current)["active"]
        and current >= settings.end_at.timestamp()
    ):
        now = current
        con.execute(
            "UPDATE team_runs SET status = 'timed_out', timed_out_at = ?, updated_at = ? WHERE team_id = ?",
            (settings.end_at.timestamp(), now, team_id),
        )
        audit(
            con,
            "system",
            "noon-cutoff",
            "run_timed_out",
            "team",
            str(team_id),
            {"finish_scan_operation_id": operation_id},
        )
        return "timed_out"
    if not event_open_for_actions(con, settings, team_id):
        raise GameError("活动当前未开放停表，请联系总控。", 409)
    blockers = finish_blockers(con, settings, team_id)
    if blockers:
        raise GameError("还有项目没有处理完，暂时不能停表。", 409, {"blockers": blockers})
    now = now_ts()
    con.execute(
        "UPDATE team_runs SET status = 'finished', finished_at = ?, finish_operation_id = ?, updated_at = ? WHERE team_id = ?",
        (now, operation_id, now, team_id),
    )
    audit(con, "team", str(team_id), "finish_run", "team", str(team_id), {"operation_id": operation_id})
    return "finished"


def submit_checkpoint_answer(
    con: sqlite3.Connection,
    settings: Settings,
    team_id: int,
    checkpoint_id: str,
    answer: str,
) -> dict[str, Any]:
    require_running(con, settings, team_id)
    checkpoint = checkpoint_by_id(settings, checkpoint_id)
    now = now_ts()
    row = con.execute(
        "SELECT * FROM checkpoint_attempts WHERE team_id = ? AND checkpoint_id = ?",
        (team_id, checkpoint_id),
    ).fetchone()
    if row and row["answer_correct"]:
        return {"correct": True, "already_completed": bool(row["points_awarded"]), "message": "这个答案已经通过。"}
    require_team_answer_ready(con, team_id, now)

    correct = answer_matches(checkpoint["answer"], answer)
    cooldown = None if correct else now + int(settings.event.get("wrong_answer_cooldown_seconds", 15))
    con.execute(
        """
        INSERT INTO checkpoint_attempts(
            team_id, checkpoint_id, answer_correct, answer_correct_at, cooldown_until,
            story_revealed, photo_status, abandoned, points_awarded, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, 'none', 0, 0, ?)
        ON CONFLICT(team_id, checkpoint_id) DO UPDATE SET
            answer_correct = excluded.answer_correct,
            answer_correct_at = CASE WHEN excluded.answer_correct = 1 THEN excluded.answer_correct_at ELSE checkpoint_attempts.answer_correct_at END,
            cooldown_until = excluded.cooldown_until,
            story_revealed = MAX(checkpoint_attempts.story_revealed, excluded.story_revealed),
            abandoned = CASE WHEN excluded.answer_correct = 1 THEN 0 ELSE checkpoint_attempts.abandoned END,
            updated_at = excluded.updated_at
        """,
        (team_id, checkpoint_id, int(correct), now if correct else None, cooldown, 0, now),
    )
    audit(
        con,
        "team",
        str(team_id),
        "checkpoint_answer_correct" if correct else "checkpoint_answer_wrong",
        "checkpoint",
        checkpoint_id,
        {},
    )
    if correct:
        return {"correct": True, "message": "答案正确！请上传这一点位的全队合照。"}
    cooldown_seconds = int(settings.event.get("wrong_answer_cooldown_seconds", 15))
    return {
        "correct": False,
        "message": f"答案暂未通过，全队所有题目将冷却{cooldown_seconds}秒。",
        "cooldown_scope": "team",
        "cooldown_until": cooldown,
        "cooldown_remaining": cooldown_seconds,
    }


def register_photo(
    con: sqlite3.Connection,
    settings: Settings,
    team_id: int,
    checkpoint_id: str,
    saved: Any,
) -> int:
    require_running(con, settings, team_id)
    checkpoint = checkpoint_by_id(settings, checkpoint_id)
    attempt = con.execute(
        "SELECT * FROM checkpoint_attempts WHERE team_id = ? AND checkpoint_id = ?",
        (team_id, checkpoint_id),
    ).fetchone()
    if not attempt or not attempt["answer_correct"]:
        raise GameError("请先答对这个点位的观察题。", 409)
    if attempt["photo_status"] == "approved":
        raise GameError("这个点位已经审核通过，无需重复上传。", 409)
    if attempt["photo_status"] == "pending":
        raise GameError("上一张合照仍在审核，请等待结果。", 409)
    row = con.execute(
        "SELECT COALESCE(MAX(version), 0) AS version FROM photo_submissions WHERE team_id = ? AND checkpoint_id = ?",
        (team_id, checkpoint_id),
    ).fetchone()
    version = int(row["version"]) + 1
    now = now_ts()
    cursor = con.execute(
        """
        INSERT INTO photo_submissions(
            team_id, checkpoint_id, version, storage_name, mime_type, byte_size,
            width, height, status, uploaded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
        """,
        (
            team_id,
            checkpoint_id,
            version,
            saved.storage_name,
            saved.mime_type,
            saved.byte_size,
            saved.width,
            saved.height,
            now,
        ),
    )
    photo_id = int(cursor.lastrowid)
    con.execute(
        """
        UPDATE checkpoint_attempts
        SET photo_status = 'pending', latest_photo_id = ?, abandoned = 0,
            story_revealed = CASE WHEN ? = 'mandatory' THEN 1 ELSE story_revealed END,
            points_awarded = 0, completed_at = NULL, updated_at = ?
        WHERE team_id = ? AND checkpoint_id = ?
        """,
        (photo_id, checkpoint["kind"], now, team_id, checkpoint_id),
    )
    audit(con, "team", str(team_id), "photo_upload", "photo", str(photo_id), {"checkpoint_id": checkpoint_id, "version": version})
    return photo_id


def review_photo(
    con: sqlite3.Connection,
    settings: Settings,
    photo_id: int,
    decision: str,
    reviewer_id: str,
    reason: str = "",
    note: str = "",
    require_claim: bool = False,
) -> None:
    photo = con.execute("SELECT * FROM photo_submissions WHERE id = ?", (photo_id,)).fetchone()
    if not photo:
        raise GameError("没有找到这张合照。", 404)
    if photo["status"] != "pending":
        raise GameError("这张合照已经处理，不能重复审核。", 409)
    now = now_ts()
    claim_is_current = (
        photo["claimed_by"] == reviewer_id
        and float(photo["claimed_at"] or 0) > now - REVIEW_ASSIGNMENT_LEASE_SECONDS
    )
    if require_claim and not claim_is_current:
        raise GameError("这张合照已不在你的当前任务中，请等待系统重新分配。", 409)
    if decision not in {"approve", "reject"}:
        raise GameError("审核决定无效。")
    if decision == "reject" and reason not in settings.data.get("review_reasons", []):
        raise GameError("请选择有效的驳回原因。")
    status = "approved" if decision == "approve" else "rejected"
    con.execute(
        """
        UPDATE photo_submissions
        SET status = ?, reviewed_at = ?, reviewed_by = ?, rejection_reason = ?, rejection_note = ?
        WHERE id = ?
        """,
        (status, now, reviewer_id, reason or None, note.strip() or None, photo_id),
    )
    checkpoint = checkpoint_by_id(settings, photo["checkpoint_id"])
    if decision == "approve":
        con.execute(
            """
            UPDATE checkpoint_attempts
            SET photo_status = 'approved', points_awarded = ?, completed_at = ?, updated_at = ?
            WHERE team_id = ? AND checkpoint_id = ? AND latest_photo_id = ?
            """,
            (checkpoint["points"], now, now, photo["team_id"], photo["checkpoint_id"], photo_id),
        )
    else:
        con.execute(
            """
            UPDATE checkpoint_attempts
            SET photo_status = 'rejected', points_awarded = 0, completed_at = NULL, updated_at = ?
            WHERE team_id = ? AND checkpoint_id = ? AND latest_photo_id = ?
            """,
            (now, photo["team_id"], photo["checkpoint_id"], photo_id),
        )
    audit(
        con,
        "reviewer",
        reviewer_id,
        f"photo_{status}",
        "photo",
        str(photo_id),
        {"checkpoint_id": photo["checkpoint_id"], "reason": reason, "note": note},
    )


def abandon_hidden(con: sqlite3.Connection, settings: Settings, team_id: int, checkpoint_id: str) -> None:
    require_running(con, settings, team_id)
    checkpoint = checkpoint_by_id(settings, checkpoint_id)
    if checkpoint["kind"] != "hidden":
        raise GameError("必过点不能放弃。", 409)
    attempt = con.execute(
        "SELECT * FROM checkpoint_attempts WHERE team_id = ? AND checkpoint_id = ?",
        (team_id, checkpoint_id),
    ).fetchone()
    if not attempt:
        return
    if attempt["points_awarded"] > 0:
        raise GameError("已通过的隐藏点不能放弃。", 409)
    now = now_ts()
    if attempt["latest_photo_id"]:
        con.execute(
            "UPDATE photo_submissions SET status = 'abandoned', reviewed_at = ? WHERE id = ? AND status IN ('pending', 'rejected')",
            (now, attempt["latest_photo_id"]),
        )
    con.execute(
        """
        UPDATE checkpoint_attempts
        SET abandoned = 1, photo_status = 'abandoned', points_awarded = 0, completed_at = NULL, updated_at = ?
        WHERE team_id = ? AND checkpoint_id = ?
        """,
        (now, team_id, checkpoint_id),
    )
    audit(con, "team", str(team_id), "hidden_abandon", "checkpoint", checkpoint_id, {})


def submit_story_result(
    con: sqlite3.Connection,
    settings: Settings,
    team_id: int,
    kind: str,
    value: Any,
) -> dict[str, Any]:
    require_running(con, settings, team_id)
    if kind not in {"order", "easter"}:
        raise GameError("终章项目无效。")
    attempts = _attempts(con, team_id)
    mandatory = [item["id"] for item in settings.checkpoints if item["kind"] == "mandatory"]
    if not all(attempts.get(item) and attempts[item]["answer_correct"] for item in mandatory):
        raise GameError("集齐六段剧情后才能提交终章加分。", 409)
    now = now_ts()
    row = con.execute("SELECT * FROM story_results WHERE team_id = ? AND kind = ?", (team_id, kind)).fetchone()
    if row and row["completed"]:
        return {"correct": True, "message": "这项加分已经获得。"}
    require_team_answer_ready(con, team_id, now)
    if kind == "order":
        correct = list(value or []) == list(settings.data["story"]["correct_order"])
        points = int(settings.data["story"]["order_points"])
    else:
        correct = normalize_answer(value) in {normalize_answer(item) for item in settings.data["story"]["easter_answer"]}
        points = int(settings.data["story"]["easter_points"])
    cooldown = None if correct else now + int(settings.event.get("wrong_answer_cooldown_seconds", 15))
    con.execute(
        """
        INSERT INTO story_results(team_id, kind, completed, attempts, cooldown_until, points_awarded, completed_at, updated_at)
        VALUES (?, ?, ?, 1, ?, ?, ?, ?)
        ON CONFLICT(team_id, kind) DO UPDATE SET
            completed = excluded.completed,
            attempts = story_results.attempts + 1,
            cooldown_until = excluded.cooldown_until,
            points_awarded = CASE WHEN excluded.completed = 1 THEN excluded.points_awarded ELSE story_results.points_awarded END,
            completed_at = CASE WHEN excluded.completed = 1 THEN excluded.completed_at ELSE story_results.completed_at END,
            updated_at = excluded.updated_at
        """,
        (team_id, kind, int(correct), cooldown, points if correct else 0, now if correct else None, now),
    )
    audit(con, "team", str(team_id), f"story_{kind}_{'correct' if correct else 'wrong'}", "story", kind, {})
    cooldown_seconds = int(settings.event.get("wrong_answer_cooldown_seconds", 15))
    return {
        "correct": correct,
        "message": "加分成功！" if correct else f"还没有拼对，全队所有题目将冷却{cooldown_seconds}秒。",
        "cooldown_scope": None if correct else "team",
        "cooldown_until": cooldown,
        "cooldown_remaining": 0 if correct else cooldown_seconds,
    }


def review_queue(con: sqlite3.Connection, settings: Settings) -> list[dict[str, Any]]:
    current = now_ts()
    rows = con.execute(
        """
        SELECT photos.*, teams.team_code, teams.name AS team_name
        FROM photo_submissions AS photos
        JOIN teams ON teams.id = photos.team_id
        WHERE photos.status = 'pending' AND photos.deleted_at IS NULL
        ORDER BY photos.uploaded_at ASC
        """
    ).fetchall()
    checkpoints = {item["id"]: item for item in settings.checkpoints}
    return [
        {
            "id": row["id"],
            "team_code": row["team_code"],
            "team_name": row["team_name"],
            "checkpoint_id": row["checkpoint_id"],
            "checkpoint_title": checkpoints[row["checkpoint_id"]]["title"],
            "version": row["version"],
            "uploaded_at": row["uploaded_at"],
            "age_seconds": max(0, int(current - row["uploaded_at"])),
            "over_target": current - row["uploaded_at"] > int(settings.event.get("photo_review_target_seconds", 120)),
            "claimed_by": row["claimed_by"],
            "claimed_at": row["claimed_at"],
            "claim_expired": bool(
                row["claimed_by"]
                and float(row["claimed_at"] or 0) <= current - REVIEW_ASSIGNMENT_LEASE_SECONDS
            ),
            "photo_url": f"/api/photos/{row['id']}",
        }
        for row in rows
    ]


def reviewer_assignment(
    con: sqlite3.Connection,
    settings: Settings,
    reviewer_id: str,
    paused: bool = False,
    lease_seconds: int = REVIEW_ASSIGNMENT_LEASE_SECONDS,
) -> dict[str, Any]:
    """Renew one review lease or atomically assign the oldest available photo."""
    current = now_ts()
    stale_before = current - lease_seconds

    expired = con.execute(
        """
        SELECT id, claimed_by
        FROM photo_submissions
        WHERE status = 'pending' AND deleted_at IS NULL
          AND claimed_by IS NOT NULL
          AND COALESCE(claimed_at, 0) <= ?
        ORDER BY uploaded_at, id
        """,
        (stale_before,),
    ).fetchall()
    for row in expired:
        changed = con.execute(
            """
            UPDATE photo_submissions
            SET claimed_by = NULL, claimed_at = NULL
            WHERE id = ? AND status = 'pending' AND claimed_by = ?
              AND COALESCE(claimed_at, 0) <= ?
            """,
            (row["id"], row["claimed_by"], stale_before),
        ).rowcount
        if changed:
            audit(
                con,
                "system",
                "review_assignment",
                "photo_assignment_expired",
                "photo",
                str(row["id"]),
                {"previous_reviewer": row["claimed_by"], "lease_seconds": lease_seconds},
            )

    owned = con.execute(
        """
        SELECT id
        FROM photo_submissions
        WHERE status = 'pending' AND deleted_at IS NULL AND claimed_by = ?
        ORDER BY uploaded_at, id
        """,
        (reviewer_id,),
    ).fetchall()

    assignment_id: int | None = None
    if paused:
        for row in owned:
            changed = con.execute(
                """
                UPDATE photo_submissions
                SET claimed_by = NULL, claimed_at = NULL
                WHERE id = ? AND status = 'pending' AND claimed_by = ?
                """,
                (row["id"], reviewer_id),
            ).rowcount
            if changed:
                audit(
                    con,
                    "reviewer",
                    reviewer_id,
                    "photo_assignment_released",
                    "photo",
                    str(row["id"]),
                    {"reason": "paused"},
                )
    else:
        if owned:
            assignment_id = int(owned[0]["id"])
            con.execute(
                """
                UPDATE photo_submissions SET claimed_at = ?
                WHERE id = ? AND status = 'pending' AND claimed_by = ?
                """,
                (current, assignment_id, reviewer_id),
            )
            # Repair any legacy state in which one reviewer held more than one photo.
            for row in owned[1:]:
                changed = con.execute(
                    """
                    UPDATE photo_submissions
                    SET claimed_by = NULL, claimed_at = NULL
                    WHERE id = ? AND status = 'pending' AND claimed_by = ?
                    """,
                    (row["id"], reviewer_id),
                ).rowcount
                if changed:
                    audit(
                        con,
                        "system",
                        "review_assignment",
                        "photo_assignment_deduplicated",
                        "photo",
                        str(row["id"]),
                        {"reviewer": reviewer_id},
                    )
        else:
            candidate = con.execute(
                """
                SELECT id
                FROM photo_submissions
                WHERE status = 'pending' AND deleted_at IS NULL AND claimed_by IS NULL
                ORDER BY uploaded_at, id
                LIMIT 1
                """
            ).fetchone()
            if candidate:
                assignment_id = int(candidate["id"])
                changed = con.execute(
                    """
                    UPDATE photo_submissions
                    SET claimed_by = ?, claimed_at = ?
                    WHERE id = ? AND status = 'pending' AND claimed_by IS NULL
                    """,
                    (reviewer_id, current, assignment_id),
                ).rowcount
                if changed:
                    audit(
                        con,
                        "reviewer",
                        reviewer_id,
                        "photo_auto_assigned",
                        "photo",
                        str(assignment_id),
                        {"lease_seconds": lease_seconds},
                    )
                else:
                    assignment_id = None

    queue = review_queue(con, settings)
    assignment = next((item for item in queue if item["id"] == assignment_id), None)
    return {
        "assignment": assignment,
        "paused": paused,
        "lease_seconds": lease_seconds,
        "total_pending": len(queue),
        "waiting_count": sum(1 for item in queue if not item["claimed_by"]),
        "active_assignments": sum(1 for item in queue if item["claimed_by"] and not item["claim_expired"]),
    }


def admin_dashboard(con: sqlite3.Connection, settings: Settings) -> dict[str, Any]:
    board = ranking(con, settings)
    pending = review_queue(con, settings)
    test_window = field_test_window(con)
    recent_audit = [
        {
            **dict(row),
            "detail": json.loads(row["detail_json"]),
        }
        for row in con.execute("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 30").fetchall()
    ]
    return {
        "gate": get_meta(con, "event_gate", settings.event.get("gate_default", "setup")),
        "field_test": test_window,
        "results_published": get_meta(con, "results_published", "0") == "1",
        "team_count": len(board),
        "running_count": sum(1 for row in board if row["status"] == "running"),
        "finished_count": sum(1 for row in board if row["finished"]),
        "pending_photos": len(pending),
        "oldest_pending_seconds": pending[0]["age_seconds"] if pending else 0,
        "activities": [
            {"id": item["id"], "title": item["title"], "kind": item["kind"]}
            for item in settings.activities
        ],
        "checkpoints": [
            {"id": item["id"], "title": item["title"], "kind": item["kind"]}
            for item in settings.checkpoints
        ],
        "ranking": board,
        "recent_audit": recent_audit,
    }


def correct_activity_score(
    con: sqlite3.Connection,
    settings: Settings,
    team_code: str,
    activity_id: str,
    points: int,
    reason: str,
    admin_id: str,
) -> str:
    team = con.execute("SELECT * FROM teams WHERE team_code = ?", (team_code,)).fetchone()
    activity = activity_by_id(settings, activity_id)
    if not team:
        raise GameError("没有找到这支队伍。", 404)
    allowed = {int(activity["points_success"]), int(activity["points_fallback"])}
    if points not in allowed:
        raise GameError("纠错后的项目分数只能是1分或2分。")
    if not reason.strip():
        raise GameError("纠错必须填写纸面记录或核查原因。")
    existing = con.execute(
        "SELECT * FROM activity_results WHERE team_id = ? AND activity_id = ?",
        (team["id"], activity_id),
    ).fetchone()
    if not existing:
        raise GameError("这个项目尚未按纸面盖章记录补录。", 409)
    old_points = int(existing["points"])
    now = now_ts()
    con.execute(
        """
        UPDATE activity_results
        SET points = ?, corrected_at = ?, correction_reason = ?
        WHERE id = ?
        """,
        (points, now, reason.strip(), existing["id"]),
    )
    audit(
        con,
        "admin",
        admin_id,
        "activity_score_correction",
        "activity_result",
        str(existing["id"]),
        {
            "team_code": team_code,
            "activity_id": activity_id,
            "old_points": old_points,
            "new_points": points,
            "reason": reason.strip(),
        },
    )
    return f"已将{team['name']}的“{activity['title']}”从 {old_points} 分改为 {points} 分。"


def backfill_checkpoint_score(
    con: sqlite3.Connection,
    settings: Settings,
    team_code: str,
    checkpoint_id: str,
    reason: str,
    admin_id: str,
) -> str:
    team = con.execute("SELECT * FROM teams WHERE team_code = ?", (team_code,)).fetchone()
    checkpoint = checkpoint_by_id(settings, checkpoint_id)
    if not team:
        raise GameError("没有找到这支队伍。", 404)
    if not reason.strip():
        raise GameError("纸面点位补录必须填写记录与签字核查原因。")
    existing = con.execute(
        "SELECT * FROM checkpoint_attempts WHERE team_id = ? AND checkpoint_id = ?",
        (team["id"], checkpoint_id),
    ).fetchone()
    if existing and existing["points_awarded"] > 0:
        raise GameError("这个点位已经通过，不能重复补录。", 409)
    now = now_ts()
    if existing and existing["latest_photo_id"]:
        con.execute(
            """
            UPDATE photo_submissions
            SET status = 'paper_resolved', reviewed_at = ?, reviewed_by = ?
            WHERE id = ? AND status IN ('pending', 'rejected')
            """,
            (now, f"admin:{admin_id}", existing["latest_photo_id"]),
        )
    con.execute(
        """
        INSERT INTO checkpoint_attempts(
            team_id, checkpoint_id, answer_correct, answer_correct_at,
            cooldown_until, story_revealed, photo_status, abandoned,
            points_awarded, completed_at, updated_at
        ) VALUES (?, ?, 1, ?, NULL, ?, 'paper_approved', 0, ?, ?, ?)
        ON CONFLICT(team_id, checkpoint_id) DO UPDATE SET
            answer_correct = 1,
            answer_correct_at = COALESCE(checkpoint_attempts.answer_correct_at, excluded.answer_correct_at),
            cooldown_until = NULL,
            story_revealed = MAX(checkpoint_attempts.story_revealed, excluded.story_revealed),
            photo_status = 'paper_approved',
            abandoned = 0,
            points_awarded = excluded.points_awarded,
            completed_at = excluded.completed_at,
            updated_at = excluded.updated_at
        """,
        (
            team["id"],
            checkpoint_id,
            now,
            int(checkpoint["kind"] == "mandatory"),
            int(checkpoint["points"]),
            now,
            now,
        ),
    )
    audit(
        con,
        "admin",
        admin_id,
        "checkpoint_paper_backfill",
        "checkpoint",
        checkpoint_id,
        {"team_code": team_code, "points": checkpoint["points"], "reason": reason.strip()},
    )
    return f"已按纸面记录为{team['name']}补录“{checkpoint['title']}” {checkpoint['points']} 分。"


def backfill_activity_score(
    con: sqlite3.Connection,
    settings: Settings,
    team_code: str,
    activity_id: str,
    points: int,
    reason: str,
    admin_id: str,
    operation_id: str,
) -> str:
    team = con.execute("SELECT * FROM teams WHERE team_code = ?", (team_code,)).fetchone()
    activity = activity_by_id(settings, activity_id)
    if not team:
        raise GameError("没有找到这支队伍。", 404)
    allowed = {int(activity["points_success"]), int(activity["points_fallback"])}
    if points not in allowed:
        raise GameError("纸面项目分数只能是1分或2分。")
    if not reason.strip():
        raise GameError("纸面项目补录必须填写记录与签字核查原因。")
    if con.execute(
        "SELECT 1 FROM activity_results WHERE team_id = ? AND activity_id = ?",
        (team["id"], activity_id),
    ).fetchone():
        raise GameError("这个项目已经补录；如纸面记录有误请使用盖章成绩纠错。", 409)
    now = now_ts()
    con.execute(
        """
        INSERT INTO activity_results(
            team_id, activity_id, points, staff_role, staff_nickname,
            operation_id, created_at, correction_reason
        ) VALUES (?, ?, ?, 'admin-paper', ?, ?, ?, ?)
        """,
        (team["id"], activity_id, points, admin_id, operation_id, now, reason.strip()),
    )
    audit(
        con,
        "admin",
        admin_id,
        "activity_paper_backfill",
        "activity",
        activity_id,
        {"team_code": team_code, "points": points, "reason": reason.strip()},
    )
    return f"已按纸面记录为{team['name']}补录“{activity['title']}” {points} 分。"
