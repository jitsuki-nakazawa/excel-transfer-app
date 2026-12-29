"""抽出結果からExcelの名前定義セルへの転記処理（URL変換・書き込み本体）。

書き込みはopenpyxlで再保存せず、xlsx(ZIP)内のXMLを直接パッチする。
openpyxlの再保存は図形・結合セル内部の罫線・ふりがな等を消してしまうため。
"""
from __future__ import annotations

import io
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from typing import Any
from xml.sax.saxutils import escape, quoteattr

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


SPREADSHEET_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOCUMENT_RELATION_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_RELATION_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
HYPERLINK_RELATION_TYPE = DOCUMENT_RELATION_NS + "/hyperlink"
# CT_Worksheetのスキーマ順でhyperlinksより後に来る要素。hyperlinksブロックの挿入位置の決定に使う。
TAGS_AFTER_HYPERLINKS = (
    "printOptions", "pageMargins", "pageSetup", "headerFooter", "rowBreaks", "colBreaks",
    "customProperties", "cellWatches", "ignoredErrors", "smartTags", "drawing", "legacyDrawing",
    "legacyDrawingHF", "picture", "oleObjects", "controls", "webPublishItems", "tableParts", "extLst",
)
ILLEGAL_XML_CHARS_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _column_index(cell_ref: str) -> int:
    index = 0
    for letter in re.match(r"[A-Z]+", cell_ref).group(0):
        index = index * 26 + ord(letter) - 64
    return index


def _cell_xml(cell_ref: str, style: int | None, value: str) -> str:
    opening = f'<c r="{cell_ref}"' + (f' s="{style}"' if style is not None else "")
    text = ILLEGAL_XML_CHARS_RE.sub("", str(value).replace("\r\n", "\n").replace("\r", "\n"))
    if text == "":
        return opening + "/>"
    return f'{opening} t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'


def _insert_cell(sheet_xml: str, cell_ref: str, cell_xml: str) -> str:
    """対象セルがシートXMLに存在しない場合に、行・列順を保って挿入する。"""
    row_number = int(re.search(r"\d+", cell_ref).group(0))
    column = _column_index(cell_ref)
    row_match = re.search(r'<row r="%d"(?:\s[^>]*?)?\s*(/?)>' % row_number, sheet_xml)
    if row_match:
        if row_match.group(1) == "/":
            opening = row_match.group(0)[:-2].rstrip() + ">"
            return sheet_xml[: row_match.start()] + opening + cell_xml + "</row>" + sheet_xml[row_match.end():]
        row_end = sheet_xml.index("</row>", row_match.end())
        insert_at = row_end
        for cell in re.finditer(r'<c r="([A-Z]+)\d+"', sheet_xml[row_match.end(): row_end]):
            if _column_index(cell.group(1)) > column:
                insert_at = row_match.end() + cell.start()
                break
        return sheet_xml[:insert_at] + cell_xml + sheet_xml[insert_at:]
    row_xml = '<row r="%d">%s</row>' % (row_number, cell_xml)
    for other in re.finditer(r'<row r="(\d+)"', sheet_xml):
        if int(other.group(1)) > row_number:
            return sheet_xml[: other.start()] + row_xml + sheet_xml[other.start():]
    if "<sheetData/>" in sheet_xml:
        return sheet_xml.replace("<sheetData/>", f"<sheetData>{row_xml}</sheetData>", 1)
    insert_at = sheet_xml.index("</sheetData>")
    return sheet_xml[:insert_at] + row_xml + sheet_xml[insert_at:]


class XlsxPatcher:
    """xlsxをZIPレベルで直接編集し、テンプレートの図形・罫線・スタイルを完全に保持する。"""

    def __init__(self, template: bytes) -> None:
        self._entries: dict[str, bytes] = {}
        self._order: list[str] = []
        with zipfile.ZipFile(io.BytesIO(template)) as archive:
            for name in archive.namelist():
                self._order.append(name)
                self._entries[name] = archive.read(name)
        self._sheet_paths = self._map_sheet_paths()
        self._link_style_cache: dict[int, int] = {}

    def _map_sheet_paths(self) -> dict[str, str]:
        relations = ET.fromstring(self._entries["xl/_rels/workbook.xml.rels"])
        targets: dict[str, str] = {}
        for relation in relations.iter(f"{{{PACKAGE_RELATION_NS}}}Relationship"):
            target = relation.get("Target", "")
            target = target.lstrip("/") if target.startswith("/") else posixpath.normpath("xl/" + target)
            targets[relation.get("Id", "")] = target
        workbook = ET.fromstring(self._entries["xl/workbook.xml"])
        paths: dict[str, str] = {}
        for sheet in workbook.iter(f"{{{SPREADSHEET_MAIN_NS}}}sheet"):
            relation_id = sheet.get(f"{{{DOCUMENT_RELATION_NS}}}id", "")
            if relation_id in targets:
                paths[sheet.get("name", "")] = targets[relation_id]
        return paths

    def write_cell(self, sheet_name: str, cell_ref: str, value: str, url: str) -> None:
        path = self._sheet_paths.get(sheet_name)
        if path is None or path not in self._entries:
            raise ValueError(f"転記先シートが見つかりません: {sheet_name}")
        sheet_xml = self._entries[path].decode("utf-8")
        # 属性部は最短一致にして自己閉鎖タグの「/」を属性として誤食いしないようにする
        # （誤食いすると「>...</c>」分岐が後続セルまで巻き込んで消してしまう）。
        open_match = re.search(r'<c r="%s"(?:\s[^>]*?)?\s*(/?)>' % re.escape(cell_ref), sheet_xml)
        cell_span: tuple[int, int] | None = None
        style: int | None = None
        if open_match:
            if open_match.group(1) == "/":
                cell_span = open_match.span()
            else:
                cell_span = (open_match.start(), sheet_xml.index("</c>", open_match.end()) + len("</c>"))
            style_match = re.search(r'\bs="(\d+)"', open_match.group(0))
            if style_match:
                style = int(style_match.group(1))
        if url:
            style = self._link_style(style or 0)
        cell_xml = _cell_xml(cell_ref, style, value)
        if cell_span:
            sheet_xml = sheet_xml[: cell_span[0]] + cell_xml + sheet_xml[cell_span[1]:]
        else:
            sheet_xml = _insert_cell(sheet_xml, cell_ref, cell_xml)
        sheet_xml = self._remove_hyperlink(sheet_xml, cell_ref)
        if url:
            sheet_xml = self._add_hyperlink(path, sheet_xml, cell_ref, url)
        self._entries[path] = sheet_xml.encode("utf-8")

    @staticmethod
    def _remove_hyperlink(sheet_xml: str, cell_ref: str) -> str:
        sheet_xml = re.sub(
            r'<hyperlink\b(?=[^>]*\bref="%s")[^>]*(?:/>|>.*?</hyperlink>)' % re.escape(cell_ref),
            "", sheet_xml, flags=re.S,
        )
        return re.sub(r"<hyperlinks>\s*</hyperlinks>", "", sheet_xml)

    def _add_hyperlink(self, sheet_path: str, sheet_xml: str, cell_ref: str, url: str) -> str:
        relation_id = self._add_relationship(sheet_path, HYPERLINK_RELATION_TYPE, url)
        element = f'<hyperlink ref="{cell_ref}" r:id="{relation_id}"/>'
        if "</hyperlinks>" in sheet_xml:
            sheet_xml = sheet_xml.replace("</hyperlinks>", element + "</hyperlinks>", 1)
        else:
            block = f"<hyperlinks>{element}</hyperlinks>"
            insert_at = sheet_xml.rindex("</worksheet>")
            for tag in TAGS_AFTER_HYPERLINKS:
                tag_match = re.search(r"<%s[\s/>]" % tag, sheet_xml)
                if tag_match and tag_match.start() < insert_at:
                    insert_at = tag_match.start()
            sheet_xml = sheet_xml[:insert_at] + block + sheet_xml[insert_at:]
        root_end = sheet_xml.index(">", sheet_xml.index("<worksheet"))
        if "xmlns:r=" not in sheet_xml[:root_end]:
            sheet_xml = sheet_xml.replace("<worksheet", f'<worksheet xmlns:r="{DOCUMENT_RELATION_NS}"', 1)
        return sheet_xml

    def _add_relationship(self, sheet_path: str, relation_type: str, target: str) -> str:
        rels_path = posixpath.join(posixpath.dirname(sheet_path), "_rels", posixpath.basename(sheet_path) + ".rels")
        if rels_path in self._entries:
            rels_xml = self._entries[rels_path].decode("utf-8")
        else:
            rels_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="{PACKAGE_RELATION_NS}"></Relationships>'
            )
            self._order.append(rels_path)
        used_ids = {int(number) for number in re.findall(r'Id="rId(\d+)"', rels_xml)}
        relation_id = "rId%d" % (max(used_ids, default=0) + 1)
        element = f'<Relationship Id="{relation_id}" Type="{relation_type}" Target={quoteattr(target)} TargetMode="External"/>'
        if "</Relationships>" in rels_xml:
            rels_xml = rels_xml.replace("</Relationships>", element + "</Relationships>", 1)
        else:
            rels_xml = re.sub(r"<Relationships([^>]*)/>", lambda m: f"<Relationships{m.group(1)}>{element}</Relationships>", rels_xml, count=1)
        self._entries[rels_path] = rels_xml.encode("utf-8")
        return relation_id

    def _link_style(self, base_style: int) -> int:
        """基のセル書式を複製し、フォントだけ下線付き青字に替えたスタイルを styles.xml に追加する。"""
        if base_style in self._link_style_cache:
            return self._link_style_cache[base_style]
        styles = self._entries["xl/styles.xml"].decode("utf-8")
        xfs_match = re.search(r"<cellXfs(?:\s[^>]*)?>(.*?)</cellXfs>", styles, re.S)
        if not xfs_match:
            raise ValueError("styles.xmlのcellXfsを解析できません")
        xf_list = re.findall(r"<xf(?:\s[^>]*)?(?:/>|>.*?</xf>)", xfs_match.group(1), re.S)
        base_xf = xf_list[base_style] if base_style < len(xf_list) else xf_list[0]
        font_match = re.search(r'\bfontId="(\d+)"', base_xf.split(">", 1)[0])
        font_id = int(font_match.group(1)) if font_match else 0
        fonts_match = re.search(r"<fonts(?:\s[^>]*)?>(.*?)</fonts>", styles, re.S)
        font_list = re.findall(r"<font\s*/>|<font(?:\s[^>]*)?>.*?</font>", fonts_match.group(1), re.S) if fonts_match else []
        base_font = font_list[font_id] if font_id < len(font_list) else "<font/>"
        new_font = re.sub(r"<u(?:\s[^>]*)?/>|<color(?:\s[^>]*)?/>", "", base_font)
        link_parts = '<u/><color rgb="000563C1"/>'
        if new_font.endswith("/>"):
            new_font = new_font[:-2].rstrip() + ">" + link_parts + "</font>"
        else:
            new_font = new_font.replace(">", ">" + link_parts, 1)
        new_font_id = len(font_list)
        styles = self._append_styles_element(styles, "fonts", new_font)
        head, closing, tail = base_xf.partition(">")
        if 'fontId="' in head:
            head = re.sub(r'fontId="\d+"', f'fontId="{new_font_id}"', head)
        else:
            head = head.replace("<xf", f'<xf fontId="{new_font_id}"', 1)
        if 'applyFont="' in head:
            head = re.sub(r'applyFont="[^"]*"', 'applyFont="1"', head)
        elif head.endswith("/"):
            head = head[:-1] + ' applyFont="1"/'
        else:
            head += ' applyFont="1"'
        new_style = len(xf_list)
        styles = self._append_styles_element(styles, "cellXfs", head + closing + tail)
        self._entries["xl/styles.xml"] = styles.encode("utf-8")
        self._link_style_cache[base_style] = new_style
        return new_style

    @staticmethod
    def _append_styles_element(styles: str, container: str, element: str) -> str:
        opening_match = re.search(r"<%s(\s[^>]*)?>" % container, styles)
        if not opening_match:
            raise ValueError(f"styles.xmlの{container}を解析できません")
        opening = opening_match.group(0)
        count_match = re.search(r'count="(\d+)"', opening)
        if count_match:
            opening = opening.replace(count_match.group(0), 'count="%d"' % (int(count_match.group(1)) + 1), 1)
            styles = styles[: opening_match.start()] + opening + styles[opening_match.end():]
        return styles.replace(f"</{container}>", element + f"</{container}>", 1)

    def to_bytes(self) -> bytes:
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in self._order:
                archive.writestr(name, self._entries[name])
        return output.getvalue()


def write_named_ranges(template: bytes, filename: str, operations: list[dict[str, str]]) -> tuple[bytes, dict[str, int], list[dict[str, str]], list[dict[str, str]]]:
    # openpyxlは名前定義の解決（読み取り）のみに使い、書き込みはXlsxPatcherでXMLを直接編集する。
    workbook = load_workbook(io.BytesIO(template))
    names = defined_name_map(workbook)
    patcher = XlsxPatcher(template)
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
            cell_ref = cell_ref.replace("$", "").split(":")[0]
            patcher.write_cell(sheet_name, cell_ref, operation["value"], operation["url"])
            counts["success"] += 1
            details.append({"name": operation["name"], "status": "success", "value": operation["value"]})
        except Exception as exc:
            counts["fail"] += 1
            details.append({"name": operation["name"], "status": "error", "value": operation["value"], "reason": str(exc)})
            if len(errors) < 30:
                errors.append({"name": operation["name"], "reason": str(exc)})

    workbook.close()
    return patcher.to_bytes(), counts, errors, details
