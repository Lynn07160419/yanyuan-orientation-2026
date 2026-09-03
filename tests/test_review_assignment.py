from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from conftest import login_admin, login_staff, write_json
from orientation.db import transaction


def _assignment(client, csrf: str, paused: bool = False):
    response = client.post(
        "/api/review/assignment",
        json={"paused": paused},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _seed_pending_photos(settings, count: int = 4) -> list[int]:
    with transaction(settings, immediate=True) as con:
        team_id = int(con.execute("SELECT id FROM teams WHERE team_code = 'Y01'").fetchone()["id"])
        base = time.time() - 60
        ids = []
        for index in range(count):
            cursor = con.execute(
                """
                INSERT INTO photo_submissions(
                    team_id, checkpoint_id, version, storage_name, mime_type,
                    byte_size, width, height, status, uploaded_at
                ) VALUES (?, 'M1', ?, ?, 'image/jpeg', 128, 800, 600, 'pending', ?)
                """,
                (team_id, index + 1, f"assignment-{index + 1}.jpg", base + index),
            )
            ids.append(int(cursor.lastrowid))
        return ids


def test_reviewers_receive_one_distinct_oldest_photo_and_expired_work_is_reassigned(app, settings):
    photo_ids = _seed_pending_photos(settings)
    reviewer_a = app.test_client()
    reviewer_b = app.test_client()
    reviewer_c = app.test_client()
    reviewer_d = app.test_client()

    csrf_a = login_staff(reviewer_a, "pytest-reviewer-code", "审核甲")["session"]["csrf_token"]
    csrf_b = login_staff(reviewer_b, "pytest-reviewer-code", "审核乙")["session"]["csrf_token"]
    csrf_c = login_staff(reviewer_c, "pytest-reviewer-code", "审核丙")["session"]["csrf_token"]
    csrf_d = login_staff(reviewer_d, "pytest-reviewer-code", "审核丁")["session"]["csrf_token"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_a, first_b = list(
            pool.map(
                lambda args: _assignment(*args),
                [(reviewer_a, csrf_a), (reviewer_b, csrf_b)],
            )
        )
    assigned_first = {first_a["assignment"]["id"], first_b["assignment"]["id"]}
    assert assigned_first == set(photo_ids[:2])
    assert _assignment(reviewer_a, csrf_a)["assignment"]["id"] == first_a["assignment"]["id"]

    paused = _assignment(reviewer_a, csrf_a, paused=True)
    assert paused["paused"] is True
    assert paused["assignment"] is None
    reassigned = _assignment(reviewer_c, csrf_c)
    assert reassigned["assignment"]["id"] == first_a["assignment"]["id"]

    reviewed_b = write_json(
        reviewer_b,
        f"/api/review/photos/{first_b['assignment']['id']}/decision",
        csrf_b,
        "auto-review-b-001",
        {"decision": "reject", "reason": "成员不完整", "note": "请全员入镜"},
    )
    assert reviewed_b.status_code == 200, reviewed_b.get_json()
    next_b = _assignment(reviewer_b, csrf_b)
    assert next_b["assignment"]["id"] == photo_ids[2]

    resumed_a = _assignment(reviewer_a, csrf_a)
    assert resumed_a["assignment"]["id"] == photo_ids[3]
    with transaction(settings, immediate=True) as con:
        con.execute(
            "UPDATE photo_submissions SET claimed_at = ? WHERE id = ?",
            (time.time() - 181, photo_ids[3]),
        )
    expired_reassigned = _assignment(reviewer_d, csrf_d)
    assert expired_reassigned["assignment"]["id"] == photo_ids[3]

    stale_decision = write_json(
        reviewer_a,
        f"/api/review/photos/{photo_ids[3]}/decision",
        csrf_a,
        "stale-review-a-001",
        {"decision": "approve"},
    )
    assert stale_decision.status_code == 409

    with transaction(settings) as con:
        claims = con.execute(
            """
            SELECT claimed_by, COUNT(*) AS count
            FROM photo_submissions
            WHERE status = 'pending' AND claimed_by IS NOT NULL
            GROUP BY claimed_by
            """
        ).fetchall()
        assert all(int(row["count"]) == 1 for row in claims)
        actions = {
            row["action"]
            for row in con.execute(
                "SELECT action FROM audit_logs WHERE action LIKE 'photo_assignment_%' OR action = 'photo_auto_assigned'"
            ).fetchall()
        }
        assert "photo_auto_assigned" in actions
        assert "photo_assignment_released" in actions
        assert "photo_assignment_expired" in actions


def test_only_admin_can_open_the_full_review_pool(app, settings):
    _seed_pending_photos(settings, count=1)
    reviewer = app.test_client()
    admin = app.test_client()
    login_staff(reviewer, "pytest-reviewer-code", "审核甲")
    login_admin(admin)

    assert reviewer.get("/api/review/queue").status_code == 403
    response = admin.get("/api/review/queue")
    assert response.status_code == 200
    assert len(response.get_json()["queue"]) == 1
