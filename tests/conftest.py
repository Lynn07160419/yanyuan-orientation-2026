from __future__ import annotations

import io
import json
import time
from pathlib import Path

import pytest
from PIL import Image

from orientation import create_app
from orientation.db import transaction


@pytest.fixture()
def app(tmp_path: Path):
    source = Path(__file__).resolve().parents[1] / "config" / "event.test.json"
    config = json.loads(source.read_text(encoding="utf-8"))
    config["event"]["testing_mode"] = True
    config["event"]["gate_default"] = "open"
    config["security"]["qr_secret"] = "pytest-qr-secret"
    config["security"]["admin_password"] = "pytest-admin"
    config["staff_roles"][0]["code"] = "pytest-reviewer-code"
    config["testing"]["access_code"] = "pytest-tester-code"
    config["testing"]["team_codes"] = ["Y01", "Y02", "Y03"]
    config_path = tmp_path / "event.json"
    config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    application = create_app(
        {
            "TESTING": True,
            "CONFIG_PATH": config_path,
            "DB_PATH": tmp_path / "test.sqlite3",
            "UPLOAD_DIR": tmp_path / "uploads",
            "SESSION_SECRET": "pytest-session-secret",
        }
    )
    settings = application.config["SETTINGS"]
    with transaction(settings, immediate=True) as con:
        now = time.time()
        teams = [
            ("Y01", "未名一队", "2600000001", "13800138001", ["张三", "李四", "王五"]),
            ("Y02", "博雅二队", "2600000002", "13800138002", ["赵六", "钱七", "孙八"]),
            ("Y03", "静园三队", "2600000003", "13800138003", ["周九", "吴十", "郑一"]),
        ]
        for code, name, student, phone, members in teams:
            con.execute(
                """
                INSERT INTO teams(
                    team_code, name, captain_student_id, captain_phone,
                    members_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (code, name, student, phone, json.dumps(members, ensure_ascii=False), now, now),
            )
    yield application


@pytest.fixture()
def settings(app):
    return app.config["SETTINGS"]


def login_team(client, student: str = "2600000001", captain_name: str = "张三") -> dict:
    response = client.post(
        "/api/team/login",
        json={"student_id": student, "captain_name": captain_name},
    )
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def login_staff(client, code: str, nickname: str = "测试员") -> dict:
    response = client.post("/api/staff/login", json={"code": code, "nickname": nickname})
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def login_admin(client) -> dict:
    response = client.post("/api/admin/login", json={"password": "pytest-admin", "nickname": "测试总控"})
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def write_json(client, path: str, csrf: str, operation: str, payload: dict | None = None):
    return client.post(
        path,
        json=payload or {},
        headers={"X-CSRF-Token": csrf, "X-Operation-Id": operation},
    )


def jpeg_file(color=(42, 146, 132)) -> io.BytesIO:
    output = io.BytesIO()
    Image.new("RGB", (800, 600), color).save(output, "JPEG", quality=92)
    output.seek(0)
    return output
