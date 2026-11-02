"""抽出結果からExcelの名前定義セルへの転記処理（URL変換・書き込み本体）。"""
from __future__ import annotations

import io
import re
from copy import copy
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.workbook.defined_name import DefinedName

# 実験報告書向けオプション機能: 一部CS実製品の文書番号・特許出願番号の書式にのみ対応した
# URL自動付与ルール。汎用機能ではないため、設定モーダルで明示的に有効化した場合のみ使う。
EXPERIMENT_REPORT_URL_RULES: list[dict[str, str]] = [
    {
        "pattern": r"^([A-HJ-NP-Z]{2}[0-9A-HJ-NP-Z]{3}\d{0,2}[0-9A-HJ-NP-Z]?-\d{4,8})[A-Z]?$",
        "template": "http://tux738.tad.melco.co.jp/TIPS/tips/?WN175&document_no={1}",
    },
    {
        "pattern": r"^特願(\d{4})-(\d{1,6})$",
        "template": "http://www.patproxy.idc.e.melco.co.jp/sys1/patlics/JpGazetteUrl.jsp?&docNo=1{1}{2:0>9}",
    },
]


def array_items(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if value in (None, ""):
        return []
    return [value]


def compile_url_rule_list(rules: list[dict[str, str]]) -> list[tuple[re.Pattern[str], str]]:
    compiled: list[tuple[re.Pattern[str], str]] = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        pattern = rule.get("pattern")
        template = rule.get("template")
        if not pattern or not template:
            continue
        try:
            compiled.append((re.compile(str(pattern)), str(template)))
        except re.error:
            continue
    return compiled


def compile_url_rules(config: dict[str, Any], use_experiment_report_rules: bool) -> list[tuple[re.Pattern[str], str]]:
    """config_json の任意項目 url_rules と、設定で有効化した場合の実験報告書専用ルールを組み立てる。"""
    rules = config.get("url_rules")
    compiled = compile_url_rule_list(rules) if isinstance(rules, list) else []
    if use_experiment_report_rules:
        compiled += compile_url_rule_list(EXPERIMENT_REPORT_URL_RULES)
    return compiled


def convert_to_url(value: str, direct_url: str, url_rules: list[tuple[re.Pattern[str], str]]) -> str:
    direct = str(direct_url or "").strip()
    if direct and direct not in {"-", "None", "null"}:
        return direct
    text = str(value or "").strip()
    if not text or text in {"-", "None", "null"}:
        return ""
    if re.match(r"^https?://", text, re.IGNORECASE):
        return text
    for pattern, template in url_rules:
        match = pattern.match(text)
        if not match:
            continue
        try:
            return template.format(match.group(0), *match.groups(), **match.groupdict())
        except (IndexError, KeyError):
            continue
    return ""


def array_value(item: Any, url_rules: list[tuple[re.Pattern[str], str]]) -> tuple[str, str]:
    if isinstance(item, list):
        values = [array_value(value, url_rules) for value in item]
        values = [pair for pair in values if pair[0] not in {"", "-"} or pair[1]]
        return " / ".join(pair[0] for pair in values) or "-", next((pair[1] for pair in values if pair[1]), "")
    if isinstance(item, dict):
        lowered = {str(key).strip().lower(): value for key, value in item.items()}
        value_keys = ("value", "text", "label", "name", "title", "番号", "number", "document_no", "documentno", "docno", "no", "文書番号", "code", "id")
        url_keys = ("url", "href", "link", "target", "リンク", "directurl", "direct_url")
        raw_value = next((value for key, value in lowered.items() if any(candidate == key or candidate in key for candidate in value_keys)), None)
        raw_url = next((value for key, value in lowered.items() if any(candidate == key or candidate in key for candidate in url_keys)), "")
        if raw_value is None:
            raw_value = next((value for key, value in lowered.items() if key not in url_keys), "-")
        value = "-" if raw_value is None or str(raw_value) == "" else str(raw_value)
        return value, convert_to_url(value, str(raw_url or ""), url_rules)
    text = str(item or "")
    return ("-" if not text else text), convert_to_url(text, "", url_rules)


def build_operations(main_data: dict[str, Any], config: dict[str, dict[str, Any]], use_experiment_report_url_rules: bool) -> list[dict[str, str]]:
    url_rules = compile_url_rules(config, use_experiment_report_url_rules)
    operations: list[dict[str, str]] = []
    for key in config["single_fields"]:
        if key in main_data:
            value = main_data[key]
            if isinstance(value, list):
                value = "\n".join(array_value(item, url_rules)[0] for item in value)
            operations.append({"name": key, "value": str(value or ""), "url": ""})

    for key in config["array_fields"]:
        for index, item in enumerate(array_items(main_data.get(key)), start=1):
            value, url = array_value(item, url_rules)
            operations.append({"name": f"{key}_{index}", "value": value, "url": url})
            if url:
                operations.append({"name": f"{key}_url_{index}", "value": url, "url": ""})
    return operations


def defined_name_map(workbook: Any) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name in workbook.defined_names.values():
        if not isinstance(name, DefinedName) or not name.attr_text:
            continue
        result[name.name.split("!")[-1].replace("'", "").strip().lower()] = name
    return result


def write_named_ranges(template: bytes, filename: str, operations: list[dict[str, str]]) -> tuple[bytes, dict[str, int], list[dict[str, str]], list[dict[str, str]]]:
    keep_vba = Path(filename).suffix.lower() == ".xlsm"
    workbook = load_workbook(io.BytesIO(template), keep_vba=keep_vba)
    names = defined_name_map(workbook)
    counts = {"success": 0, "fail": 0}
    errors: list[dict[str, str]] = []
    details: list[dict[str, str]] = []

    for operation in operations:
        key = operation["name"].strip().lower()
        if not key or key not in names:
            if operation["value"].strip() and "_url_" not in key:
                counts["fail"] += 1
                details.append({"name": operation["name"], "status": "error", "value": operation["value"], "reason": "名前定義が見つかりません"})
                if len(errors) < 30:
                    errors.append({"name": operation["name"], "reason": "名前定義が見つかりません"})
            continue

        try:
            destinations = list(names[key].destinations)
            if not destinations:
                raise ValueError("名前定義の参照先を解決できません")
            sheet_name, cell_ref = destinations[0]
            cell = workbook[sheet_name][cell_ref.replace("$", "")]
            cell.value = operation["value"]
            if operation["url"]:
                cell.hyperlink = operation["url"]
                font = copy(cell.font)
                font.color = "0563C1"
                font.underline = "single"
                cell.font = font
            else:
                cell.hyperlink = None
            counts["success"] += 1
            details.append({"name": operation["name"], "status": "success", "value": operation["value"]})
        except Exception as exc:
            counts["fail"] += 1
            details.append({"name": operation["name"], "status": "error", "value": operation["value"], "reason": str(exc)})
            if len(errors) < 30:
                errors.append({"name": operation["name"], "reason": str(exc)})

    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    output.seek(0)
    return output.read(), counts, errors, details
