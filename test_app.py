import io
import base64
import json
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.workbook.defined_name import DefinedName

import db
import ad_auth
import app as app_module
from app import app


def make_client(system_id="U0012345"):
    client = app.test_client()
    with client.session_transaction() as session:
        session["csrf_token"] = "test-csrf-token"
        if system_id:
            session["ad_system_id"] = system_id
    client.environ_base["HTTP_X_CSRF_TOKEN"] = "test-csrf-token"
    return client


@pytest.fixture
def transfer_client(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr(db, "find_user_by_system_id", lambda system_id: {"system_id": system_id})
    monkeypatch.setattr(db, "record_usage", lambda system_id: None)
    return make_client()


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "users.accdb")
    monkeypatch.setattr(app_module, "OUTPUT_DIR", tmp_path / "output")
    yield db.DB_PATH


def make_template() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "報告"
    sheet["B2"] = "元の値"
    sheet["B3"] = ""
    workbook.defined_names.add(DefinedName("案件名", attr_text="'報告'!$B$2"))
    workbook.defined_names.add(DefinedName("参考URL_1", attr_text="'報告'!$B$3"))
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_transfer_writes_named_ranges(transfer_client):
    client = transfer_client
    response = client.post(
        "/transfer",
        data={
            "template": (io.BytesIO(make_template()), "template.xlsx"),
            "ai_json": '{"single_fields":{"案件名":"新しい案件"},"array_fields":{"参考URL":[{"value":"公式","url":"https://example.com"}]}}',
            "config_json": "",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data))
    sheet = workbook["報告"]
    assert sheet["B2"].value == "新しい案件"
    assert sheet["B3"].value == "公式"
    assert sheet["B3"].hyperlink.target == "https://example.com"
    assert sheet["B3"].font.color.rgb == "000563C1"
    assert sheet["B3"].font.underline == "single"
    details = json.loads(base64.b64decode(response.headers["X-Transfer-Details"]))
    assert {item["name"] for item in details["details"] if item["status"] == "success"} >= {"案件名", "参考URL_1"}


def test_transfer_accepts_href_and_url_string_items(transfer_client):
    client = transfer_client
    response = client.post(
        "/transfer",
        data={
            "template": (io.BytesIO(make_template()), "template.xlsx"),
            "ai_json": '{"array_fields":{"参考URL":[{"name":"公式","href":"https://example.com/href"},"https://example.com/raw"]}}',
            "config_json": "",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data))
    sheet = workbook["報告"]
    assert sheet["B3"].hyperlink.target == "https://example.com/href"


def test_transfer_applies_config_url_rules(transfer_client):
    client = transfer_client
    response = client.post(
        "/transfer",
        data={
            "template": (io.BytesIO(make_template()), "template.xlsx"),
            "ai_json": '{"array_fields":{"参考URL":["ABC-123"]}}',
            "config_json": json.dumps(
                {
                    "array_fields": {"参考URL": ""},
                    "url_rules": [{"pattern": r"^ABC-(\d+)$", "template": "https://example.com/docs?no={1}"}],
                }
            ),
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data))
    sheet = workbook["報告"]
    assert sheet["B3"].value == "ABC-123"
    assert sheet["B3"].hyperlink.target == "https://example.com/docs?no=123"


def test_transfer_without_url_rules_leaves_plain_text_unlinked(transfer_client):
    client = transfer_client
    response = client.post(
        "/transfer",
        data={
            "template": (io.BytesIO(make_template()), "template.xlsx"),
            "ai_json": '{"array_fields":{"参考URL":["ABC-123"]}}',
            "config_json": "",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data))
    sheet = workbook["報告"]
    assert sheet["B3"].value == "ABC-123"
    assert sheet["B3"].hyperlink is None


def test_transfer_experiment_report_url_rules_require_opt_in(transfer_client):
    client = transfer_client
    response = client.post(
        "/transfer",
        data={
            "template": (io.BytesIO(make_template()), "template.xlsx"),
            "ai_json": '{"array_fields":{"参考URL":["特願2020-123456"]}}',
            "config_json": "",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data))
    sheet = workbook["報告"]
    assert sheet["B3"].hyperlink is None

    response = client.post(
        "/transfer",
        data={
            "template": (io.BytesIO(make_template()), "template.xlsx"),
            "ai_json": '{"array_fields":{"参考URL":["特願2020-123456"]}}',
            "config_json": "",
            "use_experiment_report_url_rules": "1",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data))
    sheet = workbook["報告"]
    assert sheet["B3"].hyperlink.target == (
        "http://www.patproxy.idc.e.melco.co.jp/sys1/patlics/JpGazetteUrl.jsp?&docNo=12020000123456"
    )


def test_transfer_accepts_saved_template_base64(transfer_client):
    client = transfer_client
    response = client.post(
        "/transfer",
        data={
            "template_base64": base64.b64encode(make_template()).decode("ascii"),
            "template_name": "saved-template.xlsx",
            "ai_json": '{"single_fields":{"案件名":"保存テンプレート経由"}}',
            "config_json": "",
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data))
    assert workbook["報告"]["B2"].value == "保存テンプレート経由"


def test_empty_config_json_infers_transfer_items(transfer_client):
    client = transfer_client
    response = client.post(
        "/transfer",
        data={
            "template": (io.BytesIO(make_template()), "template.xlsx"),
            "ai_json": '{"single_fields":{"案件名":"自動判定"}}',
            "config_json": '{"single_fields":{},"array_fields":{}}',
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.data))
    assert workbook["報告"]["B2"].value == "自動判定"


def test_department_master_is_seeded_and_sorted_alphabetically(isolated_db):
    client = make_client()

    response = client.get("/api/departments")
    assert response.status_code == 200
    names = [item["name"] for item in response.get_json()["departments"]]
    assert set(names) == set(db.DEPARTMENT_MASTER)
    # 「実験部」「その他」は仕様上、アルファベット順に関わらず末尾に固定表示される。
    fixed_last = ("実験部", "その他")
    body, tail = names[: -len(fixed_last)], names[-len(fixed_last):]
    assert body == sorted(body)
    assert tail == list(fixed_last)


def test_register_user_and_sign_in(isolated_db, monkeypatch):
    monkeypatch.setattr(ad_auth, "authenticate", lambda system_id, password: "U0012345")
    client = make_client()
    departments = client.get("/api/departments").get_json()["departments"]
    department = next(item for item in departments if item["name"] == "実企")

    response = client.post(
        "/api/users",
        data={"department_id": str(department["id"]), "user_name": "山田太郎", "system_id": "U0012345"},
    )
    assert response.status_code == 200
    assert response.get_json()["user"]["department_name"] == "実企"

    response = client.get("/api/users")
    assert response.status_code == 200
    assert response.get_json()["users"][0]["system_id"] == "U0012345"

    response = client.get("/api/users", query_string={"system_id": "U0012345"})
    assert response.status_code == 200
    users = response.get_json()["users"]
    assert len(users) == 1
    assert users[0]["department_name"] == "実企"
    assert users[0]["system_id"] == "U0012345"

    response = client.get("/api/users", query_string={"system_id": "unknown"})
    assert response.status_code == 200
    assert response.get_json()["users"][0]["system_id"] == "U0012345"

    response = client.post("/api/sign-in", data={"system_id": "U0012345", "password": "test-password"})
    assert response.status_code == 200
    assert response.get_json()["user"]["user_name"] == "山田太郎"

    monkeypatch.setattr(ad_auth, "authenticate", lambda system_id, password: "NEWUSER")
    response = client.post("/api/sign-in", data={"system_id": "NEWUSER", "password": "test-password"})
    assert response.status_code == 200
    assert response.get_json()["user"] is None
    assert response.get_json()["system_id"] == "NEWUSER"


def test_register_user_requires_existing_department(isolated_db):
    client = make_client()
    response = client.post(
        "/api/users",
        data={"department_id": "9999", "user_name": "山田太郎", "system_id": "U0012345"},
    )
    assert response.status_code == 400
    assert response.get_json()["ok"] is False


def test_transfer_records_usage_by_department(isolated_db):
    client = make_client()
    departments = client.get("/api/departments").get_json()["departments"]
    department = next(item for item in departments if item["name"] == "実企")
    client.post(
        "/api/users",
        data={"department_id": str(department["id"]), "user_name": "山田太郎", "system_id": "U0012345"},
    )

    response = client.post(
        "/transfer",
        data={
            "template": (io.BytesIO(make_template()), "template.xlsx"),
            "ai_json": '{"single_fields":{"案件名":"利用ログ確認"}}',
            "config_json": "",
            "system_id": "SOMEONE_ELSE",
        },
        content_type="multipart/form-data",
    )
    assert response.status_code == 200

    summary = client.get("/api/usage-summary").get_json()["summary"]
    row = next(item for item in summary if item["department_name"] == "実企")
    assert row["usage_count"] == 1
    assert row["user_count"] == 1
