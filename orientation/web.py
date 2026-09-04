from __future__ import annotations

import csv
import io
import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime
from typing import Any, Callable
from urllib.parse import urlsplit

import qrcode
from flask import Flask, Response, jsonify, make_response, request, send_file, send_from_directory
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import Settings, load_settings, public_event
from .db import (
    audit,
    get_meta,
    init_db,
    operation_result,
    read_connection,
    save_operation,
    set_meta,
    transaction,
)
from .game import (
    GameError,
    abandon_hidden,
    admin_dashboard,
    backfill_activity_score,
    backfill_checkpoint_score,
    confirmed_score,
    correct_activity_score,
    field_test_window,
    finish_blockers,
    finish_run,
    ranking,
    register_photo,
    review_photo,
    review_queue,
    reviewer_assignment,
    set_activity_todo,
    start_run,
    submit_checkpoint_answer,
    submit_story_result,
    team_state,
)
from .security import (
    COOKIE_NAME,
    SESSION_COOKIE_NAMES,
    create_session,
    delete_session,
    get_session,
    login_rate_limited,
    normalize_digits,
    record_login_attempt,
    sign_value,
)
from .privacy import RetentionWindowOpen, cleanup_photos
from .uploads import UploadError, delete_photo_file, photo_path, save_photo


OPERATION_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,120}$")
TEAM_CODE_RE = re.compile(r"^[A-Z0-9_-]{1,16}$")


def create_app(test_config: dict | None = None) -> Flask:
    settings = load_settings(test_config)
    init_db(settings)
    app = Flask(
        __name__,
        static_folder=str(settings.root / "static"),
        static_url_path="/static",
    )
    app.config.update(
        SETTINGS=settings,
        MAX_CONTENT_LENGTH=8 * 1024 * 1024,
        JSON_AS_ASCII=False,
        TESTING=bool((test_config or {}).get("TESTING", False)),
    )
    if os.environ.get("TRUST_PROXY") == "1":
        # Production binds Gunicorn to loopback, so exactly one Nginx proxy is trusted.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    def base_url() -> str:
        configured = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
        return configured or request.url_root.rstrip("/")

    def body() -> dict[str, Any]:
        return request.get_json(silent=True) or {}

    def require_testing_mode() -> dict[str, Any]:
        if not settings.event.get("testing_mode"):
            raise GameError("页面不存在。", 404)
        return settings.data.get("testing") or {}

    def test_dashboard_payload(con: sqlite3.Connection) -> dict[str, Any]:
        testing = require_testing_mode()
        configured_codes = [str(code).strip().upper() for code in testing.get("team_codes", [])]
        teams: list[dict[str, Any]] = []
        if configured_codes:
            placeholders = ",".join("?" for _ in configured_codes)
            rows = con.execute(
                f"""
                SELECT team_code, name, captain_student_id, members_json
                FROM teams WHERE team_code IN ({placeholders}) ORDER BY team_code
                """,
                configured_codes,
            ).fetchall()
            for row in rows:
                members = json.loads(row["members_json"])
                teams.append(
                    {
                        "team_code": row["team_code"],
                        "name": row["name"],
                        "captain_name": members[0] if members else "",
                        "captain_student_id": row["captain_student_id"],
                        "member_count": len(members),
                    }
                )
        run_counts = {
            row["status"]: int(row["count"])
            for row in con.execute(
                "SELECT status, COUNT(*) AS count FROM team_runs GROUP BY status"
            ).fetchall()
        }
        photo_counts = {
            row["status"]: int(row["count"])
            for row in con.execute(
                "SELECT status, COUNT(*) AS count FROM photo_submissions WHERE deleted_at IS NULL GROUP BY status"
            ).fetchall()
        }
        return {
            "server_time": time.time(),
            "gate": get_meta(con, "event_gate", settings.event.get("gate_default", "setup")),
            "results_published": get_meta(con, "results_published", "0") == "1",
            "start_url": f"{base_url()}/scan/start?token={sign_value(settings, 'start', settings.event['id'])}",
            "finish_url": f"{base_url()}/scan/finish?token={sign_value(settings, 'finish', settings.event['id'])}",
            "teams": teams,
            "staff_roles": [
                {
                    "id": role["id"],
                    "kind": role["kind"],
                    "label": role["label"],
                    "code": role["code"],
                }
                for role in settings.data["staff_roles"]
            ],
            "stats": {
                "teams": int(con.execute("SELECT COUNT(*) FROM teams").fetchone()[0]),
                "running": run_counts.get("running", 0),
                "finished": run_counts.get("finished", 0),
                "timed_out": run_counts.get("timed_out", 0),
                "pending_photos": photo_counts.get("pending", 0),
                "rejected_photos": photo_counts.get("rejected", 0),
                "activity_results": int(con.execute("SELECT COUNT(*) FROM activity_results").fetchone()[0]),
            },
        }

    def session_context_hint() -> str | None:
        explicit = str(
            request.headers.get("X-Session-Context")
            or request.args.get("context")
            or ""
        ).strip().lower()
        if explicit in SESSION_COOKIE_NAMES:
            return explicit
        if request.referrer:
            path = urlsplit(request.referrer).path
            if path.startswith("/staff"):
                return "staff"
            if path.startswith("/admin"):
                return "admin"
            if path.startswith("/test"):
                return "tester"
            if path == "/" or path.startswith("/scan/"):
                return "team"
        return None

    def request_session_candidates(
        con: sqlite3.Connection,
    ) -> list[tuple[sqlite3.Row, str, str]]:
        hint = session_context_hint()
        actor_types = list(SESSION_COOKIE_NAMES)
        if hint in actor_types:
            actor_types.remove(hint)
            actor_types.insert(0, hint)
        candidates: list[tuple[sqlite3.Row, str, str]] = []
        seen_tokens: set[str] = set()
        for actor_type in actor_types:
            cookie_name = SESSION_COOKIE_NAMES[actor_type]
            token = request.cookies.get(cookie_name)
            if not token or token in seen_tokens:
                continue
            seen_tokens.add(token)
            row = get_session(con, settings, token)
            if row and row["actor_type"] == actor_type:
                candidates.append((row, token, cookie_name))
        legacy_token = request.cookies.get(COOKIE_NAME)
        if legacy_token and legacy_token not in seen_tokens:
            row = get_session(con, settings, legacy_token)
            if row:
                candidates.append((row, legacy_token, COOKIE_NAME))
        return candidates

    def session_details(
        required: set[str] | None = None,
        csrf: bool = False,
    ) -> tuple[sqlite3.Row, str, str]:
        with transaction(settings) as con:
            candidates = request_session_candidates(con)
        eligible = [
            candidate
            for candidate in candidates
            if not required or candidate[0]["actor_type"] in required
        ]
        if csrf:
            csrf_token = request.headers.get("X-CSRF-Token", "")
            matched = next(
                (candidate for candidate in eligible if csrf_token == candidate[0]["csrf_token"]),
                None,
            )
            if matched:
                return matched
            if eligible:
                raise GameError("页面凭证已过期，请刷新后重试。", 403)
        elif eligible:
            return eligible[0]
        if not candidates:
            raise GameError("登录已失效，请重新进入。", 401)
        raise GameError("当前账号无权执行此操作。", 403)

    def session_row(required: set[str] | None = None, csrf: bool = False) -> sqlite3.Row:
        return session_details(required, csrf)[0]

    def operation_id() -> str:
        value = (
            request.headers.get("X-Operation-Id")
            or request.form.get("operation_id")
            or body().get("operation_id")
            or ""
        ).strip()
        if not OPERATION_RE.match(value):
            raise GameError("缺少有效的操作编号，请刷新后重试。")
        return value

    def idempotent(
        session: sqlite3.Row,
        endpoint: str,
        callback: Callable[[sqlite3.Connection, str], dict[str, Any]],
    ) -> dict[str, Any]:
        op_id = operation_id()
        actor_key = f"{session['actor_type']}:{session['actor_id']}"
        with transaction(settings, immediate=True) as con:
            try:
                existing = operation_result(con, op_id, actor_key, endpoint)
            except ValueError as error:
                raise GameError(str(error), 409) from error
            if existing is not None:
                return existing
            response = callback(con, op_id)
            save_operation(con, op_id, actor_key, endpoint, response)
            return response

    def serialize_session(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        result: dict[str, Any] = {
            "actor_type": row["actor_type"],
            "actor_id": row["actor_id"],
            "actor_label": row["actor_label"],
            "csrf_token": row["csrf_token"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
        }
        if row["actor_type"] == "staff":
            role = next((item for item in settings.data["staff_roles"] if item["id"] == row["actor_id"]), None)
            if role:
                result["staff_role"] = {key: value for key, value in role.items() if key != "code"}
        return result

    def bootstrap_payload(row: sqlite3.Row | None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "event": public_event(settings),
            "session": serialize_session(row),
            "test_channel_available": bool(settings.event.get("testing_mode")),
        }
        needs_write_lock = bool(row and row["actor_type"] in {"team", "admin"})
        with transaction(settings, immediate=needs_write_lock) as con:
            payload["gate"] = get_meta(con, "event_gate", settings.event.get("gate_default", "setup"))
            payload["results_published"] = get_meta(con, "results_published", "0") == "1"
            if row and row["actor_type"] == "team":
                payload["team_state"] = team_state(con, settings, int(row["actor_id"]), base_url())
            elif row and row["actor_type"] == "staff":
                role = next((item for item in settings.data["staff_roles"] if item["id"] == row["actor_id"]), None)
                if role and role["kind"] == "reviewer":
                    payload["review_assignment"] = None
                    payload["review_total_pending"] = len(review_queue(con, settings))
                    payload["review_reasons"] = settings.data.get("review_reasons", [])
            elif row and row["actor_type"] == "admin":
                payload["admin"] = admin_dashboard(con, settings)
                payload["review_queue"] = review_queue(con, settings)
                payload["review_reasons"] = settings.data.get("review_reasons", [])
            elif row and row["actor_type"] == "tester":
                payload["test_dashboard"] = test_dashboard_payload(con)
        return payload

    def set_session_cookie(
        response: Response,
        token: str,
        expires_at: float,
        actor_type: str,
    ) -> None:
        secure = request.is_secure or os.environ.get("COOKIE_SECURE") == "1"
        response.set_cookie(
            SESSION_COOKIE_NAMES[actor_type],
            token,
            httponly=True,
            secure=secure,
            samesite="Lax",
            expires=datetime.fromtimestamp(expires_at),
            path="/",
        )

    @app.after_request
    def security_headers(response: Response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=(self)"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob: data:; style-src 'self'; "
            "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
        )
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(GameError)
    def game_error(error: GameError):
        return jsonify({"error": str(error), **error.details}), error.status

    @app.errorhandler(UploadError)
    def upload_error(error: UploadError):
        return jsonify({"error": str(error)}), 400

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_error: RequestEntityTooLarge):
        return jsonify({"error": "上传内容超过 8MB，请压缩或重新拍摄。"}), 413

    @app.errorhandler(sqlite3.IntegrityError)
    def integrity_error(error: sqlite3.IntegrityError):
        app.logger.warning("database integrity error: %s", error)
        return jsonify({"error": "这次操作与已有记录冲突，请刷新后重试。"}), 409

    @app.errorhandler(sqlite3.OperationalError)
    def database_busy(error: sqlite3.OperationalError):
        app.logger.warning("database operational error: %s", error)
        return jsonify({"error": "服务器正忙，请稍后重试。"}), 503

    @app.get("/api/public")
    def api_public():
        with transaction(settings) as con:
            published = get_meta(con, "results_published", "0") == "1"
        return jsonify({"event": public_event(settings), "results_published": published})

    @app.get("/api/bootstrap")
    def api_bootstrap():
        with transaction(settings) as con:
            candidates = request_session_candidates(con)
        context = session_context_hint()
        candidate = next(
            (
                item
                for item in candidates
                if context is None or item[0]["actor_type"] == context
            ),
            None,
        )
        row = candidate[0] if candidate else None
        response = make_response(jsonify(bootstrap_payload(row)))
        if candidate and candidate[2] == COOKIE_NAME:
            set_session_cookie(
                response,
                candidate[1],
                float(row["expires_at"]),
                str(row["actor_type"]),
            )
        return response

    @app.post("/api/test/login")
    def tester_login():
        testing = require_testing_mode()
        data = body()
        nickname = str(data.get("nickname") or "").strip()[:24]
        code = str(data.get("code") or "").strip()
        if not nickname or not code:
            raise GameError("请输入测试人员昵称和测试通道码。")
        expected = str(os.environ.get("TESTER_CODE") or testing.get("access_code") or "")
        attempt_key = f"tester:{request.remote_addr}"
        valid = bool(expected) and secrets.compare_digest(code, expected)
        with transaction(settings, immediate=True) as con:
            if login_rate_limited(con, attempt_key, 12):
                raise GameError("测试通道登录尝试过多，请稍后再试。", 429)
            record_login_attempt(con, attempt_key, valid)
            if not valid:
                raise GameError("测试通道码不正确。", 401)
            token, _csrf, expires = create_session(con, settings, "tester", nickname, nickname)
            audit(con, "tester", nickname, "login", "test_channel", settings.event["id"], {})
        with transaction(settings) as con:
            row = get_session(con, settings, token)
        response = make_response(jsonify(bootstrap_payload(row)))
        set_session_cookie(response, token, expires, "tester")
        return response

    @app.get("/api/test/dashboard")
    def api_test_dashboard():
        session_row({"tester"})
        with transaction(settings) as con:
            return jsonify({"test_dashboard": test_dashboard_payload(con)})

    @app.post("/api/test/teams/<team_code>/enter")
    def api_test_enter_team(team_code: str):
        tester = session_row({"tester"}, csrf=True)
        testing = require_testing_mode()
        allowed = {str(code).strip().upper() for code in testing.get("team_codes", [])}
        normalized_code = team_code.strip().upper()
        if normalized_code not in allowed:
            raise GameError("这支队伍不在测试通道允许名单中。", 403)
        with transaction(settings, immediate=True) as con:
            team = con.execute(
                "SELECT * FROM teams WHERE team_code = ?", (normalized_code,)
            ).fetchone()
            if not team:
                raise GameError("测试队伍尚未导入。", 404)
            token, _csrf, expires = create_session(
                con,
                settings,
                "team",
                str(team["id"]),
                team["name"],
            )
            audit(
                con,
                "tester",
                tester["actor_id"],
                "test_team_enter",
                "team",
                str(team["id"]),
                {"team_code": normalized_code},
            )
        with transaction(settings) as con:
            row = get_session(con, settings, token)
        response = make_response(jsonify(bootstrap_payload(row)))
        set_session_cookie(response, token, expires, "team")
        return response

    @app.post("/api/team/login")
    def team_login():
        data = body()
        captain_name = str(data.get("captain_name") or "").strip()[:32]
        student_id = normalize_digits(data.get("student_id"))
        # Keep the old API payload usable for already-open test pages while the
        # player UI moves to captain name + student ID.
        phone = normalize_digits(data.get("phone"))
        if not student_id or (not captain_name and not phone):
            raise GameError("请输入报名时填写的队长姓名和学号。")
        attempt_key = f"team:{request.remote_addr}:{student_id}"
        with transaction(settings, immediate=True) as con:
            if login_rate_limited(con, attempt_key, int(settings.data["security"].get("max_login_attempts", 8))):
                raise GameError("登录尝试过多，请15分钟后再试或联系工作人员。", 429)
            candidate = con.execute(
                "SELECT * FROM teams WHERE captain_student_id = ?",
                (student_id,),
            ).fetchone()
            team = None
            if candidate:
                members = json.loads(candidate["members_json"])
                expected_name = str(members[0]).strip() if members else ""
                name_matches = bool(captain_name) and captain_name == expected_name
                legacy_phone_matches = bool(phone) and phone == candidate["captain_phone"]
                if name_matches or legacy_phone_matches:
                    team = candidate
            record_login_attempt(con, attempt_key, bool(team))
            if not team:
                raise GameError("没有匹配到队伍，请核对报名信息或联系总控。", 401)
            token, _csrf, expires = create_session(
                con, settings, "team", str(team["id"]), team["name"]
            )
            audit(con, "team", str(team["id"]), "login", "team", str(team["id"]), {})
        with transaction(settings) as con:
            row = get_session(con, settings, token)
        response = make_response(jsonify(bootstrap_payload(row)))
        set_session_cookie(response, token, expires, "team")
        return response

    @app.post("/api/staff/login")
    def staff_login():
        data = body()
        code = str(data.get("code") or "").strip()
        nickname = str(data.get("nickname") or "").strip()[:24]
        if not code or not nickname:
            raise GameError("请输入岗位码和工作人员昵称。")
        role = next((item for item in settings.data["staff_roles"] if item["code"] == code), None)
        attempt_key = f"staff:{request.remote_addr}:{code[:4]}"
        with transaction(settings, immediate=True) as con:
            if login_rate_limited(con, attempt_key, 12):
                raise GameError("岗位登录尝试过多，请稍后再试。", 429)
            record_login_attempt(con, attempt_key, bool(role))
            if not role:
                raise GameError("岗位码不正确。", 401)
            token, _csrf, expires = create_session(con, settings, "staff", role["id"], nickname)
            audit(con, "staff", f"{role['id']}:{nickname}", "login", "staff_role", role["id"], {})
        with transaction(settings) as con:
            row = get_session(con, settings, token)
        response = make_response(jsonify(bootstrap_payload(row)))
        set_session_cookie(response, token, expires, "staff")
        return response

    @app.post("/api/admin/login")
    def admin_login():
        data = body()
        password = str(data.get("password") or "")
        nickname = str(data.get("nickname") or "总控").strip()[:24] or "总控"
        expected = os.environ.get("ADMIN_PASSWORD") or settings.data["security"].get("admin_password", "")
        attempt_key = f"admin:{request.remote_addr}"
        with transaction(settings, immediate=True) as con:
            if login_rate_limited(con, attempt_key, 10):
                raise GameError("总控登录尝试过多，请稍后再试。", 429)
            valid = bool(expected) and password == expected
            record_login_attempt(con, attempt_key, valid)
            if not valid:
                raise GameError("总控密码不正确。", 401)
            token, _csrf, expires = create_session(con, settings, "admin", nickname, nickname)
            audit(con, "admin", nickname, "login", "admin", nickname, {})
        with transaction(settings) as con:
            row = get_session(con, settings, token)
        response = make_response(jsonify(bootstrap_payload(row)))
        set_session_cookie(response, token, expires, "admin")
        return response

    @app.post("/api/logout")
    def logout():
        row, token, cookie_name = session_details(
            {"team", "staff", "admin", "tester"}, csrf=True
        )
        with transaction(settings, immediate=row["actor_type"] == "staff") as con:
            if row["actor_type"] == "staff":
                role = next((item for item in settings.data["staff_roles"] if item["id"] == row["actor_id"]), None)
                if role and role["kind"] == "reviewer":
                    reviewer_assignment(
                        con,
                        settings,
                        f"{row['actor_id']}:{row['actor_label']}",
                        paused=True,
                    )
            delete_session(con, settings, token)
            audit(con, row["actor_type"], row["actor_id"], "logout", row["actor_type"], row["actor_id"], {})
        response = make_response(jsonify({"ok": True}))
        response.delete_cookie(cookie_name, path="/")
        if request.cookies.get(COOKIE_NAME) == token and cookie_name != COOKIE_NAME:
            response.delete_cookie(COOKIE_NAME, path="/")
        return response

    @app.get("/api/team/state")
    def get_team_state():
        row = session_row({"team"})
        with transaction(settings, immediate=True) as con:
            state = team_state(con, settings, int(row["actor_id"]), base_url())
        return jsonify({"state": state})

    @app.post("/api/team/start")
    def api_team_start():
        row = session_row({"team"}, csrf=True)
        data = body()

        def action(con: sqlite3.Connection, op_id: str):
            start_run(con, settings, int(row["actor_id"]), str(data.get("token") or ""), op_id)
            return {"state": team_state(con, settings, int(row["actor_id"]), base_url())}

        return jsonify(idempotent(row, "team.start", action))

    @app.post("/api/team/finish")
    def api_team_finish():
        row = session_row({"team"}, csrf=True)
        data = body()

        def action(con: sqlite3.Connection, op_id: str):
            result = finish_run(con, settings, int(row["actor_id"]), str(data.get("token") or ""), op_id)
            return {
                "result": result,
                "state": team_state(con, settings, int(row["actor_id"]), base_url()),
            }

        return jsonify(idempotent(row, "team.finish", action))

    @app.post("/api/team/activities/<activity_id>/todo")
    def api_team_activity_todo(activity_id: str):
        row = session_row({"team"}, csrf=True)
        data = body()
        if not isinstance(data.get("checked"), bool):
            raise GameError("待办状态必须为勾选或未勾选。")

        def action(con: sqlite3.Connection, _op_id: str):
            result = set_activity_todo(
                con,
                settings,
                int(row["actor_id"]),
                activity_id,
                data["checked"],
            )
            return {
                "result": result,
                "state": team_state(con, settings, int(row["actor_id"]), base_url()),
            }

        return jsonify(idempotent(row, f"activity.todo:{activity_id.upper()}", action))

    @app.post("/api/team/checkpoints/<checkpoint_id>/answer")
    def api_checkpoint_answer(checkpoint_id: str):
        row = session_row({"team"}, csrf=True)
        data = body()

        def action(con: sqlite3.Connection, _op_id: str):
            result = submit_checkpoint_answer(con, settings, int(row["actor_id"]), checkpoint_id, data.get("answer") or "")
            return {"result": result, "state": team_state(con, settings, int(row["actor_id"]), base_url())}

        return jsonify(idempotent(row, f"checkpoint.answer:{checkpoint_id}", action))

    @app.post("/api/team/checkpoints/<checkpoint_id>/photo")
    def api_checkpoint_photo(checkpoint_id: str):
        row = session_row({"team"}, csrf=True)
        op_id = operation_id()
        actor_key = f"team:{row['actor_id']}"
        endpoint = f"checkpoint.photo:{checkpoint_id}"
        with transaction(settings) as con:
            try:
                existing = operation_result(con, op_id, actor_key, endpoint)
            except ValueError as error:
                raise GameError(str(error), 409) from error
        if existing is not None:
            return jsonify(existing)
        file = request.files.get("photo")
        if not file:
            raise UploadError("请选择一张全队合照。")
        saved = save_photo(settings, file.read())
        try:
            with transaction(settings, immediate=True) as con:
                try:
                    existing = operation_result(con, op_id, actor_key, endpoint)
                except ValueError as error:
                    raise GameError(str(error), 409) from error
                if existing is not None:
                    delete_photo_file(settings, saved.storage_name)
                    return jsonify(existing)
                photo_id = register_photo(con, settings, int(row["actor_id"]), checkpoint_id, saved)
                response_data = {
                    "photo_id": photo_id,
                    "state": team_state(con, settings, int(row["actor_id"]), base_url()),
                }
                save_operation(con, op_id, actor_key, endpoint, response_data)
                return jsonify(response_data)
        except Exception:
            delete_photo_file(settings, saved.storage_name)
            raise

    @app.post("/api/team/checkpoints/<checkpoint_id>/abandon")
    def api_checkpoint_abandon(checkpoint_id: str):
        row = session_row({"team"}, csrf=True)

        def action(con: sqlite3.Connection, _op_id: str):
            abandon_hidden(con, settings, int(row["actor_id"]), checkpoint_id)
            return {"state": team_state(con, settings, int(row["actor_id"]), base_url())}

        return jsonify(idempotent(row, f"checkpoint.abandon:{checkpoint_id}", action))

    @app.post("/api/team/story/<kind>")
    def api_story(kind: str):
        row = session_row({"team"}, csrf=True)
        data = body()

        def action(con: sqlite3.Connection, _op_id: str):
            value = data.get("order") if kind == "order" else data.get("answer")
            result = submit_story_result(con, settings, int(row["actor_id"]), kind, value)
            return {"result": result, "state": team_state(con, settings, int(row["actor_id"]), base_url())}

        return jsonify(idempotent(row, f"story:{kind}", action))

    def qr_response(target: str) -> Response:
        image = qrcode.make(target)
        output = io.BytesIO()
        image.save(output, format="PNG")
        output.seek(0)
        return send_file(output, mimetype="image/png", max_age=0)

    @app.get("/api/review/queue")
    def api_review_queue():
        session_row({"admin"})
        with transaction(settings) as con:
            queue = review_queue(con, settings)
        return jsonify({"queue": queue, "reasons": settings.data.get("review_reasons", [])})

    @app.post("/api/review/assignment")
    def api_review_assignment():
        row = session_row({"staff"}, csrf=True)
        role = next(item for item in settings.data["staff_roles"] if item["id"] == row["actor_id"])
        if role["kind"] != "reviewer":
            raise GameError("当前岗位不能审核照片。", 403)
        paused = body().get("paused") is True
        reviewer_key = f"{row['actor_id']}:{row['actor_label']}"
        with transaction(settings, immediate=True) as con:
            result = reviewer_assignment(con, settings, reviewer_key, paused=paused)
        return jsonify({**result, "reasons": settings.data.get("review_reasons", [])})

    @app.post("/api/review/photos/<int:photo_id>/decision")
    def api_review_decision(photo_id: int):
        row = session_row({"staff", "admin"}, csrf=True)
        if row["actor_type"] == "staff":
            role = next(item for item in settings.data["staff_roles"] if item["id"] == row["actor_id"])
            if role["kind"] != "reviewer":
                raise GameError("当前岗位不能审核照片。", 403)
        data = body()
        reviewer_key = f"{row['actor_id']}:{row['actor_label']}"

        def action(con: sqlite3.Connection, _op_id: str):
            review_photo(
                con,
                settings,
                photo_id,
                str(data.get("decision") or ""),
                reviewer_key,
                str(data.get("reason") or ""),
                str(data.get("note") or ""),
                require_claim=row["actor_type"] == "staff",
            )
            return {"ok": True, "queue": review_queue(con, settings)}

        return jsonify(idempotent(row, f"review.photo:{photo_id}", action))

    @app.get("/api/photos/<int:photo_id>")
    def protected_photo(photo_id: int):
        row = session_row({"team", "staff", "admin"})
        with transaction(settings) as con:
            photo = con.execute("SELECT * FROM photo_submissions WHERE id = ? AND deleted_at IS NULL", (photo_id,)).fetchone()
            if not photo:
                raise GameError("照片不存在或已经删除。", 404)
            if row["actor_type"] == "team" and int(row["actor_id"]) != photo["team_id"]:
                raise GameError("无权查看其他队伍照片。", 403)
            if row["actor_type"] == "staff":
                role = next(item for item in settings.data["staff_roles"] if item["id"] == row["actor_id"])
                if role["kind"] != "reviewer":
                    raise GameError("当前岗位无权查看合照。", 403)
        path = photo_path(settings, photo["storage_name"])
        if not path.exists():
            raise GameError("照片文件不存在。", 404)
        response = send_file(path, mimetype=photo["mime_type"], max_age=0)
        response.headers["Content-Disposition"] = "inline"
        return response

    @app.get("/api/admin/dashboard")
    def api_admin_dashboard():
        session_row({"admin"})
        with transaction(settings, immediate=True) as con:
            result = admin_dashboard(con, settings)
        return jsonify(result)

    @app.get("/api/admin/teams/<team_code>")
    def api_admin_team_detail(team_code: str):
        session_row({"admin"})
        with transaction(settings, immediate=True) as con:
            team = con.execute(
                "SELECT * FROM teams WHERE team_code = ?", (team_code.strip().upper(),)
            ).fetchone()
            if not team:
                raise GameError("没有找到这支队伍。", 404)
            state = team_state(con, settings, int(team["id"]), base_url())
            activity_results = [
                dict(item)
                for item in con.execute(
                    "SELECT * FROM activity_results WHERE team_id = ? ORDER BY created_at",
                    (team["id"],),
                ).fetchall()
            ]
            adjustments = [
                dict(item)
                for item in con.execute(
                    "SELECT * FROM score_adjustments WHERE team_id = ? ORDER BY created_at",
                    (team["id"],),
                ).fetchall()
            ]
        return jsonify(
            {"state": state, "activity_results": activity_results, "adjustments": adjustments}
        )

    @app.get("/api/admin/photos/archive-candidates")
    def api_admin_archive_candidates():
        session_row({"admin"})
        with transaction(settings) as con:
            rows = con.execute(
                """
                SELECT photos.id, photos.team_id, photos.checkpoint_id,
                       photos.selected_for_archive, photos.reviewed_at,
                       teams.team_code, teams.name AS team_name, teams.members_json
                FROM photo_submissions AS photos
                JOIN teams ON teams.id = photos.team_id
                WHERE photos.status = 'approved' AND photos.deleted_at IS NULL
                ORDER BY photos.reviewed_at DESC, photos.id DESC
                """
            ).fetchall()
            candidates = []
            for photo in rows:
                members = json.loads(photo["members_json"])
                consents = {
                    item["member_name"]: bool(item["consent"])
                    for item in con.execute(
                        "SELECT member_name, consent FROM photo_consents WHERE team_id = ?",
                        (photo["team_id"],),
                    ).fetchall()
                }
                candidates.append(
                    {
                        "id": photo["id"],
                        "team_code": photo["team_code"],
                        "team_name": photo["team_name"],
                        "checkpoint_id": photo["checkpoint_id"],
                        "selected": bool(photo["selected_for_archive"]),
                        "consented_count": sum(1 for member in members if consents.get(member)),
                        "member_count": len(members),
                        "all_consented": bool(members)
                        and all(consents.get(member, False) for member in members),
                        "photo_url": f"/api/photos/{photo['id']}",
                    }
                )
        return jsonify({"photos": candidates})

    @app.post("/api/admin/activity-results/correct")
    def api_admin_correct_activity():
        row = session_row({"admin"}, csrf=True)
        data = body()
        team_code = str(data.get("team_code") or "").strip().upper()
        activity_id = str(data.get("activity_id") or "").strip().upper()
        reason = str(data.get("reason") or "").strip()
        try:
            points = int(data.get("points"))
        except (TypeError, ValueError):
            raise GameError("纠错分数必须是1分或2分。")

        def action(con: sqlite3.Connection, _op_id: str):
            message = correct_activity_score(
                con, settings, team_code, activity_id, points, reason, row["actor_id"]
            )
            return {"ok": True, "message": message}

        return jsonify(
            idempotent(row, f"admin.activity.correct:{team_code}:{activity_id}", action)
        )

    @app.post("/api/admin/checkpoints/backfill")
    def api_admin_backfill_checkpoint():
        row = session_row({"admin"}, csrf=True)
        data = body()
        team_code = str(data.get("team_code") or "").strip().upper()
        checkpoint_id = str(data.get("checkpoint_id") or "").strip().upper()
        reason = str(data.get("reason") or "").strip()

        def action(con: sqlite3.Connection, _op_id: str):
            message = backfill_checkpoint_score(
                con, settings, team_code, checkpoint_id, reason, row["actor_id"]
            )
            return {"ok": True, "message": message}

        return jsonify(
            idempotent(
                row,
                f"admin.checkpoint.backfill:{team_code}:{checkpoint_id}",
                action,
            )
        )

    @app.post("/api/admin/activity-results/backfill")
    def api_admin_backfill_activity():
        row = session_row({"admin"}, csrf=True)
        data = body()
        team_code = str(data.get("team_code") or "").strip().upper()
        activity_id = str(data.get("activity_id") or "").strip().upper()
        reason = str(data.get("reason") or "").strip()
        try:
            points = int(data.get("points"))
        except (TypeError, ValueError):
            raise GameError("纸面项目分数必须是1分或2分。")

        def action(con: sqlite3.Connection, op_id: str):
            message = backfill_activity_score(
                con,
                settings,
                team_code,
                activity_id,
                points,
                reason,
                row["actor_id"],
                op_id,
            )
            return {"ok": True, "message": message}

        return jsonify(
            idempotent(
                row,
                f"admin.activity.backfill:{team_code}:{activity_id}",
                action,
            )
        )

    @app.post("/api/admin/teams/import")
    def admin_import_teams():
        row = session_row({"admin"}, csrf=True)
        upload = request.files.get("file")
        if not upload:
            raise GameError("请选择队伍 CSV 文件。")
        try:
            text = upload.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise GameError("队伍表必须保存为 UTF-8 CSV。")
        reader = csv.DictReader(io.StringIO(text))
        required = {"team_code", "team_name", "captain_student_id", "captain_phone", "members"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise GameError("CSV 缺少 team_code、team_name、captain_student_id、captain_phone 或 members 列。")
        parsed = []
        seen_codes: set[str] = set()
        seen_students: set[str] = set()
        for line, item in enumerate(reader, 2):
            team_code = str(item.get("team_code") or "").strip().upper()
            name = str(item.get("team_name") or "").strip()
            student = normalize_digits(item.get("captain_student_id"))
            phone = normalize_digits(item.get("captain_phone"))
            members = [part.strip() for part in str(item.get("members") or "").split("|") if part.strip()]
            if not team_code or not name or not student or not phone or not members:
                raise GameError(f"CSV 第 {line} 行存在空字段。")
            if not TEAM_CODE_RE.fullmatch(team_code):
                raise GameError(f"CSV 第 {line} 行队伍码只能包含大写字母、数字、横线或下划线。")
            if len(name) > 40 or any(len(member) > 32 for member in members):
                raise GameError(f"CSV 第 {line} 行队名或成员姓名过长。")
            if team_code in seen_codes or student in seen_students:
                raise GameError(f"CSV 第 {line} 行存在重复队伍码或队长学号。")
            if not 1 <= len(members) <= 8:
                raise GameError(f"CSV 第 {line} 行成员数量异常。")
            seen_codes.add(team_code)
            seen_students.add(student)
            parsed.append((team_code, name, student, phone, json.dumps(members, ensure_ascii=False)))
        if not parsed:
            raise GameError("CSV 中没有队伍记录。")
        def action(con: sqlite3.Connection, _op_id: str):
            started = con.execute("SELECT COUNT(*) AS count FROM team_runs WHERE started_at IS NOT NULL").fetchone()["count"]
            if started:
                raise GameError("已有队伍开始比赛，不能再整体导入报名表。", 409)
            now = time.time()
            con.execute("DELETE FROM sessions WHERE actor_type = 'team'")
            con.execute("DELETE FROM teams")
            for item in parsed:
                con.execute(
                    """
                    INSERT INTO teams(team_code, name, captain_student_id, captain_phone, members_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*item, now, now),
                )
            audit(con, "admin", row["actor_id"], "teams_import", "event", settings.event["id"], {"count": len(parsed)})
            return {"ok": True, "count": len(parsed), "message": f"已导入 {len(parsed)} 支队伍。"}

        return jsonify(idempotent(row, "admin.teams.import", action))

    @app.post("/api/admin/gate")
    def admin_set_gate():
        row = session_row({"admin"}, csrf=True)
        data = body()
        gate = str(data.get("gate") or "")
        if gate not in {"setup", "open", "locked"}:
            raise GameError("活动状态无效。")

        def action(con: sqlite3.Connection, _op_id: str):
            set_meta(con, "event_gate", gate)
            audit(con, "admin", row["actor_id"], "event_gate", "event", settings.event["id"], {"gate": gate})
            return {"ok": True, "gate": gate}

        return jsonify(idempotent(row, "admin.gate", action))

    @app.post("/api/admin/field-test-window")
    def admin_set_field_test_window():
        row = session_row({"admin"}, csrf=True)
        data = body()
        enabled = data.get("enabled") is not False
        team_code = str(data.get("team_code") or "").strip().upper()
        if enabled:
            if not TEAM_CODE_RE.fullmatch(team_code):
                raise GameError("请选择有效的测试队伍。")
            try:
                duration_minutes = int(data.get("duration_minutes", 30))
            except (TypeError, ValueError):
                raise GameError("测试窗口时长无效。")
            if duration_minutes not in {15, 30, 60, 120}:
                raise GameError("测试窗口只能开启15、30、60或120分钟。")
        else:
            duration_minutes = 0

        def action(con: sqlite3.Connection, _op_id: str):
            previous = field_test_window(con)
            if enabled:
                team = con.execute(
                    "SELECT id, team_code FROM teams WHERE team_code = ?", (team_code,)
                ).fetchone()
                if not team:
                    raise GameError("没有找到这支测试队伍，请先导入测试名单。", 404)
                until = time.time() + duration_minutes * 60
                set_meta(con, "field_test_team_code", team_code)
                set_meta(con, "field_test_until", str(until))
                audit(
                    con,
                    "admin",
                    row["actor_id"],
                    "field_test_window_open",
                    "team",
                    str(team["id"]),
                    {"team_code": team_code, "duration_minutes": duration_minutes, "until": until},
                )
                return {
                    "ok": True,
                    "field_test": field_test_window(con),
                    "message": f"{team_code} 的现场测试窗口已开启 {duration_minutes} 分钟。",
                }
            set_meta(con, "field_test_until", "0")
            audit(
                con,
                "admin",
                row["actor_id"],
                "field_test_window_close",
                "event",
                settings.event["id"],
                {"team_code": previous["team_code"]},
            )
            return {
                "ok": True,
                "field_test": field_test_window(con),
                "message": "现场测试窗口已关闭，正式活动时段规则已恢复。",
            }

        return jsonify(idempotent(row, "admin.field-test-window", action))

    @app.post("/api/admin/field-test-reset")
    def admin_reset_field_test_team():
        row = session_row({"admin"}, csrf=True)
        data = body()
        team_code = str(data.get("team_code") or "").strip().upper()
        if not TEAM_CODE_RE.fullmatch(team_code):
            raise GameError("请选择有效的测试队伍。")

        def action(con: sqlite3.Connection, _op_id: str):
            configured_code = get_meta(con, "field_test_team_code", "").strip().upper()
            if team_code != configured_code:
                raise GameError("只能清空当前测试窗口所绑定的队伍。", 409)
            team = con.execute(
                "SELECT id FROM teams WHERE team_code = ?", (team_code,)
            ).fetchone()
            if not team:
                raise GameError("没有找到这支测试队伍。", 404)
            team_id = int(team["id"])
            photo_names = [
                item["storage_name"]
                for item in con.execute(
                    "SELECT storage_name FROM photo_submissions WHERE team_id = ?",
                    (team_id,),
                ).fetchall()
            ]
            for table in (
                "photo_submissions",
                "checkpoint_attempts",
                "activity_results",
                "activity_todos",
                "story_results",
                "score_adjustments",
                "photo_consents",
                "team_runs",
            ):
                con.execute(f"DELETE FROM {table} WHERE team_id = ?", (team_id,))
            con.execute(
                "DELETE FROM sessions WHERE actor_type = 'team' AND actor_id = ?",
                (str(team_id),),
            )
            con.execute(
                "DELETE FROM operations WHERE actor_key = ?", (f"team:{team_id}",)
            )
            now = time.time()
            con.execute(
                "INSERT INTO team_runs(team_id, status, updated_at) VALUES (?, 'ready', ?)",
                (team_id, now),
            )
            audit(
                con,
                "admin",
                row["actor_id"],
                "field_test_team_reset",
                "team",
                str(team_id),
                {"team_code": team_code, "photo_count": len(photo_names)},
            )
            return {
                "ok": True,
                "message": f"{team_code} 已恢复为尚未起跑，作答、照片、剧情、待办和积分均已清空。",
                "photo_storage_names": photo_names,
            }

        result = idempotent(row, f"admin.field-test-reset:{team_code}", action)
        for storage_name in result.pop("photo_storage_names", []):
            delete_photo_file(settings, storage_name)
        return jsonify(result)

    @app.post("/api/admin/results/publish")
    def admin_publish_results():
        row = session_row({"admin"}, csrf=True)
        data = body()
        published = bool(data.get("published", True))

        def action(con: sqlite3.Connection, _op_id: str):
            set_meta(con, "results_published", "1" if published else "0")
            audit(con, "admin", row["actor_id"], "results_publish", "event", settings.event["id"], {"published": published})
            return {"ok": True, "published": published}

        return jsonify(idempotent(row, "admin.results.publish", action))

    @app.get("/api/results")
    def public_results():
        with transaction(settings, immediate=True) as con:
            if get_meta(con, "results_published", "0") != "1":
                raise GameError("成绩尚未发布。", 404)
            board = ranking(con, settings)
        public = [
            {
                "rank": item["rank"],
                "team_name": item["team_name"],
                "finished": item["finished"],
                "status": item["status"],
                "score": item["score"],
                "duration_seconds": item["duration_seconds"],
            }
            for item in board
        ]
        return jsonify({"event": public_event(settings), "results": public})

    @app.get("/api/admin/results.csv")
    def admin_export_results():
        session_row({"admin"})
        with transaction(settings, immediate=True) as con:
            board = ranking(con, settings)
        output = io.StringIO()
        writer = csv.writer(output)
        keys = ["rank", "team_code", "team_name", "finished", "status", "score", "duration_seconds", "started_at", "finished_at"]
        writer.writerow(keys)
        for item in board:
            writer.writerow([item[key] for key in keys])
        return Response("\ufeff" + output.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=orientation-results.csv"})

    @app.post("/api/admin/score-adjustments")
    def admin_score_adjustment():
        row = session_row({"admin"}, csrf=True)
        data = body()
        team_code = str(data.get("team_code") or "").strip().upper()
        reason = str(data.get("reason") or "").strip()
        try:
            points = int(data.get("points"))
        except (TypeError, ValueError):
            raise GameError("补录分数必须是整数。")
        if not reason or not -36 <= points <= 36 or points == 0:
            raise GameError("请填写原因，并输入 -36 到 36 之间的非零分数。")

        def action(con: sqlite3.Connection, op_id: str):
            team = con.execute("SELECT * FROM teams WHERE team_code = ?", (team_code,)).fetchone()
            if not team:
                raise GameError("没有找到这支队伍。", 404)
            next_score = confirmed_score(con, team["id"]) + points
            if not 0 <= next_score <= 36:
                raise GameError("补录后总分必须保持在 0 到 36 分之间。", 409)
            con.execute(
                "INSERT INTO score_adjustments(team_id, points, reason, actor_id, operation_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (team["id"], points, reason, row["actor_id"], op_id, time.time()),
            )
            audit(con, "admin", row["actor_id"], "score_adjustment", "team", str(team["id"]), {"points": points, "reason": reason})
            return {"ok": True, "message": f"已为{team['name']}补录 {points:+d} 分。"}

        return jsonify(idempotent(row, f"admin.score:{team_code}", action))

    @app.post("/api/admin/runs/<team_code>/backfill")
    def admin_run_backfill(team_code: str):
        row = session_row({"admin"}, csrf=True)
        data = body()
        reason = str(data.get("reason") or "").strip()
        if not reason:
            raise GameError("补录必须填写纸质记录或故障原因。")

        def parse_timestamp(value: Any) -> float | None:
            if value in {None, ""}:
                return None
            if isinstance(value, (int, float)):
                return float(value)
            parsed = datetime.fromisoformat(str(value))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=settings.start_at.tzinfo)
            return parsed.timestamp()

        try:
            started_at = parse_timestamp(data.get("started_at"))
            finished_at = parse_timestamp(data.get("finished_at"))
        except ValueError:
            raise GameError("时间格式无效，请使用带日期的 ISO 时间。")
        if not started_at and not finished_at:
            raise GameError("至少填写开始或结束时间。")

        def action(con: sqlite3.Connection, _op_id: str):
            team = con.execute("SELECT * FROM teams WHERE team_code = ?", (team_code.upper(),)).fetchone()
            if not team:
                raise GameError("没有找到这支队伍。", 404)
            now = time.time()
            con.execute("INSERT OR IGNORE INTO team_runs(team_id, status, updated_at) VALUES (?, 'ready', ?)", (team["id"], now))
            run = con.execute("SELECT * FROM team_runs WHERE team_id = ?", (team["id"],)).fetchone()
            next_start = started_at or run["started_at"]
            next_finish = finished_at or run["finished_at"]
            if next_start and next_finish and next_finish < next_start:
                raise GameError("结束时间不能早于开始时间。")
            if next_finish:
                blockers = finish_blockers(con, settings, team["id"])
                checkpoint_kinds = {item["id"]: item["kind"] for item in settings.checkpoints}
                mandatory = [
                    item for item in blockers
                    if checkpoint_kinds.get(item["checkpoint_id"]) == "mandatory"
                ]
                if mandatory:
                    raise GameError(
                        "仍有必过点未双通过，请先按纸面记录补录对应点位。",
                        409,
                        {"blockers": mandatory},
                    )
                hidden_ids = [
                    item["checkpoint_id"] for item in blockers
                    if checkpoint_kinds.get(item["checkpoint_id"]) == "hidden"
                ]
                for checkpoint_id in hidden_ids:
                    attempt = con.execute(
                        "SELECT * FROM checkpoint_attempts WHERE team_id = ? AND checkpoint_id = ?",
                        (team["id"], checkpoint_id),
                    ).fetchone()
                    if attempt and attempt["latest_photo_id"]:
                        con.execute(
                            "UPDATE photo_submissions SET status = 'abandoned', reviewed_at = ? WHERE id = ? AND status IN ('pending', 'rejected')",
                            (now, attempt["latest_photo_id"]),
                        )
                    con.execute(
                        "UPDATE checkpoint_attempts SET abandoned = 1, photo_status = 'abandoned', points_awarded = 0, completed_at = NULL, updated_at = ? WHERE team_id = ? AND checkpoint_id = ?",
                        (now, team["id"], checkpoint_id),
                    )
            status = "finished" if next_finish else ("running" if next_start else "ready")
            con.execute(
                "UPDATE team_runs SET status = ?, started_at = ?, finished_at = ?, updated_at = ? WHERE team_id = ?",
                (status, next_start, next_finish, now, team["id"]),
            )
            audit(con, "admin", row["actor_id"], "run_backfill", "team", str(team["id"]), {"started_at": started_at, "finished_at": finished_at, "hidden_abandoned": hidden_ids if next_finish else [], "reason": reason})
            return {"ok": True, "message": f"已补录{team['name']}的计时记录。"}

        return jsonify(idempotent(row, f"admin.run:{team_code.upper()}", action))

    @app.post("/api/admin/consents/import")
    def admin_import_consents():
        row = session_row({"admin"}, csrf=True)
        upload = request.files.get("file")
        if not upload:
            raise GameError("请选择追认结果 CSV。")
        try:
            reader = csv.DictReader(io.StringIO(upload.read().decode("utf-8-sig")))
        except UnicodeDecodeError:
            raise GameError("追认表必须保存为 UTF-8 CSV。")
        required = {"team_code", "member_name", "consent"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise GameError("追认 CSV 缺少 team_code、member_name、consent 列。")
        parsed = []
        for line, item in enumerate(reader, 2):
            team_code = str(item.get("team_code") or "").strip().upper()
            member = str(item.get("member_name") or "").strip()
            raw_consent = str(item.get("consent") or "").strip().lower()
            if raw_consent in {"1", "yes", "y", "是", "同意"}:
                consent = 1
            elif raw_consent in {"0", "no", "n", "否", "不同意"}:
                consent = 0
            else:
                raise GameError(f"追认 CSV 第 {line} 行 consent 无法识别。")
            parsed.append((team_code, member, consent))
        def action(con: sqlite3.Connection, _op_id: str):
            now = time.time()
            for team_code, member, consent in parsed:
                team = con.execute("SELECT * FROM teams WHERE team_code = ?", (team_code,)).fetchone()
                if not team or member not in json.loads(team["members_json"]):
                    raise GameError(f"{team_code} 中没有成员“{member}”。")
                con.execute(
                    """
                    INSERT INTO photo_consents(team_id, member_name, consent, source, updated_at)
                    VALUES (?, ?, ?, 'post_event_csv', ?)
                    ON CONFLICT(team_id, member_name) DO UPDATE SET
                        consent = excluded.consent, source = excluded.source, updated_at = excluded.updated_at
                    """,
                    (team["id"], member, consent, now),
                )
            audit(con, "admin", row["actor_id"], "consents_import", "event", settings.event["id"], {"count": len(parsed)})
            return {"ok": True, "count": len(parsed), "message": f"已导入 {len(parsed)} 条追认记录。"}

        return jsonify(idempotent(row, "admin.consents.import", action))

    @app.post("/api/admin/photos/<int:photo_id>/archive-selection")
    def admin_select_photo(photo_id: int):
        row = session_row({"admin"}, csrf=True)
        selected = bool(body().get("selected", True))

        def action(con: sqlite3.Connection, _op_id: str):
            photo = con.execute("SELECT * FROM photo_submissions WHERE id = ?", (photo_id,)).fetchone()
            if not photo:
                raise GameError("没有找到这张照片。", 404)
            con.execute("UPDATE photo_submissions SET selected_for_archive = ? WHERE id = ?", (int(selected), photo_id))
            audit(con, "admin", row["actor_id"], "photo_archive_selection", "photo", str(photo_id), {"selected": selected})
            return {"ok": True, "selected": selected}

        return jsonify(idempotent(row, f"admin.photo.select:{photo_id}", action))

    @app.post("/api/admin/photos/cleanup")
    def admin_cleanup_photos():
        row = session_row({"admin"}, csrf=True)
        force = bool(body().get("force", False))
        def action(con: sqlite3.Connection, _op_id: str):
            try:
                return cleanup_photos(
                    con,
                    settings,
                    actor_type="admin",
                    actor_id=row["actor_id"],
                    force=force,
                )
            except RetentionWindowOpen as error:
                raise GameError(str(error), 409) from error

        return jsonify(idempotent(row, "admin.photos.cleanup", action))

    @app.get("/api/admin/event-qr/<kind>.png")
    def admin_event_qr(kind: str):
        session_row({"admin"})
        if kind not in {"start", "finish"}:
            raise GameError("二维码类型无效。", 404)
        token = sign_value(settings, kind, settings.event["id"])
        return qr_response(f"{base_url()}/scan/{kind}?token={token}")

    @app.get("/api/admin/roster-template.csv")
    def roster_template():
        session_row({"admin"})
        content = "\ufeffteam_code,team_name,captain_student_id,captain_phone,members\nY01,未名一队,2600000001,13800138000,张三|李四|王五\n"
        return Response(content, mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=teams-template.csv"})

    @app.get("/healthz")
    def healthz():
        with read_connection(settings) as con:
            con.execute("SELECT 1").fetchone()
        return jsonify({"ok": True, "event": settings.event["id"]})

    @app.get("/test")
    def test_index():
        if not settings.event.get("testing_mode"):
            return Response("Not Found", status=404, mimetype="text/plain")
        return send_from_directory(settings.root / "static", "index.html")

    @app.get("/")
    @app.get("/scan/start")
    @app.get("/scan/finish")
    @app.get("/staff")
    @app.get("/admin")
    @app.get("/results")
    @app.get("/rules")
    def index(team_code: str | None = None):
        return send_from_directory(settings.root / "static", "index.html")

    return app
