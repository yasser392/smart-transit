"""Booking service: creates passenger bookings (payment is simulated) and issues
one QR ticket per traveller, using the QR service to sign each ticket token."""

import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field, model_validator

from .db import bookings, init_schema, make_engine, tickets, wait_for_db
from .qr_client import QRClient, QRServiceError

APP_VERSION = os.getenv("APP_VERSION", "dev")
SERVICE_NAME = "booking-service"

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger(SERVICE_NAME)

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["route"])
BOOKINGS_CREATED = Counter("bookings_created_total", "Bookings created")
TICKETS_ISSUED = Counter("tickets_issued_total", "Tickets issued")
BOOKING_FAILURES = Counter("booking_failures_total", "Bookings that failed", ["reason"])


class BookingRequest(BaseModel):
    passenger_name: str = Field(min_length=2, max_length=120)
    passenger_email: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    origin: str = Field(min_length=2, max_length=80)
    destination: str = Field(min_length=2, max_length=80)
    travel_date: date | None = Field(default=None, description="Defaults to today (service time zone)")
    quantity: int = Field(default=1, ge=1, le=10, description="Number of tickets (one QR each)")

    @model_validator(mode="after")
    def _check_route(self):
        if self.origin.strip().lower() == self.destination.strip().lower():
            raise ValueError("origin and destination must differ")
        return self


class TicketOut(BaseModel):
    ticket_id: str
    status: str
    travel_date: date
    qr_token: str
    qr_image_path: str
    used_at: datetime | None = None
    used_gate: str | None = None


class PaymentOut(BaseModel):
    status: str
    amount: Decimal
    currency: str
    reference: str


class BookingOut(BaseModel):
    booking_id: str
    passenger_name: str
    passenger_email: str | None
    origin: str
    destination: str
    travel_date: date
    quantity: int
    created_at: datetime
    payment: PaymentOut
    tickets: list[TicketOut]


def _ticket_out(row) -> TicketOut:
    return TicketOut(
        ticket_id=row.id,
        status=row.status,
        travel_date=row.travel_date,
        qr_token=row.qr_token,
        qr_image_path=f"/tickets/{row.id}/qr.png",
        used_at=row.used_at,
        used_gate=row.used_gate,
    )


def _booking_out(b, ticket_rows) -> BookingOut:
    return BookingOut(
        booking_id=b.id,
        passenger_name=b.passenger_name,
        passenger_email=b.passenger_email,
        origin=b.origin,
        destination=b.destination,
        travel_date=b.travel_date,
        quantity=b.quantity,
        created_at=b.created_at,
        payment=PaymentOut(status=b.payment_status, amount=b.amount, currency=b.currency, reference=b.payment_reference),
        tickets=[_ticket_out(t) for t in ticket_rows],
    )


def create_app(engine: sa.Engine | None = None, qr: QRClient | None = None) -> FastAPI:
    engine = engine or make_engine(os.getenv("DATABASE_URL", "sqlite:///./booking.db"))
    qr = qr or QRClient(os.getenv("QR_SERVICE_URL", "http://qr-service:8000"))
    tz = ZoneInfo(os.getenv("TRANSIT_TIMEZONE", "Africa/Algiers"))
    fare = Decimal(os.getenv("FARE_PER_TICKET", "50.00"))
    currency = os.getenv("FARE_CURRENCY", "DZD")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        wait_for_db(engine)
        init_schema(engine)
        log.info("booking-service %s ready", APP_VERSION)
        yield

    app = FastAPI(title="Smart Transit - Booking service", version=APP_VERSION, lifespan=lifespan)

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        route = getattr(request.scope.get("route"), "path", "unmatched")
        HTTP_REQUESTS.labels(request.method, route, response.status_code).inc()
        HTTP_LATENCY.labels(route).observe(time.perf_counter() - start)
        return response

    @app.post("/bookings", response_model=BookingOut, status_code=201)
    def create_booking(req: BookingRequest) -> BookingOut:
        today = datetime.now(tz).date()
        travel_date = req.travel_date or today
        if travel_date < today:
            raise HTTPException(422, "travel_date cannot be in the past")

        booking_id = str(uuid.uuid4())
        ticket_ids = [str(uuid.uuid4()) for _ in range(req.quantity)]
        # Sign every ticket before touching the DB so a QR-service outage leaves no half-written booking.
        try:
            tokens = {tid: qr.issue_token(tid) for tid in ticket_ids}
        except QRServiceError as exc:
            BOOKING_FAILURES.labels("qr_service").inc()
            log.error("booking %s failed: %s", booking_id, exc)
            raise HTTPException(503, "QR service unavailable, booking not created") from exc

        now = datetime.now(timezone.utc)
        # Payment is simulated: every booking is accepted and marked as paid.
        payment_ref = f"SIM-{uuid.uuid4().hex[:12].upper()}"
        with engine.begin() as conn:
            conn.execute(
                bookings.insert().values(
                    id=booking_id,
                    passenger_name=req.passenger_name.strip(),
                    passenger_email=req.passenger_email,
                    origin=req.origin.strip(),
                    destination=req.destination.strip(),
                    travel_date=travel_date,
                    quantity=req.quantity,
                    amount=fare * req.quantity,
                    currency=currency,
                    payment_status="SIMULATED_PAID",
                    payment_reference=payment_ref,
                    created_at=now,
                )
            )
            conn.execute(
                tickets.insert(),
                [
                    dict(
                        id=tid,
                        booking_id=booking_id,
                        passenger_name=req.passenger_name.strip(),
                        travel_date=travel_date,
                        status="ISSUED",
                        qr_token=tokens[tid],
                        issued_at=now,
                    )
                    for tid in ticket_ids
                ],
            )
        BOOKINGS_CREATED.inc()
        TICKETS_ISSUED.inc(req.quantity)
        log.info("booking %s created: %d ticket(s) %s -> %s on %s", booking_id, req.quantity, req.origin, req.destination, travel_date)
        return get_booking(booking_id)

    @app.get("/bookings", response_model=list[BookingOut])
    def list_bookings(limit: int = Query(20, ge=1, le=100)) -> list[BookingOut]:
        with engine.connect() as conn:
            rows = conn.execute(bookings.select().order_by(bookings.c.created_at.desc()).limit(limit)).all()
            ids = [b.id for b in rows]
            trows = conn.execute(tickets.select().where(tickets.c.booking_id.in_(ids))).all() if ids else []
        by_booking: dict[str, list] = {}
        for t in trows:
            by_booking.setdefault(t.booking_id, []).append(t)
        return [_booking_out(b, by_booking.get(b.id, [])) for b in rows]

    @app.get("/bookings/{booking_id}", response_model=BookingOut)
    def get_booking(booking_id: str) -> BookingOut:
        with engine.connect() as conn:
            b = conn.execute(bookings.select().where(bookings.c.id == booking_id)).first()
            if b is None:
                raise HTTPException(404, "booking not found")
            trows = conn.execute(tickets.select().where(tickets.c.booking_id == booking_id).order_by(tickets.c.id)).all()
        return _booking_out(b, trows)

    @app.get("/tickets/{ticket_id}", response_model=TicketOut)
    def get_ticket(ticket_id: str) -> TicketOut:
        with engine.connect() as conn:
            t = conn.execute(tickets.select().where(tickets.c.id == ticket_id)).first()
        if t is None:
            raise HTTPException(404, "ticket not found")
        return _ticket_out(t)

    @app.get("/tickets/{ticket_id}/qr.png", response_class=Response, responses={200: {"content": {"image/png": {}}}})
    def get_ticket_qr(ticket_id: str, box_size: int = Query(8, ge=1, le=20)) -> Response:
        t = get_ticket(ticket_id)
        try:
            png = qr.render_png(t.qr_token, box_size)
        except QRServiceError as exc:
            raise HTTPException(503, "QR service unavailable") from exc
        return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/health")
    def health() -> dict:
        try:
            with engine.connect() as conn:
                conn.execute(sa.text("SELECT 1"))
            db_ok = True
        except Exception:  # noqa: BLE001 - health must never raise
            db_ok = False
        body = {"status": "ok" if db_ok else "degraded", "service": SERVICE_NAME, "version": APP_VERSION, "database": db_ok}
        if not db_ok:
            raise HTTPException(503, body)
        return body

    @app.get("/version")
    def version() -> dict:
        return {"service": SERVICE_NAME, "version": APP_VERSION}

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
