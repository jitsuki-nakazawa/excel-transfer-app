import io
import json
import subprocess
from types import SimpleNamespace
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
from waitress.adjustments import Adjustments
from waitress.proxy_headers import proxy_headers_middleware

import ad_auth
import app as app_module
import db
from app import app
from test_app import make_client, make_template


@pytest.fixture
def users(monkeypatch, tmp_path):
    records = {
        "U0012345": {
            "system_id": "U0012345", "department_id": 1,
            "department_name": "実企", "user_name": "山田",
        },
        "OTHER": {
            "system_id": "OTHER", "department_id": 2,
            "department_name": "実管", "user_name": "別の利用者",
        },
    }
    monkeypatch.setattr(db, "find_user_by_system_id", lambda system_id: records.get(system_id))
    monkeypatch.setattr(app_module, "OUTPUT_DIR", tmp_path / "output")
    return records


@pytest.mark.parametrize("path,method", [
    ("/transfer", "post"), ("/api/users", "get"), ("/api/users", "post"),
    ("/api/users/update", "post"), ("/api/departments", "get"),
    ("/api/usage-summary", "get"), ("/open-output-file", "post"),
    ("/open-output-folder", "post"),
])
def test_anonymous_requests_are_rejected(path, method):
    response = getattr(make_client(None), method)(path)
    assert response.status_code == 401


def test_old_id_only_session_cannot_authenticate():
    client = make_client(None)
    with client.session_transaction() as session:
        session["system_id"] = "U0012345"
    assert client.post("/transfer", data={"system_id": "U0012345"}).status_code == 401


def test_sign_in_requires_password_and_clears_previous_identity(users):
    client = make_client()
    response = client.post("/api/sign-in", data={"system_id": "U0012345"})
    assert response.status_code == 401
    assert client.get("/api/session").get_json()["system_id"] is None


def test_ad_sign_in_session_and_sign_out(users, monkeypatch):
    calls = []

    def authenticate(system_id, password):
        calls.append((system_id, password))
        return "U0012345"

    monkeypatch.setattr(ad_auth, "authenticate", authenticate)
    client = make_client(None)
    response = client.post("/api/sign-in", data={"system_id": "u0012345", "password": "secret-value"})
    assert response.status_code == 200
    assert calls == [("u0012345", "secret-value")]
    assert response.get_json()["user"] == users["U0012345"]
    assert "secret-value" not in response.headers.get("Set-Cookie", "")
    with client.session_transaction() as session:
        assert session["ad_system_id"] == "U0012345"
        assert "password" not in session
        assert session.permanent
    assert client.get("/api/session").get_json()["user"] == users["U0012345"]
    assert client.post("/api/sign-out").status_code == 200
    assert client.get("/api/users").status_code == 401


def test_invalid_credentials_and_unavailable_ad_have_distinct_errors(users, monkeypatch):
    client = make_client(None)
    for exception, status in [(ad_auth.InvalidCredentials, 401), (ad_auth.AuthenticationUnavailable, 503)]:
        def authenticate(system_id, password):
            raise exception
        monkeypatch.setattr(ad_auth, "authenticate", authenticate)
        response = client.post("/api/sign-in", data={"system_id": "U0012345", "password": "secret-value"})
        assert response.status_code == status
        assert response.get_json()["ok"] is False
        assert "secret-value" not in response.get_data(as_text=True)
        assert client.get("/api/session").get_json()["system_id"] is None


def test_unregistered_ad_user_can_only_register_themselves(users, monkeypatch):
    client = make_client("NEWUSER")
    calls = []

    def add_user(department_id, user_name, system_id):
        calls.append((department_id, user_name, system_id))
        return {"system_id": system_id}

    monkeypatch.setattr(db, "add_user", add_user)
    assert client.post("/transfer").status_code == 403
    response = client.post("/api/users", data={
        "department_id": "1", "user_name": "本人", "system_id": "OTHER",
    })
    assert response.status_code == 200
    assert calls == [(1, "本人", "NEWUSER")]
    assert make_client().post("/api/users").status_code == 409


def test_user_lookup_update_and_usage_ignore_client_supplied_id(users, monkeypatch):
    client = make_client()
    response = client.get("/api/users?system_id=OTHER")
    assert response.get_json()["users"] == [users["U0012345"]]
    updates = []
    usage = []

    def update_user(system_id, department_id, user_name):
        updates.append((system_id, department_id, user_name))
        return users["U0012345"]

    monkeypatch.setattr(db, "update_user", update_user)
    monkeypatch.setattr(db, "record_usage", usage.append)
    assert client.post("/api/users/update", data={
        "system_id": "OTHER", "department_id": "1", "user_name": "本人",
    }).status_code == 200
    assert updates == [("U0012345", 1, "本人")]
    response = client.post("/transfer", data={
        "system_id": "OTHER",
        "template": (io.BytesIO(make_template()), "template.xlsx"),
        "ai_json": '{"single_fields":{"案件名":"認証テスト"}}',
    })
    assert response.status_code == 200
    assert usage == ["U0012345"]


def test_usage_failure_is_reported(users, monkeypatch):
    def record_usage(system_id):
        raise RuntimeError("DB unavailable")
    monkeypatch.setattr(db, "record_usage", record_usage)
    response = make_client().post("/transfer", data={
        "template": (io.BytesIO(make_template()), "template.xlsx"),
        "ai_json": '{"single_fields":{"案件名":"テスト"}}',
    })
    assert response.status_code == 503
    assert not app_module.OUTPUT_DIR.exists()


@pytest.mark.parametrize("path", ["/api/sign-in", "/api/users", "/api/users/update", "/transfer", "/api/sign-out"])
@pytest.mark.parametrize("token", ["", "invalid", "不正"])
def test_csrf_required_for_post(path, token):
    client = make_client()
    response = client.post(path, headers={"X-CSRF-Token": token})
    assert response.status_code == 400


def test_local_http_allowed_but_lan_http_rejected():
    client = make_client(None)
    response = client.get("/")
    assert response.status_code == 200
    assert b'csrf-token' in response.data
    assert response.headers["Cache-Control"] == "no-store"
    for address in ["127.0.0.1", "192.0.2.10"]:
        response = client.post(
            "/api/sign-in", base_url="http://server.example",
            environ_overrides={"REMOTE_ADDR": address},
        )
        assert response.status_code == 403
    response = client.get(
        "/api/session", base_url="https://server.example",
        environ_overrides={"REMOTE_ADDR": "192.0.2.10"},
    )
    assert response.status_code == 200
    response = client.post(
        "/api/sign-in", base_url="http://server.example",
        headers={"X-Forwarded-Proto": "https"},
    )
    assert response.status_code == 403


def test_http_test_mode_keeps_auth_and_csrf_checks(users, monkeypatch):
    monkeypatch.setitem(app.config, "ALLOW_INSECURE_HTTP", True)
    client = make_client(None)
    options = {
        "base_url": "http://10.168.122.60:5101",
        "environ_overrides": {"REMOTE_ADDR": "192.0.2.10"},
    }
    response = client.get("/", **options)
    assert response.status_code == 200
    assert "通信は暗号化されません" not in response.get_data(as_text=True)
    with client.session_transaction(base_url=options["base_url"]) as session:
        session["csrf_token"] = "test-csrf-token"
    assert client.get("/api/session", **options).status_code == 200
    assert client.post("/transfer", **options).status_code == 401
    assert client.post("/api/users", **options).status_code == 401
    assert client.post("/api/sign-in", headers={"X-CSRF-Token": "invalid"}, **options).status_code == 400
    assert client.post("/api/sign-in", data={"system_id": "U0012345"}, **options).status_code == 401


def test_cookie_attributes_and_expired_session(users, monkeypatch):
    client = app.test_client()
    response = client.get("/")
    cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
    monkeypatch.setitem(app.config, "PERMANENT_SESSION_LIFETIME", -1)
    client = make_client()
    assert client.get("/api/users").status_code == 401


@pytest.mark.parametrize("remote_addr,proto,status", [
    ("127.0.0.1", "https", 200),
    ("127.0.0.1", "http", 403),
    ("127.0.0.1", None, 403),
    ("192.0.2.10", "https", 403),
    ("192.0.2.10", None, 403),
    ("127.0.0.1", "https,http", 400),
])
def test_iis_proxy_trust_is_limited_to_loopback(remote_addr, proto, status, monkeypatch):
    middleware = proxy_headers_middleware(
        app.wsgi_app,
        trusted_proxy="127.0.0.1",
        trusted_proxy_count=1,
        trusted_proxy_headers={"x-forwarded-proto"},
    )
    monkeypatch.setattr(app, "wsgi_app", middleware)
    monkeypatch.setitem(app.config, "SESSION_COOKIE_SECURE", True)
    headers = {"X-Forwarded-Host": "attacker.example", "X-Forwarded-For": "127.0.0.1"}
    if proto is not None:
        headers["X-Forwarded-Proto"] = proto
    response = app.test_client().get(
        "/", base_url="http://10.168.122.60",
        environ_overrides={"REMOTE_ADDR": remote_addr},
        headers=headers,
    )
    assert response.status_code == status
    if status == 200:
        assert b"signInPassword" in response.data
        cookie = response.headers["Set-Cookie"]
        assert "Secure" in cookie
        assert "HttpOnly" in cookie
        assert "SameSite=Lax" in cookie


def test_iis_launch_flags_and_rewrite_configuration():
    base = Path(__file__).resolve().parent
    launcher = (base / "run_iis.bat").read_text(encoding="utf-8")
    command = next(line for line in launcher.splitlines() if " -m waitress " in line)
    arguments = command.split(" -m waitress ", 1)[1].split()
    options, positional = Adjustments.parse_args(arguments)
    options.pop("help")
    options.pop("call")
    adjustments = Adjustments(**options)
    assert positional == ["app:app"]
    assert adjustments.host == "127.0.0.1"
    assert adjustments.port == 5101
    assert adjustments.trusted_proxy == "127.0.0.1"
    assert adjustments.trusted_proxy_count == 1
    assert adjustments.trusted_proxy_headers == {"x-forwarded-proto"}
    assert adjustments.clear_untrusted_proxy_headers
    assert 'set "SESSION_HTTPS_ONLY=true"' in launcher
    config = ET.parse(base / "deploy" / "iis" / "web.config")
    rules = config.findall("./system.webServer/rewrite/rules/rule")
    assert len(rules) == 3
    assert rules[0].find("action").get("statusCode") == "403"
    assert rules[1].find("action").get("statusCode") == "403"
    variables = {item.get("name"): item.get("value") for item in rules[2].findall("serverVariables/set")}
    assert variables == {"HTTP_X_FORWARDED_PROTO": "https", "HTTP_HOST": "10.168.122.60"}
    assert rules[2].find("action").get("url") == "http://127.0.0.1:5101/{R:1}"


def test_shared_iis_http_prefix_end_to_end(users, monkeypatch):
    import http.cookiejar
    import re
    import threading
    import urllib.parse
    import urllib.request
    from waitress import create_server

    monkeypatch.setitem(app.config, "ALLOW_INSECURE_HTTP", True)
    monkeypatch.setitem(app.config, "SESSION_COOKIE_PATH", "/excel-transfer/")
    monkeypatch.setattr(ad_auth, "authenticate", lambda system_id, password: "U0012345")
    monkeypatch.setattr(db, "record_usage", lambda system_id: None)
    server = create_server(app, host="127.0.0.1", port=0, url_prefix="/excel-transfer")
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    root = f"http://127.0.0.1:{server.effective_port}/excel-transfer/"
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar)
    )

    def post(path, data):
        request = urllib.request.Request(
            root + path, data=urllib.parse.urlencode(data).encode(),
            headers={"X-CSRF-Token": token},
        )
        return opener.open(request, timeout=5)

    try:
        with opener.open(root, timeout=5) as response:
            html = response.read().decode()
        assert 'name="app-root" content="/excel-transfer/"' in html
        assert 'action="/excel-transfer/transfer"' in html
        assert 'src="/excel-transfer/static/js/app.js"' in html
        token = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)
        assert any(cookie.name == "excel_transfer_session" and cookie.path == "/excel-transfer/" for cookie in jar)
        with opener.open(root + "static/js/state.js", timeout=5) as response:
            assert response.status == 200
        with post("api/sign-in", {"system_id": "U0012345", "password": "test-password"}) as response:
            assert json.load(response)["user"] == users["U0012345"]
        with opener.open(root + "api/session", timeout=5) as response:
            assert json.load(response)["system_id"] == "U0012345"
        import base64
        with post("transfer", {
            "template_base64": base64.b64encode(make_template()).decode(),
            "template_name": "template.xlsx",
            "ai_json": '{"single_fields":{"案件名":"prefix test"}}',
        }) as response:
            assert response.status == 200
            assert response.read().startswith(b"PK")
        with post("api/sign-out", {}) as response:
            assert json.load(response)["ok"]
    finally:
        server.close()
        thread.join(timeout=5)


def test_shared_iis_http_rules_and_launch(monkeypatch):
    import waitress
    import run_iis_http_test

    base = Path(__file__).resolve().parent
    launcher = (base / "run_iis_http_test.bat").read_text()
    assert '".venv\\Scripts\\python.exe" run_iis_http_test.py' in launcher
    calls = []
    monkeypatch.setattr(waitress, "serve", lambda application, **options: calls.append((application, options)))
    for key in ("ALLOW_INSECURE_HTTP", "SESSION_HTTPS_ONLY", "APP_URL_PREFIX"):
        monkeypatch.setenv(key, "")
    run_iis_http_test.main()
    import os
    assert os.environ["ALLOW_INSECURE_HTTP"] == "true"
    assert os.environ["SESSION_HTTPS_ONLY"] == "false"
    assert os.environ["APP_URL_PREFIX"] == "/excel-transfer"
    assert calls[0][0] is app
    settings = Adjustments(**calls[0][1])
    assert settings.host == "127.0.0.1"
    assert settings.port == 15101
    assert settings.url_prefix == "/excel-transfer"
    assert settings.trusted_proxy is None
    rules = ET.parse(base / "deploy" / "iis" / "shared-http-rules.xml").getroot()
    assert rules[0].find("match").get("url") == "^excel-transfer$"
    assert rules[1].find("match").get("url") == "^excel-transfer/(.*)$"
    assert rules[1].find("action").get("url") == "http://127.0.0.1:15101/excel-transfer/{R:1}"


def test_legacy_iis_redirect_discards_path_and_query():
    base = Path(__file__).resolve().parent
    config = ET.parse(base / "deploy" / "iis" / "legacy" / "web.config")
    rules = config.find("./system.webServer/rewrite/rules")
    assert rules[0].tag == "clear"
    rule = rules.find("rule")
    assert rule.find("match").get("url") == ".*"
    action = rule.find("action")
    assert action.get("type") == "Redirect"
    assert action.get("redirectType") == "Found"
    assert action.get("appendQueryString") == "false"
    assert action.get("url") == "http://10.168.122.60/excel-transfer/"


@pytest.mark.parametrize("system_id,password", [
    ("", "password"), ("user@domain", "password"), ("domain\\user", "password"),
    ("user name", "password"), ("user", ""), ("user", "bad\x00value"),
])
def test_ad_rejects_invalid_input_without_process(system_id, password, monkeypatch):
    def run(*args, **kwargs):
        pytest.fail("Invalid credentials must not start PowerShell")
    monkeypatch.setattr(ad_auth.subprocess, "run", run)
    with pytest.raises(ad_auth.InvalidCredentials):
        ad_auth.authenticate(system_id, password)


def test_ad_payload_uses_stdin_and_validates_result(monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout=b'{"status":"success","system_id":"u0012345"}')

    monkeypatch.setattr(ad_auth.subprocess, "run", run)
    assert ad_auth.authenticate("U0012345", "secret-value") == "U0012345"
    args, kwargs = calls[0]
    assert all("secret-value" not in arg for arg in args)
    assert json.loads(kwargs["input"])["password"] == "secret-value"
    assert kwargs["timeout"] > 0


@pytest.mark.parametrize("result,exception", [
    (SimpleNamespace(returncode=1, stdout=b""), ad_auth.AuthenticationUnavailable),
    (SimpleNamespace(returncode=0, stdout=b"not-json"), ad_auth.AuthenticationUnavailable),
    (SimpleNamespace(returncode=0, stdout=b"[]"), ad_auth.AuthenticationUnavailable),
    (SimpleNamespace(returncode=0, stdout=b'{"status":"invalid"}'), ad_auth.InvalidCredentials),
    (SimpleNamespace(returncode=0, stdout=b'{"status":"unavailable"}'), ad_auth.AuthenticationUnavailable),
    (SimpleNamespace(returncode=0, stdout=b'{"status":"success","system_id":"OTHER"}'), ad_auth.InvalidCredentials),
])
def test_ad_fails_closed_for_process_results(result, exception, monkeypatch):
    monkeypatch.setattr(ad_auth.subprocess, "run", lambda *args, **kwargs: result)
    with pytest.raises(exception):
        ad_auth.authenticate("U0012345", "secret-value")


def test_ad_timeout_is_unavailable(monkeypatch):
    def run(*args, **kwargs):
        raise subprocess.TimeoutExpired("powershell", 60)
    monkeypatch.setattr(ad_auth.subprocess, "run", run)
    with pytest.raises(ad_auth.AuthenticationUnavailable):
        ad_auth.authenticate("U0012345", "secret-value")
