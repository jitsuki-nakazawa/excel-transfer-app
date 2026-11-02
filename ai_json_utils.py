"""AI回答JSON・抽出定義JSONの解析とデータ正規化。"""
from __future__ import annotations

import json
import re
from typing import Any


def parse_json_input(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    if not text:
        raise ValueError("AI回答JSONを入力してください。")

    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()

    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start = min((index for index in (text.find("{"), text.find("[")) if index >= 0), default=-1)
        end = max(text.rfind("}"), text.rfind("]"))
        if start < 0 or end < start:
            raise ValueError("JSON形式を検出できませんでした。") from None
        try:
            value = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSONを読み込めません: {exc.msg}") from exc

    if not isinstance(value, dict):
        raise ValueError("JSONの最上位はオブジェクトにしてください。")
    return value


def normalize_main_data(data: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    if isinstance(data.get("single_fields"), dict):
        merged.update(data["single_fields"])
    if isinstance(data.get("array_fields"), dict):
        merged.update(data["array_fields"])
    for key, value in data.items():
        if key not in {"single_fields", "array_fields"}:
            merged[key] = value
    return merged


def normalize_config(raw_text: str, main_data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if not raw_text.strip():
        return {
            "single_fields": {key: "" for key, value in main_data.items() if not isinstance(value, list)},
            "array_fields": {key: "" for key, value in main_data.items() if isinstance(value, list)},
            "url_rules": [],
        }

    config = parse_json_input(raw_text)
    single_fields = config.get("single_fields", {}) if isinstance(config.get("single_fields", {}), dict) else {}
    array_fields = config.get("array_fields", {}) if isinstance(config.get("array_fields", {}), dict) else {}
    url_rules = config.get("url_rules", []) if isinstance(config.get("url_rules", []), list) else []
    if not single_fields and not array_fields:
        return {
            "single_fields": {key: "" for key, value in main_data.items() if not isinstance(value, list)},
            "array_fields": {key: "" for key, value in main_data.items() if isinstance(value, list)},
            "url_rules": url_rules,
        }
    return {"single_fields": single_fields, "array_fields": array_fields, "url_rules": url_rules}
