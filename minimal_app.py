from __future__ import annotations

import base64
import json
import zipfile
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree.ElementTree import ParseError

from flask import Flask, jsonify, render_template, request
from botocore.exceptions import BotoCoreError, ClientError
from openpyxl.utils.exceptions import InvalidFileException

import bedrock_extraction
from ai_json_utils import normalize_config, normalize_main_data, parse_json_input
from excel_transfer import build_operations, write_named_ranges

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024


@app.before_request
def restrict_to_localhost():
    try:
        hostname = urlsplit(f"//{request.host}").hostname
    except ValueError:
        hostname = None
    if request.remote_addr not in {"127.0.0.1", "::1"} or hostname not in {"localhost", "127.0.0.1", "::1"}:
        return jsonify({"ok": False, "error": "この検証アプリは同じPC内からのみ利用できます。"}), 403
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if request.headers.get("X-Requested-With") != "XMLHttpRequest" or (
            origin and origin != request.host_url.rstrip("/")
        ):
            return jsonify({"ok": False, "error": "画面を再読み込みしてから操作してください。"}), 403


@app.after_request
def prevent_caching(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    return render_template("minimal.html")


def parse_config(config_text):
    if not config_text.strip():
        raise ValueError("抽出定義JSONを指定してください。")
    config_data = parse_json_input(config_text)
    single = config_data.get("single_fields", {})
    array = config_data.get("array_fields", {})
    if not isinstance(single, dict) or not isinstance(array, dict) or not (single or array):
        raise ValueError("抽出定義には単一項目または配列項目を指定してください。")
    return config_data


@app.post("/extract")
def extract():
    source = request.files.get("source")
    if source is None or not source.filename:
        return jsonify({"ok": False, "error": "抽出元資料を選択してください。"}), 400
    try:
        config = parse_config(request.form.get("config_json", ""))
        result = bedrock_extraction.extract(source.filename, source.read(bedrock_extraction.MAX_SOURCE_BYTES + 1), config)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except (zipfile.BadZipFile, InvalidFileException, ParseError, KeyError):
        return jsonify({"ok": False, "error": "抽出元Excelを読み込めません。ファイル形式を確認してください。"}), 400
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "Unknown")
        app.logger.warning("Bedrock request failed: %s", code)
        return jsonify({"ok": False, "error": f"Bedrockの呼び出しに失敗しました（{code}）。権限やモデル設定を確認してください。"}), 503
    except BotoCoreError:
        app.logger.warning("Bedrock credentials or connection unavailable")
        return jsonify({"ok": False, "error": "Bedrockへの接続またはAWS認証に失敗しました。設定を確認してください。"}), 503
    except RuntimeError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    return jsonify({"ok": True, "ai_json": json.dumps(result, ensure_ascii=False, indent=2)})


@app.post("/transfer")
def transfer():
    template = request.files.get("template")
    if template is None or not template.filename:
        return jsonify({"ok": False, "error": "Excelテンプレートを選択してください。"}), 400
    suffix = Path(template.filename).suffix.lower()
    if suffix not in {".xlsx", ".xlsm"}:
        return jsonify({"ok": False, "error": "Excelは .xlsx または .xlsm を選択してください。"}), 400

    try:
        config_text = request.form.get("config_json", "")
        parse_config(config_text)
        main_data = normalize_main_data(parse_json_input(request.form.get("ai_json", "")))
        config = normalize_config(config_text, main_data)
        operations = build_operations(main_data, config, False)
        if not operations:
            raise ValueError("転記対象がありません。AI回答と抽出定義を確認してください。")
        output, counts, _errors, details = write_named_ranges(template.read(), template.filename, operations)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except (zipfile.BadZipFile, InvalidFileException, ParseError, KeyError):
        return jsonify({"ok": False, "error": "Excelテンプレートを読み込めません。ファイル形式を確認してください。"}), 400
    except Exception:
        app.logger.exception("Excel transfer failed")
        return jsonify({"ok": False, "error": "転記処理に失敗しました。サーバーのログを確認してください。"}), 500

    return jsonify({
        "ok": True,
        "filename": f"転記後{suffix}",
        "file_base64": base64.b64encode(output).decode("ascii"),
        "counts": counts,
        "details": details,
    })


@app.errorhandler(413)
def request_entity_too_large(_error):
    return jsonify({"ok": False, "error": "入力データの合計は25MB以下にしてください。"}), 413


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5102, debug=False)
