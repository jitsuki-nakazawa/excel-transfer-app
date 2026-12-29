import base64
from concurrent.futures import ThreadPoolExecutor

import pytest

import db
import user_storage
from app import app
from test_app import make_client, make_template


@pytest.fixture(autouse=True)
def isolated_storage(monkeypatch, tmp_path):
    monkeypatch.setattr(user_storage, "DB_PATH", tmp_path / "saved_items.sqlite3")
    monkeypatch.setattr(db, "find_user_by_system_id", lambda owner: {"system_id": owner})


def save(client, prefix, slot, content):
    return client.post("/api/saved-items", json={
        "action": "save", "prefix": prefix, "slot": slot, "content": content,
        "owner": "OTHER", "system_id": "OTHER",
    })


def items(client, prefix):
    response = client.get("/api/saved-items", query_string={"prefix": prefix, "owner": "OTHER"})
    assert response.status_code == 200
    return response.get_json()["items"]


@pytest.mark.parametrize("kind,slot,content", [
    ("template:", "テンプレート", {"name": "template.xlsx", "data": base64.b64encode(make_template()).decode()}),
    ("config:", "定義", {"single_fields": {"案件名": "説明"}, "array_fields": {}}),
    ("preferences:", "ai-answer", '{"single_fields":{"案件名":"保存内容"}}'),
    ("preferences:", "experiment-report-url", True),
])
def test_saved_items_survive_new_browser_and_are_private(kind, slot, content):
    first = make_client("USER_A")
    second_browser = make_client("user_a")
    other_user = make_client("OTHER")
    assert save(first, kind, slot, content).status_code == 200
    stored = items(second_browser, kind)
    assert len(stored) == 1
    assert stored[0]["slot"] == slot
    assert stored[0]["content"] == content
    assert items(other_user, kind) == []
    assert save(other_user, kind, slot, content).status_code == 200
    assert len(items(first, kind)) == 1


def test_rename_collision_delete_and_overwrite():
    client = make_client("USER_A")
    assert save(client, "config:", "First", {"a": 1}).status_code == 200
    assert save(client, "config:", "first", {"a": 2}).status_code == 200
    assert len(items(client, "config:")) == 1
    assert items(client, "config:")[0]["content"] == {"a": 2}
    assert save(client, "config:", "Second", {"b": 1}).status_code == 200
    assert client.post("/api/saved-items", json={
        "action": "rename", "prefix": "config:", "slot": "first", "newSlot": "SECOND",
    }).status_code == 400
    assert len(items(client, "config:")) == 2
    assert client.post("/api/saved-items", json={
        "action": "rename", "prefix": "config:", "slot": "first", "newSlot": "../renamed",
    }).status_code == 200
    assert make_client("OTHER").post("/api/saved-items", json={
        "action": "delete", "prefix": "config:", "slot": "../renamed",
    }).status_code == 400
    assert client.post("/api/saved-items", json={
        "action": "delete", "prefix": "config:", "slot": "../renamed",
    }).status_code == 200
    assert [item["slot"] for item in items(client, "config:")] == ["Second"]


def test_auth_registration_and_csrf_are_required(monkeypatch):
    anonymous = make_client(None)
    assert anonymous.get("/api/saved-items?prefix=config:").status_code == 401
    assert save(anonymous, "config:", "name", {}).status_code == 401
    client = make_client()
    assert client.post("/api/saved-items", json={}, headers={"X-CSRF-Token": ""}).status_code == 400
    monkeypatch.setattr(db, "find_user_by_system_id", lambda owner: None)
    assert client.get("/api/saved-items?prefix=config:").status_code == 403
    assert save(client, "config:", "name", {}).status_code == 403


@pytest.mark.parametrize("prefix,slot,content", [
    ("bad", "name", {}),
    ("config:", "", {}),
    ("config:", "a" * 201, {}),
    ("config:", "name", []),
    ("template:", "name", {"name": "file.exe", "data": "AA=="}),
    ("template:", "name", {"name": "file.xlsx", "data": "not-base64"}),
    ("template:", "name", {"name": "file.xlsx", "data": ""}),
    ("preferences:", "unknown", "value"),
    ("preferences:", "ai-answer", {}),
    ("preferences:", "experiment-report-url", "true"),
    pytest.param("preferences:", "ai-answer", "a" * 2_000_001, id="oversized-ai-answer"),
])
def test_invalid_saved_content_rejected(prefix, slot, content):
    assert save(make_client(), prefix, slot, content).status_code == 400


def test_malformed_request_and_rename():
    client = make_client()
    for payload in [None, [], {"prefix": [], "slot": "name"}, {"action": "save", "prefix": "config:", "slot": None}]:
        assert client.post("/api/saved-items", json=payload).status_code == 400
    save(client, "config:", "name", {})
    assert client.post("/api/saved-items", json={
        "action": "rename", "prefix": "config:", "slot": "name", "newSlot": None,
    }).status_code == 400


def test_database_failure_is_explicit(monkeypatch):
    def failed(*args):
        raise OSError("test database unavailable")
    monkeypatch.setattr(user_storage, "list_items", failed)
    monkeypatch.setattr(user_storage, "save_item", failed)
    response = make_client().get("/api/saved-items?prefix=config:")
    assert response.status_code == 503
    assert response.get_json()["ok"] is False
    response = save(make_client(), "config:", "name", {})
    assert response.status_code == 503
    assert response.get_json()["ok"] is False


def test_saved_content_size_boundaries():
    client = make_client()
    assert save(client, "preferences:", "ai-answer", "a" * 2_000_000).status_code == 200
    content = {"name": "template.xlsx", "data": base64.b64encode(b"a" * (18 * 1024 * 1024)).decode()}
    assert save(client, "template:", "limit", content).status_code == 200
    content["data"] = base64.b64encode(b"a" * (18 * 1024 * 1024 + 1)).decode()
    assert save(client, "template:", "too-large", content).status_code == 400
    response = save(client, "config:", "huge-request", {"value": "a" * (25 * 1024 * 1024)})
    assert response.status_code == 413
    assert response.get_json()["ok"] is False


def test_concurrent_writes_are_persistent_and_isolated():
    def write(index):
        user_storage.save_item(f"USER_{index % 2}", "config:", str(index), {"index": index})
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(24)))
    assert len(user_storage.list_items("USER_0", "config:")) == 12
    assert len(user_storage.list_items("USER_1", "config:")) == 12
    assert user_storage.DB_PATH.exists()


def test_browser_storage_is_not_used_for_saved_information():
    from pathlib import Path
    scripts = Path(__file__).parent / "static" / "js"
    for name in ("storage.js", "app.js", "result-preview.js"):
        source = (scripts / name).read_text(encoding="utf-8")
        assert "localStorage" not in source
        assert "indexedDB" not in source
