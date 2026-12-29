from __future__ import annotations

import base64
import json
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, flash, g, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.utils import secure_filename

import db
import ad_auth
import user_storage
from ai_json_utils import normalize_config, normalize_main_data, parse_json_input
from excel_transfer import build_operations, write_named_ranges

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
ALLOWED_TEMPLATE_EXTENSIONS = {".xlsx", ".xlsm"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
secret_path = BASE_DIR / ".session_secret"
if os.environ.get("SESSION_SECRET"):
    app.secret_key = os.environ["SESSION_SECRET"]
else:
    try:
        with secret_path.open("x", encoding="ascii") as secret_file:
            secret_file.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    app.secret_key = secret_path.read_text(encoding="ascii").strip()
if len(app.secret_key) < 32:
    raise RuntimeError("SESSION_SECRET must contain at least 32 characters.")
app.config.update(
    SESSION_COOKIE_NAME="excel_transfer_session",
    SESSION_COOKIE_PATH=os.environ.get("APP_URL_PREFIX", "").rstrip("/") + "/",
    ALLOW_INSECURE_HTTP=os.environ.get("ALLOW_INSECURE_HTTP", "false").lower() == "true",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_HTTPS_ONLY", "false").lower() == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    SESSION_REFRESH_EACH_REQUEST=False,
)
db.postgres_enabled()
if app.config["ALLOW_INSECURE_HTTP"]:
    if app.config["SESSION_COOKIE_SECURE"]:
        raise RuntimeError("HTTP test mode cannot be combined with SESSION_HTTPS_ONLY=true.")
    app.logger.warning("HTTP LAN TEST MODE: passwords and session cookies are not encrypted. Use test accounts only.")
last_output_path: Path | None = None


@app.before_request
def protect_requests():
    if request.endpoint == "static":
        return None
    local_request = (
        request.remote_addr in {"127.0.0.1", "::1"}
        and request.host.split(":")[0] in {"localhost", "127.0.0.1"}
    )
    if not request.is_secure and not local_request and not app.config["ALLOW_INSECURE_HTTP"]:
        return jsonify({"ok": False, "error": "AD認証を使用するにはHTTPSでアクセスしてください。HTTPは同じPC内の確認専用です。"}), 403
    if request.method == "POST":
        token = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token", "")
        if not isinstance(token, str) or not secrets.compare_digest(token.encode("utf-8"), supplied.encode("utf-8")):
            return jsonify({"ok": False, "error": "画面を再読み込みしてから操作してください。"}), 400
    if request.endpoint in {"index", "api_sign_in", "api_session", "api_sign_out"}:
        return None
    system_id = session.get("ad_system_id")
    if not isinstance(system_id, str):
        return jsonify({"ok": False, "error": "AD認証でサインインしてください。"}), 401
    try:
        g.user = db.find_user_by_system_id(system_id)
    except Exception:
        app.logger.exception("Failed to load authenticated user")
        return jsonify({"ok": False, "error": "利用者情報を取得できません。管理者にお問い合わせください。"}), 503
    if g.user is None and request.endpoint not in {"api_list_departments", "api_add_user", "api_list_users"}:
        return jsonify({"ok": False, "error": "設定画面から利用者登録を行ってください。"}), 403
    return None


@app.after_request
def prevent_auth_caching(response):
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return render_template("index.html", csrf_token=session["csrf_token"])


@app.get("/api/departments")
def api_list_departments():
    try:
        return jsonify({"ok": True, "departments": db.list_departments()})
    except Exception as exc:
        app.logger.exception("Failed to list departments")
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.get("/api/usage-summary")
def api_usage_summary():
    try:
        return jsonify({"ok": True, "summary": db.usage_summary()})
    except Exception as exc:
        app.logger.exception("Failed to build usage summary")
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/api/sign-in")
def api_sign_in():
    session.pop("ad_system_id", None)
    try:
        system_id = ad_auth.authenticate(
            request.form.get("system_id", "").strip(), request.form.get("password", "")
        )
        user = db.find_user_by_system_id(system_id)
        csrf_token = session["csrf_token"]
        session.clear()
        session["csrf_token"] = csrf_token
        session["ad_system_id"] = system_id
        session.permanent = True
        return jsonify({"ok": True, "system_id": system_id, "user": user})
    except ad_auth.InvalidCredentials:
        return jsonify({"ok": False, "error": "情報システムIDまたはADパスワードを確認してください。"}), 401
    except ad_auth.AuthenticationUnavailable:
        return jsonify({"ok": False, "error": "AD認証サービスに接続できません。しばらく待つか管理者にお問い合わせください。"}), 503
    except Exception:
        app.logger.exception("Failed to sign in")
        return jsonify({"ok": False, "error": "サインイン処理に失敗しました。管理者にお問い合わせください。"}), 500


@app.get("/api/session")
def api_session():
    system_id = session.get("ad_system_id")
    if not system_id:
        return jsonify({"ok": True, "system_id": None, "user": None})
    try:
        return jsonify({"ok": True, "system_id": system_id, "user": db.find_user_by_system_id(system_id)})
    except Exception:
        app.logger.exception("Failed to restore session")
        return jsonify({"ok": False, "error": "利用者情報を取得できません。"}), 503


@app.post("/api/sign-out")
def api_sign_out():
    csrf_token = session["csrf_token"]
    session.clear()
    session["csrf_token"] = csrf_token
    return jsonify({"ok": True})


@app.get("/api/users")
def api_list_users():
    return jsonify({"ok": True, "users": [g.user] if g.user else []})


@app.get("/api/saved-items")
def api_saved_items():
    try:
        items = user_storage.list_items(session["ad_system_id"], request.args.get("prefix", ""))
        return jsonify({"ok": True, "items": items})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except user_storage.S3CleanupPendingError as exc:
        app.logger.error("%s", exc)
        return jsonify({"ok": False, "error": str(exc)}), 503
    except Exception:
        app.logger.exception("Failed to load saved items")
        return jsonify({"ok": False, "error": "保存情報を取得できません。管理者にお問い合わせください。"}), 503


@app.post("/api/saved-items")
def api_modify_saved_items():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "保存情報はJSONオブジェクトで指定してください。"}), 400
    kind = payload.get("prefix")
    slot = payload.get("slot")
    if not isinstance(kind, str) or not isinstance(slot, str):
        return jsonify({"ok": False, "error": "保存対象の種類と保存名を指定してください。"}), 400
    try:
        action = payload.get("action")
        owner = session["ad_system_id"]
        if action == "save":
            content = payload.get("content")
            if kind == "template:":
                if (
                    not isinstance(content, dict)
                    or not isinstance(content.get("name"), str)
                    or Path(content["name"]).suffix.lower() not in ALLOWED_TEMPLATE_EXTENSIONS
                    or not isinstance(content.get("data"), str)
                ):
                    raise ValueError("Excelテンプレートの保存形式が不正です。")
                try:
                    decoded = base64.b64decode(content["data"], validate=True)
                except (ValueError, base64.binascii.Error):
                    raise ValueError("Excelテンプレートのデータが不正です。") from None
                if not decoded or len(decoded) > 18 * 1024 * 1024:
                    raise ValueError("保存するExcelテンプレートは18MB以下の空でないファイルにしてください。")
            elif kind == "config:":
                if not isinstance(content, dict):
                    raise ValueError("抽出定義はJSONオブジェクトで指定してください。")
            elif kind == "preferences:":
                if slot not in {"ai-answer", "experiment-report-url"}:
                    raise ValueError("設定項目が不正です。")
                if slot == "ai-answer" and (not isinstance(content, str) or len(content) > 2_000_000):
                    raise ValueError("保存するAI回答は200万文字以下の文字列で指定してください。")
                if slot == "experiment-report-url" and not isinstance(content, bool):
                    raise ValueError("URL設定は真偽値で指定してください。")
            user_storage.save_item(owner, kind, slot, content)
        elif action == "delete":
            user_storage.delete_item(owner, kind, slot)
        elif action == "rename" and kind in {"template:", "config:"}:
            user_storage.rename_item(owner, kind, slot, payload.get("newSlot"))
        else:
            raise ValueError("保存情報の操作が不正です。")
        return jsonify({"ok": True})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except user_storage.S3CleanupPendingError as exc:
        app.logger.error("%s", exc)
        return jsonify({"ok": False, "error": str(exc)}), 503
    except Exception:
        app.logger.exception("Failed to modify saved items")
        return jsonify({"ok": False, "error": "保存情報の変更に失敗しました。再読込して内容を確認してください。"}), 503


@app.post("/api/users")
def api_add_user():
    if g.user is not None:
        return jsonify({"ok": False, "error": "登録済みです。「自分の登録情報」から修正してください。"}), 409
    try:
        department_id = int(request.form.get("department_id", "0") or 0)
        user = db.add_user(department_id, request.form.get("user_name", ""), session["ad_system_id"])
        return jsonify({"ok": True, "user": user})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        app.logger.exception("Failed to add user")
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/api/users/update")
def api_update_user():
    try:
        department_id = int(request.form.get("department_id", "0") or 0)
        user = db.update_user(session["ad_system_id"], department_id, request.form.get("user_name", ""))
        return jsonify({"ok": True, "user": user})
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        app.logger.exception("Failed to update user")
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/transfer")
def transfer():
    global last_output_path
    template = request.files.get("template")
    template_base64 = request.form.get("template_base64", "").strip()
    template_name = request.form.get("template_name", "template.xlsx").strip() or "template.xlsx"
    if template is None or not template.filename:
        if not template_base64:
            flash("Excelテンプレートを選択または保存一覧から読み込んでください。", "error")
            return redirect(url_for("index"))
        try:
            template_bytes = base64.b64decode(template_base64, validate=True)
        except (ValueError, base64.binascii.Error):
            flash("保存済みExcelテンプレートの読込に失敗しました。", "error")
            return redirect(url_for("index"))
        source_filename = template_name
    else:
        template_bytes = template.read()
        source_filename = template.filename

    suffix = Path(secure_filename(source_filename)).suffix.lower()
    if suffix not in ALLOWED_TEMPLATE_EXTENSIONS:
        flash("対応形式は .xlsx または .xlsm です。", "error")
        return redirect(url_for("index"))

    try:
        ai_data = parse_json_input(request.form.get("ai_json", ""))
        main_data = normalize_main_data(ai_data)
        config = normalize_config(request.form.get("config_json", ""), main_data)
        use_experiment_report_url_rules = request.form.get("use_experiment_report_url_rules", "") in {"1", "true", "on"}
        operations = build_operations(main_data, config, use_experiment_report_url_rules)
        if not operations:
            raise ValueError("転記対象がありません。JSONまたは抽出定義を確認してください。")
        output, counts, errors, details = write_named_ranges(template_bytes, source_filename, operations)
    except Exception as exc:
        app.logger.exception("Excel transfer failed")
        return jsonify({"ok": False, "error": str(exc)}), 500

    try:
        db.record_usage(session["ad_system_id"])
    except Exception:
        app.logger.exception("Failed to record department usage")
        return jsonify({"ok": False, "error": "利用実績の記録に失敗したため、転記を完了できませんでした。"}), 503

    stem = Path(secure_filename(source_filename)).stem
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    download_name = f"{stem}_転記後_{timestamp}{suffix}"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / download_name
    output_path.write_bytes(output)
    last_output_path = output_path
    response = send_file(output_path, as_attachment=True, download_name=download_name)
    result = {"counts": counts, "errors": errors, "details": details}
    response.headers["X-Transfer-Details"] = base64.b64encode(json.dumps(result, ensure_ascii=False).encode("utf-8")).decode("ascii")
    return response


@app.post("/open-output-file")
def open_output_file():
    if last_output_path is None or not last_output_path.exists():
        flash("出力ファイルがまだありません。", "error")
        return redirect(url_for("index"))
    if hasattr(os, "startfile"):
        os.startfile(str(last_output_path))
    return redirect(url_for("index"))


@app.post("/open-output-folder")
def open_output_folder():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if hasattr(os, "startfile"):
        os.startfile(str(last_output_path.parent if last_output_path else OUTPUT_DIR))
    return redirect(url_for("index"))


@app.errorhandler(413)
def request_entity_too_large(_error):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "error": "保存リクエストは25MB以下にしてください。"}), 413
    flash("ファイルサイズは25MB以下にしてください。", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5101, debug=False)
