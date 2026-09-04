from __future__ import annotations

import json
from pathlib import Path

from orientation import create_app


def test_test_channel_requires_its_own_code_and_limits_permissions(app):
    anonymous = app.test_client()
    assert anonymous.get("/test").status_code == 200
    assert anonymous.get("/api/test/dashboard").status_code == 401

    public_payload = anonymous.get("/api/bootstrap").get_json()
    public_text = json.dumps(public_payload, ensure_ascii=False)
    assert public_payload["test_channel_available"] is True
    assert "pytest-tester-code" not in public_text
    assert "pytest-reviewer-code" not in public_text
    assert "13800138001" not in public_text

    bad = anonymous.post(
        "/api/test/login",
        json={"nickname": "测试甲", "code": "WRONG-CODE"},
    )
    assert bad.status_code == 401

    logged_in = anonymous.post(
        "/api/test/login",
        json={"nickname": "安卓微信-测试甲", "code": "pytest-tester-code"},
    )
    assert logged_in.status_code == 200
    payload = logged_in.get_json()
    assert payload["session"]["actor_type"] == "tester"
    assert [team["team_code"] for team in payload["test_dashboard"]["teams"]] == [
        "Y01",
        "Y02",
        "Y03",
    ]
    assert any(role["code"] == "pytest-reviewer-code" for role in payload["test_dashboard"]["staff_roles"])
    assert all(role["kind"] == "reviewer" for role in payload["test_dashboard"]["staff_roles"])
    assert all("station_scan_url" not in team for team in payload["test_dashboard"]["teams"])
    assert payload["test_dashboard"]["teams"][0]["captain_name"] == "张三"
    assert all("captain_phone" not in team for team in payload["test_dashboard"]["teams"])
    assert "answer" not in json.dumps(payload["test_dashboard"], ensure_ascii=False)
    assert "pytest-admin" not in json.dumps(payload["test_dashboard"], ensure_ascii=False)

    assert anonymous.get("/api/admin/dashboard").status_code == 403
    assert anonymous.get("/api/review/queue").status_code == 403
    dashboard = anonymous.get("/api/test/dashboard")
    assert dashboard.status_code == 200
    assert dashboard.get_json()["test_dashboard"]["stats"]["teams"] == 3

    csrf = payload["session"]["csrf_token"]
    assert anonymous.post("/api/logout", json={}, headers={"X-CSRF-Token": csrf}).status_code == 200


def test_test_channel_is_absent_when_testing_mode_is_off(tmp_path: Path):
    source = Path(__file__).resolve().parents[1] / "config" / "event.test.json"
    config = json.loads(source.read_text(encoding="utf-8"))
    config["event"]["testing_mode"] = False
    config_path = tmp_path / "production.json"
    config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    application = create_app(
        {
            "TESTING": True,
            "CONFIG_PATH": config_path,
            "DB_PATH": tmp_path / "production.sqlite3",
            "UPLOAD_DIR": tmp_path / "uploads",
            "SESSION_SECRET": "production-test-secret",
        }
    )
    client = application.test_client()
    assert client.get("/test").status_code == 404
    assert client.post(
        "/api/test/login", json={"nickname": "测试甲", "code": "pytest-tester-code"}
    ).status_code == 404
    assert client.get("/api/bootstrap").get_json()["test_channel_available"] is False


def test_tester_can_enter_only_an_allowed_demo_team(app):
    client = app.test_client()
    login = client.post(
        "/api/test/login",
        json={"nickname": "快捷入口测试", "code": "pytest-tester-code"},
    ).get_json()
    csrf = login["session"]["csrf_token"]

    blocked = client.post(
        "/api/test/teams/NOT-LISTED/enter",
        json={},
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked.status_code == 403

    entered = client.post(
        "/api/test/teams/Y02/enter",
        json={},
        headers={"X-CSRF-Token": csrf},
    )
    assert entered.status_code == 200
    payload = entered.get_json()
    assert payload["session"]["actor_type"] == "team"
    assert payload["team_state"]["team"]["code"] == "Y02"
    assert client.get("/api/team/state").status_code == 200
    assert client.get("/api/test/dashboard").status_code == 200
