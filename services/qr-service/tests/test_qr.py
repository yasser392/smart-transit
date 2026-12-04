from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_issue_and_verify_roundtrip():
    r = client.post("/qr/tokens", json={"ticket_id": "abc-123"})
    assert r.status_code == 201
    token = r.json()["token"]
    assert token.startswith("TT1.abc-123.")

    v = client.post("/qr/verify", json={"token": token}).json()
    assert v == {"valid": True, "ticket_id": "abc-123", "reason": None}


def test_tampered_token_is_rejected():
    token = client.post("/qr/tokens", json={"ticket_id": "abc-123"}).json()["token"]
    forged = token.replace("abc-123", "abc-124")
    v = client.post("/qr/verify", json={"token": forged}).json()
    assert v["valid"] is False and v["reason"] == "bad_signature"


def test_malformed_token_is_rejected():
    for bad in ["", "hello", "TT1..x", "XX1.abc.def", "TT1.a.b.c"]:
        v = client.post("/qr/verify", json={"token": bad}).json()
        assert v["valid"] is False and v["reason"] == "malformed", bad


def test_secret_change_invalidates_tokens(monkeypatch):
    token = client.post("/qr/tokens", json={"ticket_id": "t1"}).json()["token"]
    monkeypatch.setenv("TICKET_SIGNING_SECRET", "another-secret")
    assert client.post("/qr/verify", json={"token": token}).json()["valid"] is False


def test_render_returns_png():
    r = client.post("/qr/render", json={"data": "TT1.x.y"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_invalid_ticket_id_rejected():
    assert client.post("/qr/tokens", json={"ticket_id": "bad id!"}).status_code == 422


def test_health_and_metrics():
    assert client.get("/health").json()["status"] == "ok"
    assert "qr_tokens_issued_total" in client.get("/metrics").text
