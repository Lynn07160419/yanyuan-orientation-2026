from __future__ import annotations

import io
import json
import time
from pathlib import Path

import pytest

from conftest import jpeg_file, login_admin, login_team, write_json
from orientation import create_app
from orientation.db import transaction
from orientation.security import sign_value
from orientation.uploads import photo_path


@pytest.fixture()
def production_app(tmp_path: Path):
    source = Path(__file__).resolve().parents[1] / "config" / "event.test.json"
    config = json.loads(source.read_text(encoding="utf-8"))
    config["event"]["testing_mode"] = False
    config["event"]["gate_default"] = "setup"
    config["event"]["start_at"] = "2099-09-06T09:00:00+08:00"
    config["event"]["end_at"] = "2099-09-06T12:00:00+08:00"
    config_path = tmp_path / "event.json"
    config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    application = create_app(
        {
            "TESTING": True,
            "CONFIG_PATH": config_path,
            "DB_PATH": tmp_path / "production.sqlite3",
            "UPLOAD_DIR": tmp_path / "uploads",
            "SESSION_SECRET": "field-test-session-secret",
        }
    )
    settings = application.config["SETTINGS"]
    with transaction(settings, immediate=True) as con:
        now = time.time()
        for code, name, student, phone in (
            ("T01", "临时测试队", "2600000091", "13900000091"),
            ("Y01", "正式队伍", "2600000092", "13900000092"),
        ):
            con.execute(
                """
                INSERT INTO teams(
                    team_code, name, captain_student_id, captain_phone,
                    members_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (code, name, student, phone, '["甲", "乙", "丙"]', now, now),
            )
    return application


def test_admin_window_only_allows_selected_team_outside_official_time(production_app):
    settings = production_app.config["SETTINGS"]
    admin = production_app.test_client()
    admin_login = login_admin(admin)
    admin_csrf = admin_login["session"]["csrf_token"]

    tester = production_app.test_client()
    tester_login = login_team(tester, "2600000091", "13900000091")
    tester_csrf = tester_login["session"]["csrf_token"]
    official = production_app.test_client()
    official_login = login_team(official, "2600000092", "13900000092")
    official_csrf = official_login["session"]["csrf_token"]
    start_token = sign_value(settings, "start", settings.event["id"])

    blocked = write_json(
        tester,
        "/api/team/start",
        tester_csrf,
        "field-test-start-blocked",
        {"token": start_token},
    )
    assert blocked.status_code == 409

    opened = write_json(
        admin,
        "/api/admin/field-test-window",
        admin_csrf,
        "field-test-open-t01",
        {"enabled": True, "team_code": "T01", "duration_minutes": 30},
    )
    assert opened.status_code == 200, opened.get_json()
    assert opened.get_json()["field_test"]["active"] is True
    assert opened.get_json()["field_test"]["team_code"] == "T01"

    started = write_json(
        tester,
        "/api/team/start",
        tester_csrf,
        "field-test-start-t01",
        {"token": start_token},
    )
    assert started.status_code == 200, started.get_json()
    assert started.get_json()["state"]["field_test"]["active"] is True
    assert started.get_json()["state"]["run"]["status"] == "running"

    other_blocked = write_json(
        official,
        "/api/team/start",
        official_csrf,
        "field-test-start-y01",
        {"token": start_token},
    )
    assert other_blocked.status_code == 409
    assert official.get("/api/team/state").get_json()["state"]["field_test"]["active"] is False

    dashboard = admin.get("/api/admin/dashboard").get_json()
    assert dashboard["field_test"]["active"] is True
    assert dashboard["field_test"]["team_code"] == "T01"

    closed = write_json(
        admin,
        "/api/admin/field-test-window",
        admin_csrf,
        "field-test-close-t01",
        {"enabled": False},
    )
    assert closed.status_code == 200
    assert closed.get_json()["field_test"]["active"] is False

    answer_blocked = write_json(
        tester,
        "/api/team/checkpoints/M1/answer",
        tester_csrf,
        "field-test-answer-blocked",
        {"answer": "测试答案甲"},
    )
    assert answer_blocked.status_code == 409


def test_admin_can_reset_selected_test_team_without_touching_other_team(production_app):
    settings = production_app.config["SETTINGS"]
    admin = production_app.test_client()
    admin_login = login_admin(admin)
    admin_csrf = admin_login["session"]["csrf_token"]
    tester = production_app.test_client()
    tester_login = login_team(tester, "2600000091", "13900000091")
    tester_csrf = tester_login["session"]["csrf_token"]

    write_json(
        admin,
        "/api/admin/field-test-window",
        admin_csrf,
        "field-test-reset-open",
        {"enabled": True, "team_code": "T01", "duration_minutes": 30},
    )
    start_token = sign_value(settings, "start", settings.event["id"])
    assert write_json(
        tester,
        "/api/team/start",
        tester_csrf,
        "field-test-reset-start",
        {"token": start_token},
    ).status_code == 200
    assert write_json(
        tester,
        "/api/team/checkpoints/M1/answer",
        tester_csrf,
        "field-test-reset-answer",
        {"answer": "测试答案甲"},
    ).status_code == 200
    upload = tester.post(
        "/api/team/checkpoints/M1/photo",
        data={"photo": (jpeg_file(), "team.jpg")},
        headers={
            "X-CSRF-Token": tester_csrf,
            "X-Operation-Id": "field-test-reset-photo",
        },
        content_type="multipart/form-data",
    )
    assert upload.status_code == 200, upload.get_json()
    assert write_json(
        tester,
        "/api/team/activities/G1/todo",
        tester_csrf,
        "field-test-reset-todo",
        {"checked": True},
    ).status_code == 200

    with transaction(settings, immediate=True) as con:
        test_id = con.execute(
            "SELECT id FROM teams WHERE team_code = 'T01'"
        ).fetchone()["id"]
        official_id = con.execute(
            "SELECT id FROM teams WHERE team_code = 'Y01'"
        ).fetchone()["id"]
        storage_name = con.execute(
            "SELECT storage_name FROM photo_submissions WHERE team_id = ?", (test_id,)
        ).fetchone()["storage_name"]
        con.execute(
            """
            INSERT INTO story_results(
                team_id, kind, completed, attempts, points_awarded, updated_at
            ) VALUES (?, 'easter', 0, 1, 0, ?)
            """,
            (test_id, time.time()),
        )
        con.execute(
            """
            INSERT INTO activity_todos(team_id, activity_id, checked, updated_at)
            VALUES (?, 'G2', 1, ?)
            """,
            (official_id, time.time()),
        )
    uploaded_path = photo_path(settings, storage_name)
    assert uploaded_path.exists()

    reset = write_json(
        admin,
        "/api/admin/field-test-reset",
        admin_csrf,
        "field-test-reset-confirm",
        {"team_code": "T01"},
    )
    assert reset.status_code == 200, reset.get_json()
    assert "尚未起跑" in reset.get_json()["message"]
    assert not uploaded_path.exists()

    with transaction(settings) as con:
        test_id = con.execute(
            "SELECT id FROM teams WHERE team_code = 'T01'"
        ).fetchone()["id"]
        run = con.execute(
            "SELECT * FROM team_runs WHERE team_id = ?", (test_id,)
        ).fetchone()
        assert run["status"] == "ready"
        assert run["started_at"] is None
        for table in (
            "checkpoint_attempts",
            "photo_submissions",
            "activity_results",
            "activity_todos",
            "story_results",
            "score_adjustments",
            "photo_consents",
        ):
            assert con.execute(
                f"SELECT COUNT(*) FROM {table} WHERE team_id = ?", (test_id,)
            ).fetchone()[0] == 0
        assert con.execute(
            "SELECT COUNT(*) FROM activity_todos WHERE team_id = ?", (official_id,)
        ).fetchone()[0] == 1

    assert tester.get("/api/team/state").status_code == 401
    relogin = login_team(tester, "2600000091", "13900000091")
    assert relogin["team_state"]["run"]["status"] == "ready"
    assert relogin["team_state"]["score"] == 0


def test_field_test_controls_require_admin(production_app):
    team = production_app.test_client()
    login = login_team(team, "2600000091", "13900000091")
    csrf = login["session"]["csrf_token"]
    denied = write_json(
        team,
        "/api/admin/field-test-window",
        csrf,
        "field-test-team-denied",
        {"enabled": True, "team_code": "T01", "duration_minutes": 30},
    )
    assert denied.status_code == 403
