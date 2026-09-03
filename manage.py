from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from orientation.config import load_settings
from orientation.db import audit, init_db, transaction
from orientation.privacy import RetentionWindowOpen, cleanup_photos
from orientation.security import normalize_digits, sign_value


TEAM_CODE_RE = re.compile(r"^[A-Z0-9_-]{1,16}$")


def parse_roster(path: Path) -> list[tuple[str, str, str, str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"team_code", "team_name", "captain_student_id", "captain_phone", "members"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise SystemExit("CSV 缺少 team_code、team_name、captain_student_id、captain_phone 或 members 列。")
        result = []
        seen_codes: set[str] = set()
        seen_students: set[str] = set()
        for line, item in enumerate(reader, 2):
            members = [part.strip() for part in str(item.get("members") or "").split("|") if part.strip()]
            row = (
                str(item.get("team_code") or "").strip().upper(),
                str(item.get("team_name") or "").strip(),
                normalize_digits(item.get("captain_student_id")),
                normalize_digits(item.get("captain_phone")),
                json.dumps(members, ensure_ascii=False),
            )
            if not all(row[:4]) or not members:
                raise SystemExit(f"CSV 第 {line} 行存在空字段。")
            if not TEAM_CODE_RE.fullmatch(row[0]):
                raise SystemExit(f"CSV 第 {line} 行队伍码只能包含大写字母、数字、横线或下划线。")
            if len(row[1]) > 40 or any(len(member) > 32 for member in members):
                raise SystemExit(f"CSV 第 {line} 行队名或成员姓名过长。")
            if row[0] in seen_codes or row[2] in seen_students:
                raise SystemExit(f"CSV 第 {line} 行存在重复队伍码或队长学号。")
            if not 1 <= len(members) <= 8:
                raise SystemExit(f"CSV 第 {line} 行成员数量异常。")
            seen_codes.add(row[0])
            seen_students.add(row[2])
            result.append(row)
        return result


def import_roster(path: Path) -> None:
    settings = load_settings()
    init_db(settings)
    rows = parse_roster(path)
    with transaction(settings, immediate=True) as con:
        started = con.execute("SELECT COUNT(*) AS count FROM team_runs WHERE started_at IS NOT NULL").fetchone()["count"]
        if started:
            raise SystemExit("已有队伍开始比赛，不能导入报名表。")
        now = time.time()
        con.execute("DELETE FROM sessions WHERE actor_type = 'team'")
        con.execute("DELETE FROM teams")
        for row in rows:
            con.execute(
                """
                INSERT INTO teams(team_code, name, captain_student_id, captain_phone, members_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (*row, now, now),
            )
        audit(con, "system", "manage.py", "teams_import", "event", settings.event["id"], {"count": len(rows), "source": str(path)})
    print(f"已导入 {len(rows)} 支队伍。")


def backup() -> None:
    settings = load_settings()
    init_db(settings)
    target_dir = settings.root / "data" / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
    target_dir.mkdir(parents=True, exist_ok=False, mode=0o700)
    target_dir.chmod(0o700)
    target_db = target_dir / settings.db_path.name
    source = sqlite3.connect(str(settings.db_path))
    destination = sqlite3.connect(str(target_db))
    try:
        source.backup(destination)
    finally:
        source.close()
        destination.close()
    target_db.chmod(0o600)
    if settings.upload_dir.exists():
        shutil.copytree(settings.upload_dir, target_dir / "uploads", dirs_exist_ok=True)
        for item in (target_dir / "uploads").rglob("*"):
            item.chmod(0o700 if item.is_dir() else 0o600)
    config_copy = target_dir / "event.local.json"
    shutil.copy2(settings.config_path, config_copy)
    config_copy.chmod(0o600)
    print(target_dir)


def print_qr_urls(base_url: str) -> None:
    settings = load_settings()
    base = base_url.rstrip("/")
    for kind in ("start", "finish"):
        token = sign_value(settings, kind, settings.event["id"])
        print(f"{kind}: {base}/scan/{kind}?token={token}")


def scheduled_photo_cleanup(force: bool = False) -> None:
    settings = load_settings()
    init_db(settings)
    try:
        with transaction(settings, immediate=True) as con:
            result = cleanup_photos(
                con,
                settings,
                actor_type="system",
                actor_id="manage.py",
                force=force,
            )
    except RetentionWindowOpen as error:
        print(error)
        return
    print(f"已删除 {result['deleted']} 张，保留 {result['kept']} 张。")


def main() -> None:
    parser = argparse.ArgumentParser(description="燕园逐迹活动管理工具")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db")
    roster = sub.add_parser("import-roster")
    roster.add_argument("csv", type=Path)
    sub.add_parser("backup")
    qr = sub.add_parser("print-qr-urls")
    qr.add_argument("base_url")
    cleanup = sub.add_parser("cleanup-photos")
    cleanup.add_argument("--force", action="store_true", help="忽略7天追认窗口，仅用于演练库")
    args = parser.parse_args()
    if args.command == "init-db":
        settings = load_settings()
        init_db(settings)
        print(settings.db_path)
    elif args.command == "import-roster":
        import_roster(args.csv.resolve())
    elif args.command == "backup":
        backup()
    elif args.command == "print-qr-urls":
        print_qr_urls(args.base_url)
    elif args.command == "cleanup-photos":
        scheduled_photo_cleanup(args.force)


if __name__ == "__main__":
    main()
