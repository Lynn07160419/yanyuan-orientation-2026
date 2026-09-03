from __future__ import annotations

import copy

import pytest
from PIL import Image

from conftest import login_team
from orientation.config import _validate


def test_checkpoint_images_are_public_without_answers(app):
    client = app.test_client()
    payload = login_team(client)
    checkpoints = {item["id"]: item for item in payload["team_state"]["checkpoints"]}

    assert checkpoints["M1"]["images"] == []
    assert checkpoints["M2"]["images"] == [
        {
            "src": "/static/assets/questions/m2-ciji-temple-original.jpg",
            "alt": "慈济寺山门的正面照片",
            "caption": "地点示意图 · 点击查看大图",
            "fit": "contain",
        }
    ]
    assert all("answer" not in checkpoint for checkpoint in checkpoints.values())

    response = client.get(checkpoints["M2"]["images"][0]["src"])
    assert response.status_code == 200
    assert response.mimetype == "image/jpeg"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_private_answers_are_not_served_in_frontend_assets(app, settings):
    client = app.test_client()
    public_bundle = "\n".join(
        client.get(path).get_data(as_text=True)
        for path in ("/", "/static/app.js", "/static/styles.css")
    )
    private_answers = []
    for checkpoint in settings.checkpoints:
        for group in checkpoint["answer"]["values"]:
            private_answers.extend(
                alternative.strip()
                for alternative in str(group).split("|")
                if len(alternative.strip()) >= 3
            )
    private_answers.extend(str(item) for item in settings.data["story"]["easter_answer"])
    assert private_answers
    assert all(answer not in public_bundle for answer in private_answers)
    assert client.get("/config/event.local.json").status_code == 404


def test_all_configured_question_images_use_high_resolution_originals(settings):
    configured = [
        image
        for checkpoint in settings.checkpoints
        for image in checkpoint.get("images", [])
    ]
    assert len(configured) == 6
    for image in configured:
        assert image["src"].endswith("-original.jpg")
        with Image.open(settings.root / image["src"].lstrip("/")) as source:
            assert min(source.size) >= 900


@pytest.mark.parametrize(
    "image, message",
    [
        ({"src": "https://example.com/question.jpg", "alt": "远程图"}, "必须位于"),
        ({"src": "/static/assets/questions/../mascot-sheep.png", "alt": "越界图"}, "路径越界"),
        ({"src": "/static/assets/questions/m2-ciji-temple-original.jpg", "alt": ""}, "必须填写 alt"),
        ({"src": "/static/assets/questions/not-found.jpeg", "alt": "缺失图"}, "文件不存在"),
    ],
)
def test_question_image_config_is_restricted(settings, image, message):
    config = copy.deepcopy(settings.data)
    config["checkpoints"][1]["images"] = [image]
    with pytest.raises(RuntimeError, match=message):
        _validate(config)
