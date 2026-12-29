import base64
import io
import json

import pytest
import boto3
from botocore.exceptions import ClientError
from botocore.stub import ANY, Stubber
from openpyxl import Workbook, load_workbook
from openpyxl.workbook.defined_name import DefinedName

import bedrock_extraction
from minimal_app import app


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


def template_bytes():
    workbook = Workbook()
    workbook.active.title = "報告"
    workbook.defined_names.add(DefinedName("案件名", attr_text="'報告'!$B$2"))
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def transfer_data():
    return {
        "template": (io.BytesIO(template_bytes()), "template.xlsx"),
        "config_json": json.dumps({"single_fields": {"案件名": "表題から抽出"}}, ensure_ascii=False),
        "ai_json": json.dumps({"single_fields": {"案件名": "転記した値"}}, ensure_ascii=False),
    }


def post_transfer(client, data):
    return client.post("/transfer", data=data, headers={"X-Requested-With": "XMLHttpRequest"})


def test_transfer_downloads_excel_without_creating_files(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    response = post_transfer(client, transfer_data())
    assert response.status_code == 200
    result = response.get_json()
    assert result["counts"] == {"success": 1, "fail": 0}
    workbook = load_workbook(io.BytesIO(base64.b64decode(result["file_base64"])))
    assert workbook["報告"]["B2"].value == "転記した値"
    assert list(tmp_path.iterdir()) == []


def test_missing_excel_name_is_reported_as_failure(client):
    data = transfer_data()
    data["config_json"] = '{"single_fields":{"存在しない名前":""}}'
    data["ai_json"] = '{"single_fields":{"存在しない名前":"値"}}'
    result = post_transfer(client, data).get_json()
    assert result["counts"] == {"success": 0, "fail": 1}
    assert result["details"][0]["status"] == "error"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("config_json", "{}"),
        ("config_json", "invalid"),
        ("ai_json", "invalid"),
        ("template", (io.BytesIO(b"not excel"), "broken.xlsx")),
        ("template", (io.BytesIO(b"data"), "broken.txt")),
    ],
)
def test_rejects_invalid_input(client, field, value):
    data = transfer_data()
    data[field] = value
    response = post_transfer(client, data)
    assert response.status_code == 400
    assert response.get_json()["error"]


def test_rejects_remote_or_cross_origin_access(client):
    assert client.get("/", environ_overrides={"REMOTE_ADDR": "192.0.2.1"}).status_code == 403
    assert client.get("/", headers={"Host": "example.com"}).status_code == 403
    assert client.post("/transfer", data=transfer_data()).status_code == 403
    assert client.post(
        "/transfer", data=transfer_data(),
        headers={"X-Requested-With": "XMLHttpRequest", "Origin": "https://example.com"},
    ).status_code == 403


def test_request_size_limit_returns_error(client, monkeypatch):
    monkeypatch.setitem(app.config, "MAX_CONTENT_LENGTH", 1024)
    response = post_transfer(client, transfer_data())
    assert response.status_code == 413
    assert response.get_json()["ok"] is False


def extract_data(source, filename):
    return {
        "source": (io.BytesIO(source), filename),
        "config_json": '{"single_fields":{"案件名":"表題から抽出"},"array_fields":{}}',
    }


def post_extract(client, data):
    return client.post("/extract", data=data, headers={"X-Requested-With": "XMLHttpRequest"})


def fake_bedrock(monkeypatch, response):
    calls = []

    class FakeClient:
        def converse(self, **kwargs):
            calls.append(kwargs)
            return response

    monkeypatch.setattr(bedrock_extraction.boto3, "client", lambda *args, **kwargs: FakeClient())
    return calls


def test_extract_pdf_uses_citations_and_returns_reviewable_json(client, monkeypatch):
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
    calls = fake_bedrock(monkeypatch, {
        "stopReason": "end_turn",
        "output": {"message": {"content": [
            {"citationsContent": {"content": [{"text": '{"single_fields":{"案件名":"PDFの値"},'}]}},
            {"text": '"array_fields":{}}'},
        ]}},
    })
    response = post_extract(client, extract_data(b"%PDF-1.7\nsynthetic", "source.pdf"))
    assert response.status_code == 200
    assert json.loads(response.get_json()["ai_json"])["single_fields"]["案件名"] == "PDFの値"
    assert calls[0]["modelId"] == bedrock_extraction.DEFAULT_MODEL
    document = calls[0]["messages"][0]["content"][0]["document"]
    assert document["citations"] == {"enabled": True}
    assert document["source"]["bytes"] == b"%PDF-1.7\nsynthetic"


def test_extracted_result_can_be_reviewed_and_transferred(client, monkeypatch):
    fake_bedrock(monkeypatch, {
        "stopReason": "end_turn",
        "output": {"message": {"content": [{"text": '{"single_fields":{"案件名":"AIの値"},"array_fields":{}}'}]}},
    })
    extracted = post_extract(client, extract_data(b"%PDF-1.7\nsynthetic", "source.pdf")).get_json()
    answer = json.loads(extracted["ai_json"])
    answer["single_fields"]["案件名"] = "確認後の値"
    data = transfer_data()
    data["ai_json"] = json.dumps(answer, ensure_ascii=False)
    result = post_transfer(client, data).get_json()
    workbook = load_workbook(io.BytesIO(base64.b64decode(result["file_base64"])))
    assert workbook["報告"]["B2"].value == "確認後の値"


def test_extract_conforms_to_bedrock_sdk_schema(client, monkeypatch):
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
    sdk_client = boto3.client(
        "bedrock-runtime", region_name="ap-northeast-1",
        aws_access_key_id="test", aws_secret_access_key="test",
    )
    with Stubber(sdk_client) as stubber:
        stubber.add_response(
            "converse",
            {
                "output": {"message": {"role": "assistant", "content": [
                    {"text": '{"single_fields":{"案件名":"値"},"array_fields":{}}'},
                ]}},
                "stopReason": "end_turn",
                "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 1},
            },
            {
                "modelId": bedrock_extraction.DEFAULT_MODEL,
                "messages": ANY,
                "inferenceConfig": {"maxTokens": 4096, "temperature": 0},
            },
        )
        monkeypatch.setattr(bedrock_extraction.boto3, "client", lambda *args, **kwargs: sdk_client)
        assert post_extract(client, extract_data(b"%PDF-1.7\nsynthetic", "source.pdf")).status_code == 200
        stubber.assert_no_pending_responses()


@pytest.mark.parametrize("filename", ["source.xlsx", "source.xlsm"])
def test_extract_excel_sends_cell_values_not_workbook(client, monkeypatch, filename):
    calls = fake_bedrock(monkeypatch, {
        "stopReason": "end_turn",
        "output": {"message": {"content": [{"text": '{"single_fields":{"案件名":"値"},"array_fields":{}}'}]}},
    })
    workbook = Workbook()
    workbook.active.title = "資料"
    workbook.active["B2"] = "サンプル"
    output = io.BytesIO()
    workbook.save(output)
    response = post_extract(client, extract_data(output.getvalue(), filename))
    assert response.status_code == 200
    content = calls[0]["messages"][0]["content"]
    assert "資料" in content[0]["text"] and "B2" in content[0]["text"] and "サンプル" in content[0]["text"]
    assert all("document" not in block for block in content)


@pytest.mark.parametrize(
    "response",
    [
        {"stopReason": "max_tokens", "output": {"message": {"content": []}}},
        {"stopReason": "end_turn", "output": {"message": {"content": [{"text": "not json"}]}}},
        {"stopReason": "end_turn", "output": {"message": {"content": [{"text": '{"single_fields":{},"array_fields":{}}'}]}}},
    ],
)
def test_extract_rejects_incomplete_model_response(client, monkeypatch, response):
    fake_bedrock(monkeypatch, response)
    result = post_extract(client, extract_data(b"%PDF-1.7\nsynthetic", "source.pdf"))
    assert result.status_code == 502
    assert not result.get_json()["ok"]


def test_extract_rejects_invalid_source_without_calling_bedrock(client, monkeypatch):
    calls = fake_bedrock(monkeypatch, {})
    assert post_extract(client, extract_data(b"not a pdf", "source.pdf")).status_code == 400
    assert post_extract(client, extract_data(b"data", "source.txt")).status_code == 400
    monkeypatch.setattr(bedrock_extraction, "MAX_SOURCE_BYTES", 10)
    assert post_extract(client, extract_data(b"%PDF-123456", "source.pdf")).status_code == 400
    assert calls == []


def test_extract_rejects_excel_over_cell_limit_without_calling_bedrock(client, monkeypatch):
    calls = fake_bedrock(monkeypatch, {})
    monkeypatch.setattr(bedrock_extraction, "MAX_EXCEL_CELLS", 3)
    workbook = Workbook()
    workbook.active["B2"] = "value"
    output = io.BytesIO()
    workbook.save(output)
    response = post_extract(client, extract_data(output.getvalue(), "source.xlsx"))
    assert response.status_code == 400
    assert calls == []


def test_extract_reports_bedrock_permission_error_without_leaking_details(client, monkeypatch):
    class FakeClient:
        def converse(self, **kwargs):
            raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "sensitive details"}}, "Converse")

    monkeypatch.setattr(bedrock_extraction.boto3, "client", lambda *args, **kwargs: FakeClient())
    response = post_extract(client, extract_data(b"%PDF-1.7\nsynthetic", "source.pdf"))
    assert response.status_code == 503
    assert "AccessDeniedException" in response.get_json()["error"]
    assert b"sensitive details" not in response.data
