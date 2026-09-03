#!/usr/bin/env python3
"""Disposable 10-team/100-photo rehearsal against the real Flask application."""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from orientation import create_app
from orientation.db import transaction
from orientation.security import sign_value


def image_bytes() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (800, 600), (32, 134, 120)).save(output, "JPEG", quality=88)
    return output.getvalue()


PHOTO_BYTES = image_bytes()


def require_ok(response, context: str):
    if response.status_code >= 400:
        raise RuntimeError(f"{context}: HTTP {response.status_code} {response.get_json()}")
    return response.get_json()


def answer_for(checkpoint: dict) -> str:
    answer = checkpoint["answer"]
    if answer["mode"] == "aliases":
        return str(answer["values"][0])
    return "、".join(str(group).split("|")[0] for group in answer["values"])


def json_write(client, path: str, csrf: str, operation: str, payload: dict | None = None):
    for attempt in range(5):
        response = client.post(
            path,
            json=payload or {},
            headers={"X-CSRF-Token": csrf, "X-Operation-Id": operation},
        )
        if response.status_code != 503:
            return response
        time.sleep(0.04 * (attempt + 1))
    return response


def upload(client, csrf: str, checkpoint_id: str, operation: str):
    for attempt in range(5):
        response = client.post(
            f"/api/team/checkpoints/{checkpoint_id}/photo",
            data={
                "photo": (io.BytesIO(PHOTO_BYTES), f"{checkpoint_id}.jpg"),
                "operation_id": operation,
            },
            headers={"X-CSRF-Token": csrf, "X-Operation-Id": operation},
            content_type="multipart/form-data",
        )
        if response.status_code != 503:
            return response
        time.sleep(0.04 * (attempt + 1))
    return response


def run_rehearsal(source_config: Path, team_count: int) -> dict:
    started_clock = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="orientation-rehearsal-") as temporary:
        root = Path(temporary)
        config = json.loads(source_config.read_text(encoding="utf-8"))
        config["event"]["testing_mode"] = True
        config["event"]["gate_default"] = "open"
        config["event"]["wrong_answer_cooldown_seconds"] = 0
        config["security"]["qr_secret"] = "disposable-rehearsal-secret"
        config["security"]["admin_password"] = "disposable-rehearsal-admin"
        config_path = root / "event.json"
        config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        app = create_app(
            {
                "TESTING": True,
                "CONFIG_PATH": config_path,
                "DB_PATH": root / "rehearsal.sqlite3",
                "UPLOAD_DIR": root / "uploads",
                "SESSION_SECRET": "disposable-rehearsal-session",
            }
        )
        settings = app.config["SETTINGS"]
        teams = [
            {
                "code": f"T{index:02d}",
                "student": f"900000{index:04d}",
                "phone": f"1391000{index:04d}",
            }
            for index in range(1, team_count + 1)
        ]
        with transaction(settings, immediate=True) as con:
            now = time.time()
            for team in teams:
                con.execute(
                    """
                    INSERT INTO teams(
                        team_code, name, captain_student_id, captain_phone,
                        members_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        team["code"],
                        f"演练{team['code']}队",
                        team["student"],
                        team["phone"],
                        json.dumps([f"{team['code']}甲", f"{team['code']}乙", f"{team['code']}丙"], ensure_ascii=False),
                        now,
                        now,
                    ),
                )

        start_token = sign_value(settings, "start", settings.event["id"])

        def first_lap(team: dict):
            client = app.test_client()
            login = require_ok(
                client.post(
                    "/api/team/login",
                    json={"student_id": team["student"], "phone": team["phone"]},
                ),
                f"{team['code']} login",
            )
            csrf = login["session"]["csrf_token"]
            require_ok(
                json_write(
                    client,
                    "/api/team/start",
                    csrf,
                    f"load-start-{team['code']}",
                    {"token": start_token},
                ),
                f"{team['code']} start",
            )
            for checkpoint in settings.checkpoints:
                checkpoint_id = checkpoint["id"]
                require_ok(
                    json_write(
                        client,
                        f"/api/team/checkpoints/{checkpoint_id}/answer",
                        csrf,
                        f"load-answer-{team['code']}-{checkpoint_id}",
                        {"answer": answer_for(checkpoint)},
                    ),
                    f"{team['code']} answer {checkpoint_id}",
                )
                require_ok(
                    upload(
                        client,
                        csrf,
                        checkpoint_id,
                        f"load-photo-{team['code']}-{checkpoint_id}-v1",
                    ),
                    f"{team['code']} photo {checkpoint_id}",
                )

        with ThreadPoolExecutor(max_workers=min(12, team_count)) as pool:
            list(pool.map(first_lap, teams))

        reviewer_role = next(item for item in settings.data["staff_roles"] if item["kind"] == "reviewer")

        def review_until_empty(args):
            reviewer_index, reject_m1 = args
            client = app.test_client()
            login = require_ok(
                client.post(
                    "/api/staff/login",
                    json={"code": reviewer_role["code"], "nickname": f"演练审核{reviewer_index}"},
                ),
                "reviewer login",
            )
            csrf = login["session"]["csrf_token"]
            assignment_number = 0
            while True:
                assignment = require_ok(
                    json_write(
                        client,
                        "/api/review/assignment",
                        csrf,
                        f"load-assignment-{reviewer_index}-{assignment_number}",
                        {"paused": False},
                    ),
                    f"auto assignment for reviewer {reviewer_index}",
                )["assignment"]
                if not assignment:
                    return
                assignment_number += 1
                photo = assignment
                photo_id = int(photo["id"])
                decision = "reject" if reject_m1 and photo["checkpoint_id"] == "M1" else "approve"
                payload = {"decision": decision}
                if decision == "reject":
                    payload.update({"reason": "成员不完整", "note": "并发演练重拍"})
                require_ok(
                    json_write(
                        client,
                        f"/api/review/photos/{photo_id}/decision",
                        csrf,
                        f"load-decision-{photo_id}",
                        payload,
                    ),
                    f"review {photo_id}",
                )

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(review_until_empty, [(index + 1, True) for index in range(3)]))

        def reupload_m1(team: dict):
            client = app.test_client()
            login = require_ok(
                client.post(
                    "/api/team/login",
                    json={"student_id": team["student"], "phone": team["phone"]},
                ),
                f"{team['code']} relogin",
            )
            csrf = login["session"]["csrf_token"]
            require_ok(
                upload(client, csrf, "M1", f"load-photo-{team['code']}-M1-v2"),
                f"{team['code']} M1 reupload",
            )

        with ThreadPoolExecutor(max_workers=min(12, team_count)) as pool:
            list(pool.map(reupload_m1, teams))
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(review_until_empty, [(index + 4, False) for index in range(3)]))

        def paper_stamp_lap(activity: dict):
            client = app.test_client()
            login = require_ok(
                client.post(
                    "/api/admin/login",
                    json={
                        "password": config["security"]["admin_password"],
                        "nickname": f"演练盖章表{activity['id']}",
                    },
                ),
                f"admin paper sheet {activity['id']} login",
            )
            csrf = login["session"]["csrf_token"]
            for team in teams:
                require_ok(
                    json_write(
                        client,
                        "/api/admin/activity-results/backfill",
                        csrf,
                        f"load-paper-stamp-{activity['id']}-{team['code']}",
                        {
                            "team_code": team["code"],
                            "activity_id": activity["id"],
                            "points": 2,
                            "reason": f"演练纸面盖章表 {activity['id']} 核对补录",
                        },
                    ),
                    f"paper stamp {activity['id']} backfill {team['code']}",
                )

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(paper_stamp_lap, settings.activities))

        finish_token = sign_value(settings, "finish", settings.event["id"])

        def final_lap(team: dict):
            client = app.test_client()
            login = require_ok(
                client.post(
                    "/api/team/login",
                    json={"student_id": team["student"], "phone": team["phone"]},
                ),
                f"{team['code']} final login",
            )
            csrf = login["session"]["csrf_token"]
            require_ok(
                json_write(
                    client,
                    "/api/team/story/order",
                    csrf,
                    f"load-story-order-{team['code']}",
                    {"order": settings.data["story"]["correct_order"]},
                ),
                f"{team['code']} story order",
            )
            require_ok(
                json_write(
                    client,
                    "/api/team/story/easter",
                    csrf,
                    f"load-story-easter-{team['code']}",
                    {"answer": settings.data["story"]["easter_answer"][0]},
                ),
                f"{team['code']} easter",
            )
            finished = require_ok(
                json_write(
                    client,
                    "/api/team/finish",
                    csrf,
                    f"load-finish-{team['code']}",
                    {"token": finish_token},
                ),
                f"{team['code']} finish",
            )
            if finished["state"]["score"] != 36:
                raise RuntimeError(f"{team['code']} expected 36, got {finished['state']['score']}")

        with ThreadPoolExecutor(max_workers=min(12, team_count)) as pool:
            list(pool.map(final_lap, teams))

        with transaction(settings) as con:
            stats = {
                "teams": con.execute("SELECT COUNT(*) AS n FROM teams").fetchone()["n"],
                "finished": con.execute("SELECT COUNT(*) AS n FROM team_runs WHERE status='finished'").fetchone()["n"],
                "photos": con.execute("SELECT COUNT(*) AS n FROM photo_submissions").fetchone()["n"],
                "pending_photos": con.execute("SELECT COUNT(*) AS n FROM photo_submissions WHERE status='pending'").fetchone()["n"],
                "activity_results": con.execute("SELECT COUNT(*) AS n FROM activity_results").fetchone()["n"],
                "operations": con.execute("SELECT COUNT(*) AS n FROM operations").fetchone()["n"],
                "audit_entries": con.execute("SELECT COUNT(*) AS n FROM audit_logs").fetchone()["n"],
            }
        stats["elapsed_seconds"] = round(time.perf_counter() - started_clock, 2)
        expected_photos = team_count * 10
        if stats["photos"] != expected_photos or stats["pending_photos"] != 0:
            raise RuntimeError(f"photo totals invalid: {stats}")
        if stats["finished"] != team_count or stats["activity_results"] != team_count * 6:
            raise RuntimeError(f"completion totals invalid: {stats}")
        return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a disposable concurrent orientation rehearsal")
    parser.add_argument("--config", type=Path, default=Path("config/event.test.json"))
    parser.add_argument("--teams", type=int, default=10)
    args = parser.parse_args()
    if not 1 <= args.teams <= 30:
        raise SystemExit("--teams must be between 1 and 30")
    print(json.dumps(run_rehearsal(args.config.resolve(), args.teams), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
