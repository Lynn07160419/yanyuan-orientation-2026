from __future__ import annotations

from conftest import login_staff, login_team


def test_team_login_matches_captain_name_and_student_id(app):
    client = app.test_client()

    matched = client.post(
        "/api/team/login",
        json={"captain_name": "张三", "student_id": "2600000001"},
    )
    assert matched.status_code == 200
    assert matched.get_json()["team_state"]["team"]["code"] == "Y01"

    wrong_name = app.test_client().post(
        "/api/team/login",
        json={"captain_name": "李四", "student_id": "2600000001"},
    )
    assert wrong_name.status_code == 401


def test_team_and_staff_sessions_coexist_in_one_browser(app):
    client = app.test_client()

    team_login = login_team(client)
    team_csrf = team_login["session"]["csrf_token"]
    staff_login = login_staff(client, "pytest-reviewer-code", "同浏览器审核员")
    staff_csrf = staff_login["session"]["csrf_token"]

    team_bootstrap = client.get("/api/bootstrap?context=team")
    staff_bootstrap = client.get("/api/bootstrap?context=staff")
    assert team_bootstrap.status_code == 200
    assert staff_bootstrap.status_code == 200
    assert team_bootstrap.get_json()["session"]["actor_type"] == "team"
    assert staff_bootstrap.get_json()["session"]["actor_type"] == "staff"

    assert client.get(
        "/api/team/state", headers={"X-Session-Context": "team"}
    ).status_code == 200
    assignment = client.post(
        "/api/review/assignment",
        json={"paused": False},
        headers={
            "X-Session-Context": "staff",
            "X-CSRF-Token": staff_csrf,
        },
    )
    assert assignment.status_code == 200

    staff_logout = client.post(
        "/api/logout",
        json={},
        headers={
            "X-Session-Context": "staff",
            "X-CSRF-Token": staff_csrf,
        },
    )
    assert staff_logout.status_code == 200
    assert client.get("/api/bootstrap?context=staff").get_json()["session"] is None
    assert client.get("/api/bootstrap?context=team").get_json()["session"]["csrf_token"] == team_csrf
