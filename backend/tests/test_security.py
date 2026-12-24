from fastapi.testclient import TestClient

from clipper import security
from clipper.api import app


def test_host_check_accepts_loopback_only():
    assert security.host_allowed("127.0.0.1:8756")
    assert security.host_allowed("localhost:8756")
    assert security.host_allowed("[::1]:8756")
    assert security.host_allowed("testserver")
    assert not security.host_allowed("evil.example")
    assert not security.host_allowed("127.0.0.1.evil.example:8756")
    assert not security.host_allowed("evil.example@127.0.0.1")
    assert not security.host_allowed("")
    assert not security.host_allowed("127.0.0.1:notaport")


def test_origin_check_accepts_app_and_dev_server():
    assert security.origin_allowed("http://127.0.0.1:8756", "127.0.0.1:8756")
    assert security.origin_allowed("http://localhost:8756", "localhost:8756")
    assert security.origin_allowed("http://127.0.0.1:5173", "127.0.0.1:8756")
    assert security.origin_allowed("http://localhost:5173", "127.0.0.1:8756")
    assert not security.origin_allowed("http://evil.example", "127.0.0.1:8756")
    assert not security.origin_allowed("null", "127.0.0.1:8756")
    assert not security.origin_allowed("http://127.0.0.1:8756.evil.example", "127.0.0.1:8756")
    assert not security.origin_allowed("", "127.0.0.1:8756")


def test_api_rejects_dns_rebinding_host():
    with TestClient(app) as client:
        response = client.get("/api/sources", headers={"host": "evil.example"})
        assert response.status_code == 403
        assert "localhost" in response.json()["detail"]


def test_api_rejects_cross_origin_unsafe_request():
    with TestClient(app) as client:
        response = client.post("/api/runner/stop", headers={"origin": "http://evil.example"})
        assert response.status_code == 403
        null_origin = client.post("/api/runner/stop", headers={"origin": "null"})
        assert null_origin.status_code == 403
        metadata = client.post("/api/runner/stop", headers={"sec-fetch-site": "cross-site"})
        assert metadata.status_code == 403


def test_api_allows_same_origin_and_dev_origin():
    with TestClient(app) as client:
        same = client.post("/api/runner/stop", headers={"origin": "http://testserver"})
        assert same.status_code == 200
        dev = client.post(
            "/api/runner/stop",
            headers={"origin": "http://127.0.0.1:5173", "host": "127.0.0.1:8756"},
        )
        assert dev.status_code == 200
        # Non-browser clients (curl, scripts) send no Origin header.
        plain = client.post("/api/runner/stop")
        assert plain.status_code == 200


def test_get_stays_open_for_oauth_callback_navigation():
    with TestClient(app) as client:
        response = client.get(
            "/api/connections/callback",
            headers={"sec-fetch-site": "cross-site", "host": "127.0.0.1:8756"},
        )
        # The route answers itself (400 for a missing code); the guard must not
        # turn a provider redirect into a 403.
        assert response.status_code == 400


def test_editor_documents_get_a_restrictive_csp():
    with TestClient(app) as client:
        response = client.get("/editor/index.html", headers={"host": "127.0.0.1:8756"})
        assert response.status_code in (200, 404)
        csp = response.headers["content-security-policy"]
        assert "default-src 'none'" in csp
        assert "connect-src http://127.0.0.1:8756/editor/ blob: data:" in csp
        assert "form-action 'none'" in csp
        assert "frame-ancestors 'self'" in csp
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert "script-src http://127.0.0.1:8756/editor/" in csp


def test_editor_rejects_foreign_host():
    with TestClient(app) as client:
        response = client.get("/editor/", headers={"host": "evil.example"})
        assert response.status_code == 403
