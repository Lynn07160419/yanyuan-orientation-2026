from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
QUESTION_ASSET_ROOT = (ROOT / "static" / "assets" / "questions").resolve()
QUESTION_ASSET_URL_PREFIX = "/static/assets/questions/"
QUESTION_IMAGE_FITS = {"contain", "cover"}


@dataclass(frozen=True)
class Settings:
    root: Path
    config_path: Path
    db_path: Path
    upload_dir: Path
    session_secret: str
    data: dict[str, Any]

    @property
    def event(self) -> dict[str, Any]:
        return self.data["event"]

    @property
    def checkpoints(self) -> list[dict[str, Any]]:
        return self.data["checkpoints"]

    @property
    def activities(self) -> list[dict[str, Any]]:
        return self.data["activities"]

    @property
    def start_at(self) -> datetime:
        return datetime.fromisoformat(self.event["start_at"])

    @property
    def end_at(self) -> datetime:
        return datetime.fromisoformat(self.event["end_at"])


def public_content_images(item: dict[str, Any]) -> list[dict[str, str]]:
    """Return only browser-safe image metadata from a validated content item."""
    images = item.get("images") or []
    return [
        {
            "src": str(image["src"]),
            "alt": str(image["alt"]),
            "caption": str(image.get("caption") or ""),
            "fit": str(image.get("fit") or "contain"),
        }
        for image in images
    ]


def _validate_content_images(item: dict[str, Any], label: str) -> None:
    images = item.get("images")
    if images is None:
        return
    if not isinstance(images, list) or not images:
        raise RuntimeError(f"{label} 的 images 必须是非空数组。")
    for index, image in enumerate(images, 1):
        if not isinstance(image, dict):
            raise RuntimeError(f"{label} 的第 {index} 张题图配置必须是对象。")
        src = image.get("src")
        alt = image.get("alt")
        if not isinstance(src, str) or not src.startswith(QUESTION_ASSET_URL_PREFIX):
            raise RuntimeError(
                f"{label} 的第 {index} 张题图必须位于 {QUESTION_ASSET_URL_PREFIX}。"
            )
        if not isinstance(alt, str) or not alt.strip():
            raise RuntimeError(f"{label} 的第 {index} 张题图必须填写 alt 文字。")
        caption = image.get("caption", "")
        if not isinstance(caption, str):
            raise RuntimeError(f"{label} 的第 {index} 张题图 caption 必须是文字。")
        fit = image.get("fit", "contain")
        if fit not in QUESTION_IMAGE_FITS:
            raise RuntimeError(f"{label} 的第 {index} 张题图 fit 只能是 contain 或 cover。")
        asset_path = (ROOT / src.lstrip("/")).resolve()
        try:
            asset_path.relative_to(QUESTION_ASSET_ROOT)
        except ValueError as exc:
            raise RuntimeError(f"{label} 的第 {index} 张题图路径越界。") from exc
        if not asset_path.is_file():
            raise RuntimeError(f"{label} 的第 {index} 张题图文件不存在：{src}")


def _validate(data: dict[str, Any]) -> None:
    required = {"event", "security", "staff_roles", "checkpoints", "activities", "story"}
    missing = required - data.keys()
    if missing:
        raise RuntimeError(f"活动配置缺少字段：{', '.join(sorted(missing))}")
    checkpoint_ids = [item.get("id") for item in data["checkpoints"]]
    activity_ids = [item.get("id") for item in data["activities"]]
    if len(checkpoint_ids) != len(set(checkpoint_ids)) or None in checkpoint_ids:
        raise RuntimeError("点位 ID 必须存在且不可重复。")
    if len(activity_ids) != len(set(activity_ids)) or None in activity_ids:
        raise RuntimeError("活动 ID 必须存在且不可重复。")
    for checkpoint in data["checkpoints"]:
        _validate_content_images(checkpoint, f"点位 {checkpoint.get('id') or '未知'}")
    for activity in data["activities"]:
        _validate_content_images(activity, f"活动 {activity.get('id') or '未知'}")
    mandatory = [item for item in data["checkpoints"] if item.get("kind") == "mandatory"]
    hidden = [item for item in data["checkpoints"] if item.get("kind") == "hidden"]
    if len(mandatory) != 6 or len(hidden) != 3:
        raise RuntimeError("正式配置必须恰好包含 6 个必过点与 3 个隐藏点。")
    if len(data["activities"]) != 6:
        raise RuntimeError("正式配置必须恰好包含 3 个游戏与 3 个 NPC 项目。")
    if sum(item.get("kind") == "game" for item in data["activities"]) != 3 or sum(
        item.get("kind") == "npc" for item in data["activities"]
    ) != 3:
        raise RuntimeError("活动配置必须包含 3 个游戏与 3 个 NPC 项目。")
    if set(data["story"]["correct_order"]) != {item["id"] for item in mandatory}:
        raise RuntimeError("剧情正确顺序必须覆盖全部必过点。")
    if not any(item.get("kind") == "reviewer" for item in data["staff_roles"]):
        raise RuntimeError("至少需要一个合照审核岗位码。")
    if any(item.get("kind") != "reviewer" for item in data["staff_roles"]):
        raise RuntimeError("工作人员线上岗位仅保留合照审核；游戏/NPC 使用线下盖章。")
    role_codes = [item.get("code") for item in data["staff_roles"]]
    if None in role_codes or len(role_codes) != len(set(role_codes)):
        raise RuntimeError("岗位码必须存在且不可重复。")
    maximum = (
        sum(int(item["points"]) for item in data["checkpoints"])
        + sum(int(item["points_success"]) for item in data["activities"])
        + int(data["story"]["order_points"])
        + int(data["story"]["easter_points"])
    )
    if maximum != 36:
        raise RuntimeError(f"配置满分应为 36，当前为 {maximum}。")
    start_at = datetime.fromisoformat(data["event"]["start_at"])
    end_at = datetime.fromisoformat(data["event"]["end_at"])
    if start_at.tzinfo is None or end_at.tzinfo is None or end_at <= start_at:
        raise RuntimeError("活动起止时间必须带时区，且结束时间晚于开始时间。")
    if data["event"].get("testing_mode"):
        testing = data.get("testing") or {}
        access_code = str(testing.get("access_code") or "")
        team_codes = testing.get("team_codes")
        if len(access_code) < 8:
            raise RuntimeError("演练模式必须配置至少 8 位的测试通道码。")
        if not isinstance(team_codes, list) or not team_codes or not all(
            isinstance(code, str) and code.strip() for code in team_codes
        ):
            raise RuntimeError("演练模式必须配置测试队伍编号列表。")


def load_settings(overrides: dict[str, Any] | None = None) -> Settings:
    overrides = overrides or {}
    config_path = Path(
        overrides.get("CONFIG_PATH")
        or os.environ.get("ORIENTATION_CONFIG")
        or ROOT / "config" / "event.local.json"
    ).expanduser().resolve()
    if not config_path.exists():
        raise RuntimeError(
            f"未找到私有活动配置 {config_path}。请复制 config/event.example.json 并填写真实值。"
        )
    data = json.loads(config_path.read_text(encoding="utf-8"))
    _validate(data)
    db_path = Path(
        overrides.get("DB_PATH")
        or os.environ.get("ORIENTATION_DB")
        or ROOT / "data" / "orientation-2026.sqlite3"
    ).expanduser().resolve()
    upload_dir = Path(
        overrides.get("UPLOAD_DIR")
        or os.environ.get("ORIENTATION_UPLOAD_DIR")
        or ROOT / "data" / "uploads"
    ).expanduser().resolve()
    session_secret = str(
        overrides.get("SESSION_SECRET")
        or os.environ.get("ORIENTATION_SESSION_SECRET")
        or data["security"].get("qr_secret", "development-only")
    )
    db_path.parent.mkdir(parents=True, exist_ok=True)
    upload_dir.mkdir(parents=True, exist_ok=True)
    upload_dir.chmod(0o700)
    return Settings(ROOT, config_path, db_path, upload_dir, session_secret, data)


def public_event(settings: Settings) -> dict[str, Any]:
    event = settings.event
    return {
        "id": event["id"],
        "title": event["title"],
        "subtitle": event["subtitle"],
        "location": event.get("location", ""),
        "start_at": event["start_at"],
        "end_at": event["end_at"],
        "wrong_answer_cooldown_seconds": event.get("wrong_answer_cooldown_seconds", 15),
        "npc_identity": settings.data.get("npc_identity", {}),
    }
