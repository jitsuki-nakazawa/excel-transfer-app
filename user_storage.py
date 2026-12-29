"""Persistent saved items, scoped to the AD-authenticated account."""
from __future__ import annotations

import base64
import json
import logging
import mimetypes
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import db

DB_PATH = Path(__file__).resolve().parent / "data" / "saved_items.sqlite3"
KINDS = {"template:", "config:", "preferences:"}
logger = logging.getLogger(__name__)


class S3CleanupPendingError(RuntimeError):
    pass


def _managed_enabled() -> bool:
    return db.postgres_enabled()


@contextmanager
def connection():
    if _managed_enabled():
        from psycopg.rows import dict_row

        conn = db.connect_postgres(row_factory=dict_row, autocommit=False)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute(
            "CREATE TABLE IF NOT EXISTS saved_items ("
            "owner TEXT NOT NULL, kind TEXT NOT NULL, name_key TEXT NOT NULL, "
            "slot TEXT NOT NULL, content TEXT NOT NULL, updated_at TEXT NOT NULL, "
            "PRIMARY KEY (owner, kind, name_key))"
        )
        yield conn
    finally:
        conn.close()


def _execute(conn, query: str, parameters=()):
    if db.postgres_enabled():
        return conn.execute(query.replace("?", "%s"), parameters)
    return conn.execute(query, parameters)


def _bucket() -> str:
    bucket = os.environ.get("EXCEL_TRANSFER_S3_BUCKET")
    if not bucket:
        raise RuntimeError("EXCEL_TRANSFER_S3_BUCKET is required for AWS saved-item storage.")
    return bucket


def _s3_client():
    import boto3

    region = os.environ.get("EXCEL_TRANSFER_AWS_REGION") or os.environ.get("AWS_REGION")
    options = {"region_name": region} if region else {}
    return boto3.client("s3", **options)


def _object_key(extension: str) -> str:
    prefix = os.environ.get("EXCEL_TRANSFER_S3_PREFIX", "excel-transfer/templates").strip("/")
    return f"{prefix}/{uuid.uuid4().hex}{extension}"


def _upload_template(content: object) -> tuple[str, str, dict]:
    if (
        not isinstance(content, dict)
        or not isinstance(content.get("name"), str)
        or not isinstance(content.get("data"), str)
    ):
        raise ValueError("Excelテンプレートの保存形式が不正です。")
    try:
        data = base64.b64decode(content["data"], validate=True)
    except (ValueError, base64.binascii.Error):
        raise ValueError("Excelテンプレートのデータが不正です。") from None
    if not data or len(data) > 18 * 1024 * 1024:
        raise ValueError("保存するExcelテンプレートは18MB以下の空でないファイルにしてください。")

    extension = Path(content["name"]).suffix.lower()
    if extension not in {".xlsx", ".xlsm"}:
        raise ValueError("対応形式は .xlsx または .xlsm です。")
    key = _object_key(extension)
    content_type = mimetypes.guess_type(content["name"])[0] or "application/octet-stream"
    result = _s3_client().put_object(
        Bucket=_bucket(), Key=key, Body=data, ContentType=content_type
    )
    return key, result.get("VersionId") or "", {"name": content["name"]}


def _download_template(key: str, version_id: str) -> str:
    options = {"Bucket": _bucket(), "Key": key}
    if version_id:
        options["VersionId"] = version_id
    response = _s3_client().get_object(**options)
    body = response["Body"]
    try:
        data = body.read()
    finally:
        body.close()
    return base64.b64encode(data).decode("ascii")


def _queue_object_deletion(conn, key: str, version_id: str) -> None:
    _execute(
        conn,
        "INSERT INTO saved_item_object_cleanup (object_key, version_id) VALUES (?, ?) "
        "ON CONFLICT (object_key, version_id) DO NOTHING",
        (key, version_id or ""),
    )


def _lock_saved_item(conn, owner: str, kind: str, slot: str) -> None:
    lock_key = "\x1f".join((owner.casefold(), kind, slot.casefold()))
    _execute(
        conn,
        "SELECT pg_advisory_xact_lock(hashtextextended(?, 0))",
        (lock_key,),
    )


def process_pending_object_deletions() -> int:
    if not _managed_enabled():
        return 0

    deleted = 0
    client = None
    while True:
        with connection() as conn:
            rows = _execute(
                conn,
                "SELECT object_key, version_id FROM saved_item_object_cleanup "
                "ORDER BY created_at LIMIT 100",
            ).fetchall()
        if not rows:
            return deleted
        if client is None:
            client = _s3_client()
        for row in rows:
            key = row["object_key"]
            version_id = row["version_id"]
            try:
                options = {"Bucket": _bucket(), "Key": key}
                if version_id:
                    options["VersionId"] = version_id
                client.delete_object(**options)
            except Exception as exc:
                logger.exception("Failed to remove an unreferenced S3 template object.")
                raise S3CleanupPendingError(
                    "データ変更は反映されましたが、S3ファイルの整理が未完了です。"
                    "再読込し、解消しない場合は管理者にお問い合わせください。"
                ) from exc
            with connection() as conn:
                _execute(
                    conn,
                    "DELETE FROM saved_item_object_cleanup WHERE object_key = ? AND version_id = ?",
                    (key, version_id),
                )
            deleted += 1


def validate_name(kind: str, slot: str) -> str:
    if kind not in KINDS:
        raise ValueError("保存対象の種類が不正です。")
    if not isinstance(slot, str) or not slot.strip() or len(slot.strip()) > 200:
        raise ValueError("保存名を1～200文字で入力してください。")
    return slot.strip()


def list_items(owner: str, kind: str) -> list[dict]:
    validate_name(kind, "list")
    if _managed_enabled():
        process_pending_object_deletions()
        with connection() as conn:
            rows = _execute(
                conn,
                "SELECT slot, content_json, template_object_key, template_object_version, updated_at "
                "FROM saved_items "
                "WHERE owner = ? AND kind = ? ORDER BY updated_at DESC, name_key",
                (owner.casefold(), kind),
            ).fetchall()
        items = []
        for row in rows:
            content = row["content_json"]
            if isinstance(content, str):
                content = json.loads(content)
            if row["template_object_key"]:
                content = dict(content)
                content["data"] = _download_template(
                    row["template_object_key"], row["template_object_version"]
                )
            updated_at = row["updated_at"]
            items.append({
                "prefix": kind,
                "slot": row["slot"],
                "content": content,
                "updatedAt": updated_at.isoformat() if hasattr(updated_at, "isoformat") else str(updated_at),
            })
        return items

    with connection() as conn:
        rows = conn.execute(
            "SELECT slot, content, updated_at FROM saved_items "
            "WHERE owner = ? AND kind = ? ORDER BY updated_at DESC, name_key",
            (owner.casefold(), kind),
        ).fetchall()
    return [
        {"prefix": kind, "slot": row["slot"], "content": json.loads(row["content"]),
         "updatedAt": row["updated_at"]}
        for row in rows
    ]


def save_item(owner: str, kind: str, slot: str, content: object) -> None:
    slot = validate_name(kind, slot)
    if _managed_enabled():
        object_key = None
        object_version = ""
        stored_content = content
        if kind == "template:":
            object_key, object_version, stored_content = _upload_template(content)
        encoded_content = json.dumps(stored_content, ensure_ascii=False)
        old_object = None
        try:
            with connection() as conn:
                _lock_saved_item(conn, owner, kind, slot)
                existing = _execute(
                    conn,
                    "SELECT template_object_key, template_object_version FROM saved_items "
                    "WHERE owner = ? AND kind = ? AND name_key = ? FOR UPDATE",
                    (owner.casefold(), kind, slot.casefold()),
                ).fetchone()
                if existing:
                    old_object = (
                        existing["template_object_key"],
                        existing["template_object_version"],
                    )
                _execute(
                    conn,
                    "INSERT INTO saved_items "
                    "(owner, kind, name_key, slot, content_json, template_object_key, "
                    "template_object_version, updated_at) "
                    "VALUES (?, ?, ?, ?, ?::jsonb, ?, ?, ?) "
                    "ON CONFLICT (owner, kind, name_key) DO UPDATE SET "
                    "slot = EXCLUDED.slot, content_json = EXCLUDED.content_json, "
                    "template_object_key = EXCLUDED.template_object_key, "
                    "template_object_version = EXCLUDED.template_object_version, "
                    "updated_at = EXCLUDED.updated_at",
                    (
                        owner.casefold(), kind, slot.casefold(), slot, encoded_content, object_key,
                        object_version, datetime.now(timezone.utc),
                    ),
                )
                if old_object and old_object[0] and old_object != (object_key, object_version):
                    _queue_object_deletion(conn, *old_object)
        except Exception:
            if object_key:
                try:
                    options = {"Bucket": _bucket(), "Key": object_key}
                    if object_version:
                        options["VersionId"] = object_version
                    _s3_client().delete_object(**options)
                except Exception:
                    logger.exception("Failed to remove an unreferenced S3 template after a database error.")
            raise
        process_pending_object_deletions()
        return

    with connection() as conn:
        conn.execute(
            "INSERT INTO saved_items (owner, kind, name_key, slot, content, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (owner, kind, name_key) DO UPDATE SET "
            "slot = excluded.slot, content = excluded.content, updated_at = excluded.updated_at",
            (owner.casefold(), kind, slot.casefold(), slot,
             json.dumps(content, ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()


def delete_item(owner: str, kind: str, slot: str) -> None:
    slot = validate_name(kind, slot)
    if _managed_enabled():
        with connection() as conn:
            _lock_saved_item(conn, owner, kind, slot)
            row = _execute(
                conn,
                "SELECT template_object_key, template_object_version FROM saved_items "
                "WHERE owner = ? AND kind = ? AND name_key = ? FOR UPDATE",
                (owner.casefold(), kind, slot.casefold()),
            ).fetchone()
            if row is None:
                raise ValueError("対象の保存データが見つかりません。")
            _execute(
                conn,
                "DELETE FROM saved_items WHERE owner = ? AND kind = ? AND name_key = ?",
                (owner.casefold(), kind, slot.casefold()),
            )
            if row["template_object_key"]:
                _queue_object_deletion(
                    conn, row["template_object_key"], row["template_object_version"]
                )
        process_pending_object_deletions()
        return

    with connection() as conn:
        cursor = conn.execute(
            "DELETE FROM saved_items WHERE owner = ? AND kind = ? AND name_key = ?",
            (owner.casefold(), kind, slot.casefold()),
        )
        if cursor.rowcount == 0:
            raise ValueError("対象の保存データが見つかりません。")
        conn.commit()


def rename_item(owner: str, kind: str, slot: str, new_slot: str) -> None:
    slot = validate_name(kind, slot)
    new_slot = validate_name(kind, new_slot)
    if _managed_enabled():
        try:
            with connection() as conn:
                for locked_slot in sorted({slot, new_slot}, key=str.casefold):
                    _lock_saved_item(conn, owner, kind, locked_slot)
                cursor = _execute(
                    conn,
                    "UPDATE saved_items SET name_key = ?, slot = ?, updated_at = ? "
                    "WHERE owner = ? AND kind = ? AND name_key = ?",
                    (
                        new_slot.casefold(), new_slot, datetime.now(timezone.utc),
                        owner.casefold(), kind, slot.casefold(),
                    ),
                )
        except Exception as exc:
            if getattr(exc, "sqlstate", None) == "23505":
                raise ValueError("同じ保存名が既にあります。別の名前を指定してください。") from None
            raise
        if cursor.rowcount == 0:
            raise ValueError("対象の保存データが見つかりません。")
        return

    with connection() as conn:
        try:
            cursor = conn.execute(
                "UPDATE saved_items SET name_key = ?, slot = ?, updated_at = ? "
                "WHERE owner = ? AND kind = ? AND name_key = ?",
                (new_slot.casefold(), new_slot, datetime.now(timezone.utc).isoformat(),
                 owner.casefold(), kind, slot.casefold()),
            )
        except sqlite3.IntegrityError:
            raise ValueError("同じ保存名が既にあります。別の名前を指定してください。") from None
        if cursor.rowcount == 0:
            raise ValueError("対象の保存データが見つかりません。")
        conn.commit()


if __name__ == "__main__":
    print(f"Removed {process_pending_object_deletions()} pending S3 template objects.")
