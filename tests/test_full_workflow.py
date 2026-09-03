from __future__ import annotations

import io
import json

from conftest import jpeg_file, login_admin, login_staff, login_team, write_json
from orientation.db import transaction
from orientation.security import sign_value


def _answer_for(checkpoint: dict) -> str:
    answer = checkpoint["answer"]
    if answer["mode"] == "aliases":
        return str(answer["values"][0])
    return "、".join(str(group).split("|")[0] for group in answer["values"])


def _upload(client, csrf: str, checkpoint_id: str, operation: str, color=(42, 146, 132)):
    return client.post(
        f"/api/team/checkpoints/{checkpoint_id}/photo",
        data={"photo": (jpeg_file(color), f"{checkpoint_id}.jpg"), "operation_id": operation},
        headers={"X-CSRF-Token": csrf, "X-Operation-Id": operation},
        content_type="multipart/form-data",
    )


def _assign_and_decide(reviewer, csrf: str, photo_id: int, operation: str, decision="approve"):
    assigned = reviewer.post(
        "/api/review/assignment",
        json={"paused": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert assigned.status_code == 200, assigned.get_json()
    assert assigned.get_json()["assignment"]["id"] == photo_id
    payload = {"decision": decision}
    if decision == "reject":
        payload.update({"reason": "成员不完整", "note": "请让三名成员全部入镜"})
    reviewed = write_json(
        reviewer,
        f"/api/review/photos/{photo_id}/decision",
        csrf,
        f"decide-{operation}",
        payload,
    )
    assert reviewed.status_code == 200, reviewed.get_json()


def test_complete_activity_flow(app, settings):
    team = app.test_client()
    reviewer = app.test_client()
    admin = app.test_client()

    team_bootstrap = login_team(team)
    team_csrf = team_bootstrap["session"]["csrf_token"]
    assert "qr_target" not in team_bootstrap["team_state"]["team"]
    start_token = sign_value(settings, "start", settings.event["id"])
    started = write_json(team, "/api/team/start", team_csrf, "start-team-001", {"token": start_token})
    assert started.status_code == 200
    assert started.get_json()["state"]["run"]["status"] == "running"

    wrong = write_json(
        team,
        "/api/team/checkpoints/M1/answer",
        team_csrf,
        "answer-wrong-m1",
        {"answer": "随便猜的"},
    )
    assert wrong.status_code == 200
    assert wrong.get_json()["result"]["correct"] is False
    wrong_state = wrong.get_json()["state"]
    wrong_checkpoint = next(item for item in wrong_state["checkpoints"] if item["id"] == "M1")
    assert wrong_checkpoint["cooldown_until"] > wrong_state["server_time"]
    assert 1 <= wrong_checkpoint["cooldown_remaining"] <= 15
    assert wrong_state["answer_cooldown"]["until"] == wrong_checkpoint["cooldown_until"]
    assert 1 <= wrong_state["answer_cooldown"]["remaining"] <= 15
    duplicate = write_json(
        team,
        "/api/team/checkpoints/M1/answer",
        team_csrf,
        "answer-wrong-m1",
        {"answer": "另一个答案"},
    )
    assert duplicate.status_code == 200
    assert duplicate.get_json() == wrong.get_json()
    other_checkpoint_cooldown = write_json(
        team,
        "/api/team/checkpoints/M2/answer",
        team_csrf,
        "answer-global-cooldown-m2",
        {"answer": _answer_for(settings.checkpoints[1])},
    )
    assert other_checkpoint_cooldown.status_code == 429
    assert other_checkpoint_cooldown.get_json()["cooldown_scope"] == "team"
    assert other_checkpoint_cooldown.get_json()["cooldown_remaining"] > 0
    cooldown = write_json(
        team,
        "/api/team/checkpoints/M1/answer",
        team_csrf,
        "answer-cooldown-m1",
        {"answer": _answer_for(settings.checkpoints[0])},
    )
    assert cooldown.status_code == 429
    assert cooldown.get_json()["cooldown_remaining"] > 0
    with transaction(settings, immediate=True) as con:
        con.execute("UPDATE checkpoint_attempts SET cooldown_until = 0 WHERE checkpoint_id = 'M1'")

    reviewer_bootstrap = login_staff(reviewer, "pytest-reviewer-code", "审核甲")
    reviewer_csrf = reviewer_bootstrap["session"]["csrf_token"]
    approved_photo_ids = []
    mandatory = [item for item in settings.checkpoints if item["kind"] == "mandatory"]
    for index, checkpoint in enumerate(mandatory):
        answer = write_json(
            team,
            f"/api/team/checkpoints/{checkpoint['id']}/answer",
            team_csrf,
            f"answer-ok-{checkpoint['id']}",
            {"answer": _answer_for(checkpoint)},
        )
        assert answer.status_code == 200, answer.get_json()
        assert answer.get_json()["result"]["correct"] is True
        answered_state = answer.get_json()["state"]
        answered_checkpoint = next(
            item for item in answered_state["checkpoints"] if item["id"] == checkpoint["id"]
        )
        assert answered_checkpoint["story"] is None
        assert len(answered_state["story"]["cards"]) == index
        if checkpoint["id"] == "M2":
            first = _upload(team, team_csrf, "M2", "photo-m2-v1", (170, 100, 65))
            assert first.status_code == 200, first.get_json()
            _assign_and_decide(
                reviewer, reviewer_csrf, first.get_json()["photo_id"], "m2-v1", "reject"
            )
            alerted = team.get("/api/team/state").get_json()["state"]
            assert alerted["alerts"][0]["checkpoint_id"] == "M2"
            assert "三名成员" in alerted["alerts"][0]["note"]
            photo = _upload(team, team_csrf, "M2", "photo-m2-v2", (45, 112, 145))
        else:
            photo = _upload(
                team,
                team_csrf,
                checkpoint["id"],
                f"photo-{checkpoint['id'].lower()}",
                (42 + index * 9, 146, 132),
            )
        assert photo.status_code == 200, photo.get_json()
        uploaded_state = photo.get_json()["state"]
        uploaded_checkpoint = next(
            item for item in uploaded_state["checkpoints"] if item["id"] == checkpoint["id"]
        )
        assert uploaded_checkpoint["story"] is not None
        assert uploaded_checkpoint["story_id"] in settings.data["story"]["correct_order"]
        assert len(uploaded_state["story"]["cards"]) == index + 1
        photo_id = photo.get_json()["photo_id"]
        assert reviewer.get(f"/api/photos/{photo_id}").status_code == 200
        _assign_and_decide(reviewer, reviewer_csrf, photo_id, checkpoint["id"].lower())
        approved_photo_ids.append(photo_id)

    state = team.get("/api/team/state").get_json()["state"]
    assert state["score"] == 12
    assert len(state["story"]["cards"]) == 6
    assert {card["id"] for card in state["story"]["cards"]} == set(
        settings.data["story"]["correct_order"]
    )
    assert state["finish"]["allowed"] is True

    wrong_order = list(reversed(settings.data["story"]["correct_order"]))
    result = write_json(
        team,
        "/api/team/story/order",
        team_csrf,
        "story-wrong-001",
        {"order": wrong_order},
    )
    assert result.status_code == 200
    assert result.get_json()["result"]["correct"] is False
    wrong_story_state = result.get_json()["state"]
    assert wrong_story_state["story"]["order"]["cooldown_until"] > wrong_story_state["server_time"]
    assert 1 <= wrong_story_state["story"]["order"]["cooldown_remaining"] <= 15
    assert wrong_story_state["answer_cooldown"]["until"] == wrong_story_state["story"]["order"]["cooldown_until"]
    hidden_during_story_cooldown = write_json(
        team,
        "/api/team/checkpoints/H1/answer",
        team_csrf,
        "answer-hidden-during-story-cooldown",
        {"answer": _answer_for(next(item for item in settings.checkpoints if item["id"] == "H1"))},
    )
    assert hidden_during_story_cooldown.status_code == 429
    assert hidden_during_story_cooldown.get_json()["cooldown_scope"] == "team"
    easter_during_story_cooldown = write_json(
        team,
        "/api/team/story/easter",
        team_csrf,
        "story-easter-during-order-cooldown",
        {"answer": "测试彩蛋"},
    )
    assert easter_during_story_cooldown.status_code == 429
    assert easter_during_story_cooldown.get_json()["cooldown_scope"] == "team"
    with transaction(settings, immediate=True) as con:
        con.execute("UPDATE story_results SET cooldown_until = 0 WHERE kind = 'order'")
    result = write_json(
        team,
        "/api/team/story/order",
        team_csrf,
        "story-right-001",
        {"order": settings.data["story"]["correct_order"]},
    )
    assert result.status_code == 200
    assert result.get_json()["result"]["correct"] is True
    result = write_json(
        team,
        "/api/team/story/easter",
        team_csrf,
        "story-easter-01",
        {"answer": "测试彩蛋"},
    )
    assert result.status_code == 200

    assert team.get("/api/team/qr.png").status_code == 404
    assert reviewer.get("/api/staff/team/Y01?sig=removed").status_code == 404
    assert reviewer.post("/api/staff/team/Y01/score").status_code == 404

    hidden = next(item for item in settings.checkpoints if item["id"] == "H1")
    assert write_json(
        team,
        "/api/team/checkpoints/H1/answer",
        team_csrf,
        "answer-hidden-h1",
        {"answer": _answer_for(hidden)},
    ).status_code == 200
    hidden_photo = _upload(team, team_csrf, "H1", "photo-hidden-h1", (194, 126, 82))
    assert hidden_photo.status_code == 200
    finish_token = sign_value(settings, "finish", settings.event["id"])
    blocked = write_json(
        team,
        "/api/team/finish",
        team_csrf,
        "finish-blocked-01",
        {"token": finish_token},
    )
    assert blocked.status_code == 409
    assert any(item["checkpoint_id"] == "H1" for item in blocked.get_json()["blockers"])
    assert write_json(
        team,
        "/api/team/checkpoints/H1/abandon",
        team_csrf,
        "abandon-hidden-h1",
    ).status_code == 200
    finished = write_json(
        team,
        "/api/team/finish",
        team_csrf,
        "finish-team-001",
        {"token": finish_token},
    )
    assert finished.status_code == 200
    final_state = finished.get_json()["state"]
    assert final_state["run"]["status"] == "finished"
    assert final_state["score"] == 15

    admin_bootstrap = login_admin(admin)
    admin_csrf = admin_bootstrap["session"]["csrf_token"]
    stamped = write_json(
        admin,
        "/api/admin/activity-results/backfill",
        admin_csrf,
        "paper-stamp-g1-y01",
        {
            "team_code": "Y01",
            "activity_id": "G1",
            "points": 2,
            "reason": "终点核对纸质盖章与工作人员签名",
        },
    )
    assert stamped.status_code == 200, stamped.get_json()
    repeated_operation = write_json(
        admin,
        "/api/admin/activity-results/backfill",
        admin_csrf,
        "paper-stamp-g1-y01",
        {
            "team_code": "Y01",
            "activity_id": "G1",
            "points": 2,
            "reason": "终点核对纸质盖章与工作人员签名",
        },
    )
    assert repeated_operation.status_code == 200
    assert repeated_operation.get_json() == stamped.get_json()
    repeated_record = write_json(
        admin,
        "/api/admin/activity-results/backfill",
        admin_csrf,
        "paper-stamp-g1-y01-second-record",
        {
            "team_code": "Y01",
            "activity_id": "G1",
            "points": 2,
            "reason": "重复转录测试",
        },
    )
    assert repeated_record.status_code == 409
    reviewer_forbidden = write_json(
        reviewer,
        "/api/admin/activity-results/backfill",
        reviewer_csrf,
        "reviewer-paper-stamp-forbidden",
        {
            "team_code": "Y01",
            "activity_id": "G2",
            "points": 2,
            "reason": "越权测试",
        },
    )
    assert reviewer_forbidden.status_code == 403
    detail = admin.get("/api/admin/teams/Y01")
    assert detail.status_code == 200
    assert detail.get_json()["state"]["team"]["members"] == ["张三", "李四", "王五"]
    assert detail.get_json()["state"]["score"] == 17
    correction = write_json(
        admin,
        "/api/admin/activity-results/correct",
        admin_csrf,
        "correct-g1-y01",
        {"team_code": "Y01", "activity_id": "G1", "points": 1, "reason": "核对纸质签名表"},
    )
    assert correction.status_code == 200, correction.get_json()
    assert admin.get("/api/admin/teams/Y01").get_json()["state"]["score"] == 16

    published = write_json(
        admin,
        "/api/admin/results/publish",
        admin_csrf,
        "publish-results-01",
        {"published": True},
    )
    assert published.status_code == 200
    public = app.test_client().get("/api/results")
    assert public.status_code == 200
    serialized = json.dumps(public.get_json(), ensure_ascii=False)
    assert "未名一队" in serialized
    assert "张三" not in serialized
    assert "2600000001" not in serialized
    assert "13800138001" not in serialized
    assert app.test_client().get(f"/api/photos/{approved_photo_ids[0]}").status_code == 401

    selected = write_json(
        admin,
        f"/api/admin/photos/{approved_photo_ids[0]}/archive-selection",
        admin_csrf,
        "select-archive-01",
        {"selected": True},
    )
    assert selected.status_code == 200
    consent_csv = "team_code,member_name,consent\nY01,张三,同意\nY01,李四,同意\nY01,王五,同意\n".encode()
    imported = admin.post(
        "/api/admin/consents/import",
        data={"file": (io.BytesIO(consent_csv), "consents.csv")},
        headers={"X-CSRF-Token": admin_csrf, "X-Operation-Id": "consents-import-01"},
        content_type="multipart/form-data",
    )
    assert imported.status_code == 200, imported.get_json()
    cleaned = write_json(
        admin,
        "/api/admin/photos/cleanup",
        admin_csrf,
        "cleanup-photos-01",
        {"force": True},
    )
    assert cleaned.status_code == 200
    assert cleaned.get_json()["kept"] == 1
    assert admin.get(f"/api/photos/{approved_photo_ids[0]}").status_code == 200
    assert admin.get(f"/api/photos/{approved_photo_ids[1]}").status_code == 404


def test_multiple_team_logins_remain_valid_and_share_state(app, settings):
    first = app.test_client()
    second = app.test_client()
    first_bootstrap = login_team(first)
    assert first.get("/api/team/state").status_code == 200
    second_bootstrap = login_team(second)
    assert first.get("/api/team/state").status_code == 200
    assert second.get("/api/team/state").status_code == 200

    start_token = sign_value(settings, "start", settings.event["id"])
    started = write_json(
        first,
        "/api/team/start",
        first_bootstrap["session"]["csrf_token"],
        "multi-session-start",
        {"token": start_token},
    )
    assert started.status_code == 200
    assert second.get("/api/team/state").get_json()["state"]["run"]["status"] == "running"

    checked = write_json(
        second,
        "/api/team/activities/G1/todo",
        second_bootstrap["session"]["csrf_token"],
        "multi-session-todo",
        {"checked": True},
    )
    assert checked.status_code == 200
    first_state = first.get("/api/team/state").get_json()["state"]
    assert next(item for item in first_state["activities"] if item["id"] == "G1")["todo_checked"] is True


def test_public_bootstrap_does_not_leak_private_answers(app):
    response = app.test_client().get("/api/bootstrap")
    assert response.status_code == 200
    payload = json.dumps(response.get_json(), ensure_ascii=False)
    assert "测试答案乙" not in payload
    assert "pytest-reviewer-code" not in payload
    assert "pytest-admin" not in payload
