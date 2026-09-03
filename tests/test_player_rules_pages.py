from __future__ import annotations

from pathlib import Path

from conftest import login_team


def test_team_session_includes_server_created_time_for_reading_gate(app):
    client = app.test_client()
    login = login_team(client)

    created_at = login["session"]["created_at"]
    assert isinstance(created_at, (int, float))
    assert created_at > 0

    bootstrap = client.get("/api/bootstrap?context=team").get_json()
    assert bootstrap["session"]["created_at"] == created_at


def test_player_rules_route_serves_the_mobile_app_shell(app):
    response = app.test_client().get("/rules")

    assert response.status_code == 200
    assert 'id="app"' in response.get_data(as_text=True)


def test_player_rules_bundle_keeps_required_copy_and_thirty_second_gate():
    source = (Path(__file__).resolve().parents[1] / "static" / "app.js").read_text(
        encoding="utf-8"
    )

    assert "const PLAYER_RULES_READ_SECONDS = 30" in source
    assert "进入队长登录" in source
    assert "查看规则" in source
    assert "规则章节翻页" in source
    assert "答对观察题——上传全队在该点位的合照——展开剧情——前往下一个点位" in source
    assert "网页勾选只用于整理待办，不直接计分" in source
    assert "欢迎来到社会学系迎新定向越野活动。此手册每组一份" not in source
    assert "请认真阅读此手册，它会告诉你活动规则" not in source
    gate_source = source[
        source.index("function shouldRequireInitialRules"):
        source.index("function renderRequiredRulesReading")
    ]
    assert 'teamState?.run?.status === "ready"' in gate_source
