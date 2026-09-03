from __future__ import annotations

import io
import json
import time

from PIL import Image

from conftest import login_admin, write_json
from orientation.db import transaction
from orientation.game import confirmed_score
from orientation.uploads import photo_path, save_photo


def test_roster_import_is_atomic_idempotent_and_backfillable(app):
    admin = app.test_client()
    bootstrap = login_admin(admin)
    csrf = bootstrap["session"]["csrf_token"]
    roster = (
        "team_code,team_name,captain_student_id,captain_phone,members\n"
        "R01,新队一,1001,13900000001,甲|乙|丙\n"
        "R02,新队二,1002,13900000002,丁|戊|己\n"
    ).encode()

    def upload():
        return admin.post(
            "/api/admin/teams/import",
            data={"file": (io.BytesIO(roster), "teams.csv")},
            headers={"X-CSRF-Token": csrf, "X-Operation-Id": "roster-import-001"},
            content_type="multipart/form-data",
        )

    first = upload()
    second = upload()
    assert first.status_code == second.status_code == 200
    assert first.get_json() == second.get_json()
    settings = app.config["SETTINGS"]
    with transaction(settings) as con:
        codes = [row["team_code"] for row in con.execute("SELECT team_code FROM teams ORDER BY team_code")]
        operation_count = con.execute(
            "SELECT COUNT(*) AS count FROM operations WHERE operation_id='roster-import-001'"
        ).fetchone()["count"]
    assert codes == ["R01", "R02"]
    assert operation_count == 1

    blocked_finish = write_json(
        admin,
        "/api/admin/runs/R01/backfill",
        csrf,
        "backfill-blocked-r01",
        {
            "started_at": "2026-09-06T09:05:00+08:00",
            "finished_at": "2026-09-06T10:05:00+08:00",
            "reason": "断网纸质记录，现场负责人已签字",
        },
    )
    assert blocked_finish.status_code == 409
    assert len(blocked_finish.get_json()["blockers"]) == 6

    for checkpoint_id in ("M1", "M2", "M3", "M4", "M5", "M6"):
        point = write_json(
            admin,
            "/api/admin/checkpoints/backfill",
            csrf,
            f"paper-point-{checkpoint_id.lower()}",
            {
                "team_code": "R01",
                "checkpoint_id": checkpoint_id,
                "reason": "断网手册与工作人员签字核对一致",
            },
        )
        assert point.status_code == 200, point.get_json()
    activity = write_json(
        admin,
        "/api/admin/activity-results/backfill",
        csrf,
        "paper-activity-g1",
        {
            "team_code": "R01",
            "activity_id": "G1",
            "points": 2,
            "reason": "断网手册与游戏岗位签字核对一致",
        },
    )
    assert activity.status_code == 200, activity.get_json()

    backfill = write_json(
        admin,
        "/api/admin/runs/R01/backfill",
        csrf,
        "backfill-run-r01",
        {
            "started_at": "2026-09-06T09:05:00+08:00",
            "finished_at": "2026-09-06T10:05:00+08:00",
            "reason": "断网纸质记录，现场负责人已签字",
        },
    )
    assert backfill.status_code == 200, backfill.get_json()
    detail = admin.get("/api/admin/teams/R01").get_json()
    assert detail["state"]["run"]["status"] == "finished"
    assert detail["state"]["run"]["duration_seconds"] == 3600
    assert detail["state"]["score"] == 14


def test_full_score_calculation_is_36(app, settings):
    now = time.time()
    with transaction(settings, immediate=True) as con:
        team_id = con.execute("SELECT id FROM teams WHERE team_code='Y01'").fetchone()["id"]
        for checkpoint in settings.checkpoints:
            con.execute(
                """
                INSERT INTO checkpoint_attempts(
                    team_id, checkpoint_id, answer_correct, answer_correct_at,
                    story_revealed, photo_status, points_awarded, completed_at, updated_at
                ) VALUES (?, ?, 1, ?, ?, 'approved', ?, ?, ?)
                """,
                (
                    team_id,
                    checkpoint["id"],
                    now,
                    int(checkpoint["kind"] == "mandatory"),
                    checkpoint["points"],
                    now,
                    now,
                ),
            )
        for activity in settings.activities:
            con.execute(
                """
                INSERT INTO activity_results(
                    team_id, activity_id, points, staff_role, staff_nickname,
                    operation_id, created_at
                ) VALUES (?, ?, 2, 'pytest', 'pytest', ?, ?)
                """,
                (team_id, activity["id"], f"activity:{activity['id']}", now),
            )
        con.execute(
            "INSERT INTO story_results(team_id,kind,completed,attempts,points_awarded,completed_at,updated_at) VALUES (?,'order',1,1,2,?,?)",
            (team_id, now, now),
        )
        con.execute(
            "INSERT INTO story_results(team_id,kind,completed,attempts,points_awarded,completed_at,updated_at) VALUES (?,'easter',1,1,1,?,?)",
            (team_id, now, now),
        )
        score = confirmed_score(con, team_id)
    assert score == 36


def test_server_reencodes_photo_without_exif_and_outside_static(app, settings):
    image = Image.new("RGB", (2400, 1800), (21, 119, 107))
    exif = Image.Exif()
    exif[274] = 6
    source = io.BytesIO()
    image.save(source, "JPEG", quality=88, exif=exif)
    saved = save_photo(settings, source.getvalue())
    path = photo_path(settings, saved.storage_name)
    assert path.exists()
    assert settings.root / "static" not in path.parents
    assert max(saved.width, saved.height) <= 1600
    assert saved.byte_size <= 2 * 1024 * 1024
    with Image.open(path) as sanitized:
        assert len(sanitized.getexif()) == 0
