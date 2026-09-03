from __future__ import annotations

from conftest import login_admin, login_team, write_json
from orientation.security import sign_value


def activity(state: dict, activity_id: str) -> dict:
    return next(item for item in state["activities"] if item["id"] == activity_id)


def test_activity_todo_persists_without_changing_score(app, settings):
    team = app.test_client()
    bootstrap = login_team(team)
    csrf = bootstrap["session"]["csrf_token"]
    start_token = sign_value(settings, "start", settings.event["id"])
    started = write_json(team, "/api/team/start", csrf, "todo-start-001", {"token": start_token})
    assert started.status_code == 200
    assert activity(started.get_json()["state"], "G1")["todo_checked"] is False

    checked = write_json(
        team,
        "/api/team/activities/G1/todo",
        csrf,
        "todo-check-g1",
        {"checked": True},
    )
    assert checked.status_code == 200, checked.get_json()
    checked_payload = checked.get_json()
    checked_activity = activity(checked_payload["state"], "G1")
    assert checked_activity["todo_checked"] is True
    assert checked_activity["completed"] is False
    assert checked_payload["state"]["score"] == 0

    duplicate = write_json(
        team,
        "/api/team/activities/G1/todo",
        csrf,
        "todo-check-g1",
        {"checked": False},
    )
    assert duplicate.status_code == 200
    assert duplicate.get_json() == checked_payload

    refreshed = team.get("/api/team/state").get_json()["state"]
    assert activity(refreshed, "G1")["todo_checked"] is True

    unchecked = write_json(
        team,
        "/api/team/activities/G1/todo",
        csrf,
        "todo-uncheck-g1",
        {"checked": False},
    )
    assert unchecked.status_code == 200
    assert activity(unchecked.get_json()["state"], "G1")["todo_checked"] is False
    assert unchecked.get_json()["state"]["score"] == 0


def test_scored_activity_is_always_checked(app, settings):
    team = app.test_client()
    admin = app.test_client()
    team_bootstrap = login_team(team)
    team_csrf = team_bootstrap["session"]["csrf_token"]
    start_token = sign_value(settings, "start", settings.event["id"])
    write_json(team, "/api/team/start", team_csrf, "todo-score-start", {"token": start_token})

    admin_bootstrap = login_admin(admin)
    admin_csrf = admin_bootstrap["session"]["csrf_token"]
    backfilled = write_json(
        admin,
        "/api/admin/activity-results/backfill",
        admin_csrf,
        "todo-score-backfill",
        {
            "team_code": "Y01",
            "activity_id": "G1",
            "points": 2,
            "reason": "纸质手册盖章核验",
        },
    )
    assert backfilled.status_code == 200, backfilled.get_json()

    state = team.get("/api/team/state").get_json()["state"]
    scored = activity(state, "G1")
    assert scored["completed"] is True
    assert scored["todo_checked"] is True
    assert state["score"] == 2

    uncheck = write_json(
        team,
        "/api/team/activities/G1/todo",
        team_csrf,
        "todo-score-uncheck",
        {"checked": False},
    )
    assert uncheck.status_code == 200
    assert uncheck.get_json()["result"]["checked"] is True
    assert activity(uncheck.get_json()["state"], "G1")["todo_checked"] is True
