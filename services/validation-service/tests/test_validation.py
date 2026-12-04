from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.clients import QRServiceError, Verification
from app.db import make_engine, metadata, tickets
from app.main import create_app

TODAY = datetime.now(ZoneInfo("Africa/Algiers")).date()


class FakeVerifier:
    """Accepts tokens shaped like TT1.<id>.ok; anything else is forged."""

    def __init__(self, down: bool = False):
        self.down = down

    def verify(self, token: str) -> Verification:
        if self.down:
            raise QRServiceError("down")
        parts = token.split(".")
        if len(parts) == 3 and parts[0] == "TT1" and parts[2] == "ok":
            return Verification(True, parts[1], None)
        return Verification(False, None, "bad_signature")


class FakeCache:
    def __init__(self):
        self.store: dict[str, dict] = {}

    def get(self, tid):
        return self.store.get(tid)

    def mark_used(self, tid, used_at, gate_id):
        self.store[tid] = {"used_at": used_at, "gate_id": gate_id}

    def ping(self):
        return True


@pytest.fixture
def engine():
    eng = make_engine("sqlite://")
    metadata.create_all(eng)  # tickets table normally comes from booking-service
    return eng


@pytest.fixture
def cache():
    return FakeCache()


@pytest.fixture
def client(engine, cache):
    with TestClient(create_app(engine=engine, verifier=FakeVerifier(), cache=cache)) as c:
        yield c


def add_ticket(engine, tid, travel_date=TODAY, status="ISSUED"):
    with engine.begin() as conn:
        conn.execute(
            tickets.insert().values(
                id=tid, booking_id="b1", passenger_name="Amina", travel_date=travel_date, status=status,
                qr_token=f"TT1.{tid}.ok", issued_at=datetime.now(timezone.utc),
            )
        )


def scan(client, tid, gate="GATE-1"):
    return client.post("/validate", json={"qr_data": f"TT1.{tid}.ok", "gate_id": gate})


def test_first_scan_accepted_second_rejected(client, engine):
    add_ticket(engine, "t1")
    r1 = scan(client, "t1", "GATE-A")
    assert r1.status_code == 200 and r1.json()["result"] == "ACCEPTED" and r1.json()["valid"] is True
    assert r1.json()["passenger_name"] == "Amina"

    r2 = scan(client, "t1", "GATE-B")
    assert r2.status_code == 409
    body = r2.json()
    assert body["result"] == "ALREADY_USED" and body["first_used_gate"] == "GATE-A"


def test_repeat_scan_rejected_from_db_without_cache(engine):
    add_ticket(engine, "t2")
    with TestClient(create_app(engine=engine, verifier=FakeVerifier(), cache=FakeCache())) as c1:
        assert scan(c1, "t2").status_code == 200
    # A second instance with an empty cache must still refuse the ticket (DB is the source of truth).
    with TestClient(create_app(engine=engine, verifier=FakeVerifier(), cache=FakeCache())) as c2:
        r = scan(c2, "t2")
        assert r.status_code == 409 and r.json()["result"] == "ALREADY_USED"


def test_ticket_marked_used_in_db(client, engine):
    add_ticket(engine, "t3")
    scan(client, "t3", "GATE-7")
    with engine.connect() as conn:
        row = conn.execute(tickets.select().where(tickets.c.id == "t3")).first()
    assert row.status == "USED" and row.used_gate == "GATE-7" and row.used_at is not None


def test_forged_and_unknown(client):
    r = client.post("/validate", json={"qr_data": "TT1.t1.forged"})
    assert r.status_code == 403 and r.json()["result"] == "INVALID_QR"
    r = scan(client, "does-not-exist")
    assert r.status_code == 404 and r.json()["result"] == "UNKNOWN_TICKET"


def test_wrong_day(client, engine):
    add_ticket(engine, "old", travel_date=TODAY - timedelta(days=1))
    add_ticket(engine, "future", travel_date=TODAY + timedelta(days=1))
    assert scan(client, "old").json()["result"] == "EXPIRED"
    assert scan(client, "future").json()["result"] == "NOT_YET_VALID"
    with engine.connect() as conn:
        statuses = {r.id: r.status for r in conn.execute(tickets.select())}
    assert statuses == {"old": "ISSUED", "future": "ISSUED"}


def test_every_attempt_is_recorded_and_counted(client, engine):
    add_ticket(engine, "t4")
    scan(client, "t4")
    scan(client, "t4")
    client.post("/validate", json={"qr_data": "garbage"})
    history = client.get("/validations").json()
    assert [h["result"] for h in history] == ["INVALID_QR", "ALREADY_USED", "ACCEPTED"]
    assert client.get("/validations", params={"ticket_id": "t4"}).json()[0]["ticket_id"] == "t4"
    stats = client.get("/stats").json()
    assert stats["total"] == 3
    assert stats["by_result"] == {"ACCEPTED": 1, "ALREADY_USED": 1, "INVALID_QR": 1}
    metrics = client.get("/metrics").text
    assert 'ticket_validations_total{gate="GATE-1",result="ACCEPTED"}' in metrics


def test_qr_service_down_returns_503(engine):
    with TestClient(create_app(engine=engine, verifier=FakeVerifier(down=True), cache=FakeCache())) as c:
        assert c.post("/validate", json={"qr_data": "TT1.x.ok"}).status_code == 503


def test_bad_gate_id_rejected(client):
    assert client.post("/validate", json={"qr_data": "x", "gate_id": "bad gate!"}).status_code == 422
