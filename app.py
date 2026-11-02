from __future__ import annotations

import base64
import json
import os
from datetime import datetime
from pathlib import Path

from flask import Flask, flash, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename

import db
from ai_json_utils import normalize_config, normalize_main_data, parse_json_input
from excel_transfer import build_operations, write_named_ranges

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
ALLOWED_TEMPLATE_EXTENSIONS = {".xlsx", ".xlsm"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
app.secret_key = "change-this-secret-key"
last_output_path: Path | None = None


@app.get("/")
def index():
    return render_template("index.html")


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
    try:
        user = db.find_user_by_system_id(request.form.get("system_id", ""))
        if user is None:
            return jsonify({"ok": False, "error": "情報システムIDが見つかりません。設定画面から利用者登録を行ってください。"}), 404
        return jsonify({"ok": True, "user": user})
    except Exception as exc:
        app.logger.exception("Failed to sign in")
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.get("/api/users")
def api_list_users():
    try:
        system_id = request.args.get("system_id", "").strip()
        if not system_id:
            return jsonify({"ok": True, "users": []})
        user = db.find_user_by_system_id(system_id)
        return jsonify({"ok": True, "users": [user] if user else []})
    except Exception as exc:
        app.logger.exception("Failed to list users")
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/api/users")
def api_add_user():
    try:
        department_id = int(request.form.get("department_id", "0") or 0)
        user = db.add_user(department_id, request.form.get("user_name", ""), request.form.get("system_id", ""))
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
        user = db.update_user(request.form.get("system_id", ""), department_id, request.form.get("user_name", ""))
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

    system_id = request.form.get("system_id", "").strip()
    if system_id:
        try:
            db.record_usage(system_id)
        except Exception:
            app.logger.exception("Failed to record department usage")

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


@app.get("/open-output-file")
def open_output_file():
    if last_output_path is None or not last_output_path.exists():
        flash("出力ファイルがまだありません。", "error")
        return redirect(url_for("index"))
    if hasattr(os, "startfile"):
        os.startfile(str(last_output_path))
    return redirect(url_for("index"))


@app.get("/open-output-folder")
def open_output_folder():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if hasattr(os, "startfile"):
        os.startfile(str(last_output_path.parent if last_output_path else OUTPUT_DIR))
    return redirect(url_for("index"))


@app.errorhandler(413)
def request_entity_too_large(_error):
    flash("ファイルサイズは25MB以下にしてください。", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5101, debug=True, use_debugger=False)
