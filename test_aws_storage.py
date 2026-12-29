import base64
import json
import sys

import db
import pytest
import user_storage


class FakeResult:
    def __init__(self, rows=(), rowcount=0):
        self.rows = list(rows)
        self.rowcount = rowcount

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakePostgres:
    def __init__(self):
        self.items = {}
        self.cleanup = set()

    def connect(self, **_kwargs):
        return FakeConnection(self)


class FakeConnection:
    def __init__(self, database):
        self.database = database

    def execute(self, query, parameters=()):
        if query.startswith("SELECT pg_advisory_xact_lock"):
            return FakeResult()

        if query.startswith("SELECT template_object_key, template_object_version FROM saved_items"):
            owner, kind, name_key = parameters
            row = self.database.items.get((owner, kind, name_key))
            return FakeResult([{
                "template_object_key": row["template_object_key"],
                "template_object_version": row["template_object_version"],
            }] if row else [])

        if query.startswith("INSERT INTO saved_items"):
            owner, kind, name_key, slot, content_json, object_key, version, updated_at = parameters
            self.database.items[(owner, kind, name_key)] = {
                "owner": owner,
                "kind": kind,
                "name_key": name_key,
                "slot": slot,
                "content_json": json.loads(content_json),
                "template_object_key": object_key,
                "template_object_version": version,
                "updated_at": updated_at,
            }
            return FakeResult(rowcount=1)

        if query.startswith("INSERT INTO saved_item_object_cleanup"):
            self.database.cleanup.add(tuple(parameters))
            return FakeResult(rowcount=1)

        if query.startswith("SELECT object_key, version_id FROM saved_item_object_cleanup"):
            rows = [
                {"object_key": key, "version_id": version}
                for key, version in sorted(self.database.cleanup)
            ]
            return FakeResult(rows[:100])

        if query.startswith("DELETE FROM saved_item_object_cleanup"):
            self.database.cleanup.discard(tuple(parameters))
            return FakeResult(rowcount=1)

        if query.startswith("SELECT slot, content_json, template_object_key, template_object_version"):
            owner, kind = parameters
            rows = [
                {key: value for key, value in item.items() if key in {
                    "slot", "content_json", "template_object_key", "template_object_version", "updated_at",
                }}
                for item in self.database.items.values()
                if item["owner"] == owner and item["kind"] == kind
            ]
            return FakeResult(rows)

        if query.startswith("DELETE FROM saved_items"):
            key = tuple(parameters)
            removed = self.database.items.pop(key, None)
            return FakeResult(rowcount=int(removed is not None))

        if query.startswith("UPDATE saved_items SET name_key"):
            new_name, slot, updated_at, owner, kind, old_name = parameters
            old_key = (owner, kind, old_name)
            new_key = (owner, kind, new_name)
            if new_key in self.database.items and new_key != old_key:
                error = RuntimeError("unique constraint violation")
                error.sqlstate = "23505"
                raise error
            item = self.database.items.pop(old_key, None)
            if item is None:
                return FakeResult(rowcount=0)
            item.update(name_key=new_name, slot=slot, updated_at=updated_at)
            self.database.items[new_key] = item
            return FakeResult(rowcount=1)

        raise AssertionError(f"Unexpected SQL: {query}")

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class FakeBody:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data

    def close(self):
        pass


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.fail_deletes = False

    def put_object(self, *, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key, "version-1")] = Body
        return {"VersionId": "version-1"}

    def get_object(self, *, Bucket, Key, VersionId):
        return {"Body": FakeBody(self.objects[(Bucket, Key, VersionId)])}

    def delete_object(self, *, Bucket, Key, VersionId):
        if self.fail_deletes:
            raise OSError("S3 unavailable")
        self.objects.pop((Bucket, Key, VersionId), None)


@pytest.fixture
def aws_storage(monkeypatch):
    database = FakePostgres()
    s3 = FakeS3()
    monkeypatch.setenv("EXCEL_TRANSFER_STORAGE_MODE", "aws")
    monkeypatch.setenv("EXCEL_TRANSFER_DATABASE_URL", "postgresql://test")
    monkeypatch.setenv("EXCEL_TRANSFER_S3_BUCKET", "test-bucket")
    monkeypatch.setenv("EXCEL_TRANSFER_S3_PREFIX", "test-prefix")
    monkeypatch.setattr(db, "connect_postgres", database.connect)
    monkeypatch.setattr(user_storage, "_s3_client", lambda: s3)
    return database, s3


def test_managed_template_round_trip_overwrite_rename_and_delete(aws_storage):
    database, s3 = aws_storage
    content = {"name": "template.xlsx", "data": base64.b64encode(b"first").decode("ascii")}

    user_storage.save_item("USER_A", "template:", "Main", content)
    stored = user_storage.list_items("user_a", "template:")
    assert stored[0]["content"] == content
    assert len(s3.objects) == 1
    old_key = next(iter(s3.objects))

    updated = {"name": "template.xlsx", "data": base64.b64encode(b"second").decode("ascii")}
    user_storage.save_item("USER_A", "template:", "Main", updated)
    assert user_storage.list_items("USER_A", "template:")[0]["content"] == updated
    assert old_key not in s3.objects
    assert len(s3.objects) == 1

    user_storage.rename_item("USER_A", "template:", "Main", "Renamed")
    assert user_storage.list_items("USER_A", "template:")[0]["slot"] == "Renamed"
    user_storage.delete_item("USER_A", "template:", "Renamed")
    assert user_storage.list_items("USER_A", "template:") == []
    assert s3.objects == {}
    assert database.cleanup == set()


def test_s3_cleanup_failure_is_reported_and_queued(aws_storage):
    database, s3 = aws_storage
    content = {"name": "template.xlsx", "data": base64.b64encode(b"file").decode("ascii")}
    user_storage.save_item("USER_A", "template:", "Main", content)
    s3.fail_deletes = True

    with pytest.raises(user_storage.S3CleanupPendingError, match="S3ファイルの整理が未完了"):
        user_storage.delete_item("USER_A", "template:", "Main")

    assert database.items == {}
    assert len(database.cleanup) == 1
    assert len(s3.objects) == 1


def test_managed_storage_requires_database_and_bucket_together(monkeypatch):
    monkeypatch.setenv("EXCEL_TRANSFER_STORAGE_MODE", "aws")
    monkeypatch.setenv("EXCEL_TRANSFER_DATABASE_URL", "postgresql://test")
    monkeypatch.delenv("EXCEL_TRANSFER_S3_BUCKET", raising=False)

    with pytest.raises(RuntimeError, match="両方が必要"):
        user_storage.list_items("USER_A", "config:")


def test_local_mode_rejects_partial_aws_configuration(monkeypatch):
    monkeypatch.setenv("EXCEL_TRANSFER_STORAGE_MODE", "local")
    monkeypatch.setenv("EXCEL_TRANSFER_DATABASE_URL", "postgresql://test")

    with pytest.raises(RuntimeError, match="EXCEL_TRANSFER_STORAGE_MODE=aws"):
        db.postgres_enabled()


def test_postgres_queries_use_psycopg_placeholders(monkeypatch):
    class Cursor:
        def execute(self, query, parameters):
            return query, parameters

    monkeypatch.setenv("EXCEL_TRANSFER_STORAGE_MODE", "aws")
    monkeypatch.setenv("EXCEL_TRANSFER_DATABASE_URL", "postgresql://test")
    monkeypatch.setenv("EXCEL_TRANSFER_S3_BUCKET", "test-bucket")
    result = db._execute(Cursor(), "SELECT * FROM users WHERE system_id = ?", "USER_A")
    assert result == ("SELECT * FROM users WHERE system_id = %s", ("USER_A",))


def test_postgres_backend_does_not_require_access_odbc(monkeypatch):
    connection = object()
    monkeypatch.setenv("EXCEL_TRANSFER_STORAGE_MODE", "aws")
    monkeypatch.setenv("EXCEL_TRANSFER_DATABASE_URL", "postgresql://test")
    monkeypatch.setenv("EXCEL_TRANSFER_S3_BUCKET", "test-bucket")
    monkeypatch.setitem(sys.modules, "pyodbc", None)
    monkeypatch.setattr(db, "connect_postgres", lambda: connection)

    assert db.get_connection() is connection


def test_managed_json_metadata_remains_account_scoped(aws_storage):
    user_storage.save_item("USER_A", "config:", "Fields", {"single_fields": {"Title": ""}})

    assert user_storage.list_items("user_a", "config:")[0]["content"] == {
        "single_fields": {"Title": ""},
    }
    assert user_storage.list_items("USER_B", "config:") == []
