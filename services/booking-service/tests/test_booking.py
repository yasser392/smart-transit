from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db import make_engine
from app.main import create_app
from app.qr_client import QRServiceError


class FakeQR:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.issued: list[str] = []

    def issue_token(self, ticket_id: str) -> str:
        if self.fail:
            raise QRServiceError("down")
        self.issued.append(ticket_id)
        return f"TT1.{ticket_id}.sig"

    def render_png(self, data: str, box_size: int = 8) -> bytes:
        return b"\x89PNG\r\n\x1a\nfake:" + data.encode()


@pytest.fixture
def qr():
    return FakeQR()


@pytest.fixture
def client(qr):
    app = create_app(engine=make_engine("sqlite://"), qr=qr)
    with TestClient(app) as c:
        yield c


BOOKING = {"passenger_name": "Amina B.", "origin": "Sidi Bel Abbes", "destination": "Oran", "quantity": 2}


def test_create_booking_issues_one_signed_ticket_per_passenger(client, qr):
    r = client.post("/bookings", json=BOOKING)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["payment"]["status"] == "SIMULATED_PAID"
    assert body["payment"]["reference"].startswith("SIM-")
    assert float(body["payment"]["amount"]) == 100.0
    assert len(body["tickets"]) == 2
    assert {t["ticket_id"] for t in body["tickets"]} == set(qr.issued)
    for t in body["tickets"]:
        assert t["status"] == "ISSUED"
        assert t["qr_token"] == f"TT1.{t['ticket_id']}.sig"


def test_booking_is_persisted_and_retrievable(client):
    created = client.post("/bookings", json=BOOKING).json()
    fetched = client.get(f"/bookings/{created['booking_id']}").json()
    assert fetched["booking_id"] == created["booking_id"]
    assert len(fetched["tickets"]) == 2
    assert client.get("/bookings").json()[0]["booking_id"] == created["booking_id"]
    tid = created["tickets"][0]["ticket_id"]
    assert client.get(f"/tickets/{tid}").json()["ticket_id"] == tid


def test_qr_png_is_rendered_from_stored_token(client):
    t = client.post("/bookings", json=BOOKING).json()["tickets"][0]
    r = client.get(f"/tickets/{t['ticket_id']}/qr.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content.endswith(t["qr_token"].encode())


def test_qr_service_outage_creates_nothing():
    app = create_app(engine=make_engine("sqlite://"), qr=FakeQR(fail=True))
    with TestClient(app) as c:
        assert c.post("/bookings", json=BOOKING).status_code == 503
        assert c.get("/bookings").json() == []


@pytest.mark.parametrize(
    "patch",
    [
        {"destination": "sidi bel abbes"},
        {"quantity": 0},
        {"quantity": 11},
        {"passenger_name": "A"},
        {"passenger_email": "not-an-email"},
        {"travel_date": str(date.today() - timedelta(days=2))},
    ],
)
def test_invalid_bookings_rejected(client, patch):
    assert client.post("/bookings", json={**BOOKING, **patch}).status_code == 422


def test_unknown_ids_return_404(client):
    assert client.get("/bookings/nope").status_code == 404
    assert client.get("/tickets/nope").status_code == 404


def test_health_version_metrics(client):
    assert client.get("/health").json()["database"] is True
    assert "version" in client.get("/version").json()
    client.post("/bookings", json=BOOKING)
    assert "bookings_created_total" in client.get("/metrics").text
