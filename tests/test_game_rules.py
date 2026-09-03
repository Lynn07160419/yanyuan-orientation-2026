from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from orientation import create_app
from orientation.db import transaction
from orientation.game import answer_matches, normalize_answer, ranking, team_state


def test_answer_normalization_and_aliases():
    assert normalize_answer(" 愛·學！ ") == "爱学"
    assert normalize_answer("２０２６／９") == "20269"
    assert answer_matches({"mode": "aliases", "values": ["99元"]}, "９９ 元")
    assert answer_matches(
        {"mode": "contains_all", "values": ["部件甲", "部件乙", "部件丙|部件叁", "部件丁"]},
        "部件甲、部件乙、部件叁和部件丁",
    )
    assert not answer_matches(
        {"mode": "contains_all", "values": ["部件甲", "部件乙", "部件丁"]},
        "部件甲与部件乙",
    )
    assert not answer_matches(
        {"mode": "contains_all", "values": ["部件甲", "部件乙", "部件丙", "部件丁"]},
        "部件甲、部件乙、部件丙、部件丁，但不是这些",
    )


@pytest.mark.parametrize(
    "checkpoint_id, submitted",
    [
        ("M1", "测试/答案 甲"),
        ("M1", "甲号密语"),
        ("M2", "测试 答案 乙"),
        ("M3", "部件丁 / 部件叁；部件乙 和 部件甲"),
        ("M3", "部件乙 部件甲 部件丁 部件丙"),
        ("M4", "愛新覺羅 · 测试"),
        ("M5", "测试答案戊"),
        ("M6", "测试答案己"),
        ("H1", "２０２６　９"),
        ("H2", "９９ 元"),
        ("H3", "测试樹木"),
    ],
)
def test_documented_checkpoint_tolerance_is_accepted(settings, checkpoint_id, submitted):
    checkpoint = next(item for item in settings.checkpoints if item["id"] == checkpoint_id)
    assert answer_matches(checkpoint["answer"], submitted)


@pytest.mark.parametrize(
    "checkpoint_id, submitted",
    [
        ("M1", "测试答案"),
        ("M2", "测试乙"),
        ("M3", "部件甲、部件乙、部件丙"),
        ("M3", "部件甲、部件乙、部件丙、部件丁，但不包括部件丁"),
        ("M4", "另一个测试"),
        ("M5", "测试答案庚"),
        ("M6", "测试答案辛"),
        ("H1", "2026年8月"),
        ("H2", "98元"),
        ("H3", "测试花"),
    ],
)
def test_undocumented_or_incomplete_answers_are_rejected(settings, checkpoint_id, submitted):
    checkpoint = next(item for item in settings.checkpoints if item["id"] == checkpoint_id)
    assert not answer_matches(checkpoint["answer"], submitted)


def test_ranking_finished_first_and_exact_ties(app, settings):
    now = time.time()
    with transaction(settings, immediate=True) as con:
        teams = {row["team_code"]: row for row in con.execute("SELECT * FROM teams").fetchall()}
        for code, status, score, duration in (
            ("Y01", "finished", 10, 900),
            ("Y02", "finished", 10, 900),
            ("Y03", "running", 36, 100),
        ):
            team = teams[code]
            con.execute(
                "INSERT INTO team_runs(team_id, status, started_at, finished_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (team["id"], status, now - duration, now if status == "finished" else None, now),
            )
            con.execute(
                "INSERT INTO score_adjustments(team_id, points, reason, actor_id, operation_id, created_at) VALUES (?, ?, 'test', 'pytest', ?, ?)",
                (team["id"], score, f"score:{code}", now),
            )
        board = ranking(con, settings)
    assert [item["team_code"] for item in board] == ["Y01", "Y02", "Y03"]
    assert board[0]["rank"] == board[1]["rank"] == 1
    assert board[2]["rank"] == 3


def test_story_cards_are_stable_but_not_canonical(app, settings):
    with transaction(settings, immediate=True) as con:
        team = con.execute("SELECT id FROM teams WHERE team_code = 'Y01'").fetchone()
        now = time.time()
        for checkpoint in settings.checkpoints:
            if checkpoint["kind"] == "mandatory":
                con.execute(
                    """
                    INSERT INTO checkpoint_attempts(
                        team_id, checkpoint_id, answer_correct, answer_correct_at,
                        story_revealed, photo_status, points_awarded, updated_at
                    ) VALUES (?, ?, 1, ?, 1, 'paper_approved', 0, ?)
                    """,
                    (team["id"], checkpoint["id"], now, now),
                )
        first_state = team_state(con, settings, team["id"])
        second_state = team_state(con, settings, team["id"])
    first = first_state["story"]["cards"]
    second = second_state["story"]["cards"]
    ids = [item["id"] for item in first]
    assigned_ids = [
        item["story_id"]
        for item in first_state["checkpoints"]
        if item["kind"] == "mandatory"
    ]
    assert ids == [item["id"] for item in second]
    assert ids != settings.data["story"]["correct_order"]
    assert set(assigned_ids) == set(settings.data["story"]["correct_order"])
    assert assigned_ids != settings.data["story"]["correct_order"]
    assert all(
        checkpoint_id != story_id
        for checkpoint_id, story_id in zip(
            settings.data["story"]["correct_order"], assigned_ids
        )
    )


def test_lazy_noon_cutoff_marks_running_team(tmp_path: Path):
    source = Path(__file__).resolve().parents[1] / "config" / "event.test.json"
    config = json.loads(source.read_text(encoding="utf-8"))
    config["event"].update(
        {
            "testing_mode": False,
            "start_at": "2020-01-01T09:00:00+08:00",
            "end_at": "2020-01-01T12:00:00+08:00",
            "gate_default": "open",
        }
    )
    path = tmp_path / "cutoff.json"
    path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    application = create_app(
        {
            "TESTING": True,
            "CONFIG_PATH": path,
            "DB_PATH": tmp_path / "cutoff.sqlite3",
            "UPLOAD_DIR": tmp_path / "photos",
        }
    )
    settings = application.config["SETTINGS"]
    start = settings.start_at.timestamp()
    with transaction(settings, immediate=True) as con:
        con.execute(
            "INSERT INTO teams(team_code, name, captain_student_id, captain_phone, members_json, created_at, updated_at) VALUES ('T01','超时队','1','2','[\"甲\"]',?,?)",
            (start, start),
        )
        team_id = con.execute("SELECT id FROM teams WHERE team_code='T01'").fetchone()["id"]
        con.execute(
            "INSERT INTO team_runs(team_id,status,started_at,updated_at) VALUES (?,'running',?,?)",
            (team_id, start, start),
        )
        board = ranking(con, settings)
        stored = con.execute("SELECT * FROM team_runs WHERE team_id=?", (team_id,)).fetchone()
    assert board[0]["status"] == "timed_out"
    assert board[0]["duration_seconds"] == 3 * 3600
    assert stored["timed_out_at"] == settings.end_at.timestamp()
