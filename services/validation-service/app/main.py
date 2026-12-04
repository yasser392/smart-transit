"""Validation service: checks a scanned QR token, burns the ticket exactly once
and records every attempt. Exposes Prometheus metrics for validation counts."""

import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

from .clients import QRServiceError, QRVerifier, UsedTicketCache
from .db import init_schema, make_engine, tickets, validations, wait_for_db

APP_VERSION = os.getenv("APP_VERSION", "dev")
SERVICE_NAME = "validation-service"

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger(SERVICE_NAME)

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["route"])
VALIDATIONS = Counter("ticket_validations_total", "Ticket validation attempts by outcome", ["result", "gate"])
VALIDATION_LATENCY = Histogram(
    "ticket_validation_duration_seconds", "End-to-end validation time", buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5)
)
CACHE_HITS = Counter("ticket_validation_cache_hits_total", "Repeat scans rejected from the Redis cache")

# result -> HTTP status returned to the gate
RESULT_STATUS = {
    "ACCEPTED": 200,
    "ALREADY_USED": 409,
    "INVALID_QR": 403,
    "EXPIRED": 403,
    "NOT_YET_VALID": 403,
    "UNKNOWN_TICKET": 404,
}
# Pre-create the series for the default gate so Grafana's increase() sees the first scan.
for _result in [*RESULT_STATUS, "ERROR"]:
    VALIDATIONS.labels(_result, "GATE-1")

MESSAGES = {
    "ACCEPTED": "Ticket valid - gate open",
    "ALREADY_USED": "Ticket has already been used",
    "INVALID_QR": "QR code is not a genuine ticket",
    "EXPIRED": "Ticket travel date has passed",
    "NOT_YET_VALID": "Ticket is for a later travel date",
    "UNKNOWN_TICKET": "No such ticket",
}


class ValidateRequest(BaseModel):
    qr_data: str = Field(min_length=1, max_length=512, description="Raw text decoded from the QR code")
    gate_id: str = Field(default="GATE-1", min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")


class ValidateResponse(BaseModel):
    result: str
    valid: bool
    message: str
    ticket_id: str | None = None
    passenger_name: str | None = None
    travel_date: date | None = None
    gate_id: str
    validated_at: datetime
    first_used_at: datetime | None = None
    first_used_gate: str | None = None


def create_app(
    engine: sa.Engine | None = None,
    verifier: QRVerifier | None = None,
    cache: UsedTicketCache | None = None,
) -> FastAPI:
    engine = engine or make_engine(os.getenv("DATABASE_URL", "sqlite:///./validation.db"))
    verifier = verifier or QRVerifier(os.getenv("QR_SERVICE_URL", "http://qr-service:8000"))
    cache = cache if cache is not None else UsedTicketCache(os.getenv("REDIS_URL"))
    tz = ZoneInfo(os.getenv("TRANSIT_TIMEZONE", "Africa/Algiers"))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        wait_for_db(engine)
        init_schema(engine)
        log.info("validation-service %s ready (redis cache: %s)", APP_VERSION, cache.ping())
        yield

    app = FastAPI(title="Smart Transit - Validation service", version=APP_VERSION, lifespan=lifespan)

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        route = getattr(request.scope.get("route"), "path", "unmatched")
        HTTP_REQUESTS.labels(request.method, route, response.status_code).inc()
        HTTP_LATENCY.labels(route).observe(time.perf_counter() - start)
        return response

    def _record(conn, ticket_id, gate_id, result, now, detail=None) -> None:
        conn.execute(
            validations.insert().values(
                ticket_id=ticket_id, gate_id=gate_id, result=result, detail=detail, validated_at=now
            )
        )

    @app.post(
        "/validate",
        response_model=ValidateResponse,
        responses={s: {"model": ValidateResponse} for s in (403, 404, 409)},
    )
    def validate(req: ValidateRequest):
        started = time.perf_counter()
        now = datetime.now(timezone.utc)
        today = datetime.now(tz).date()
        gate = req.gate_id
        resp = dict(gate_id=gate, validated_at=now)

        try:
            v = verifier.verify(req.qr_data)
        except QRServiceError as exc:
            VALIDATIONS.labels("ERROR", gate).inc()
            log.error("qr-service unreachable: %s", exc)
            raise HTTPException(503, "QR verification unavailable, try again") from exc

        if not v.valid:
            result = "INVALID_QR"
            with engine.begin() as conn:
                _record(conn, None, gate, result, now, detail=v.reason)
        else:
            tid = v.ticket_id
            resp["ticket_id"] = tid
            cached = cache.get(tid)
            if cached:
                # Fast path: Redis already knows this ticket was burned.
                CACHE_HITS.inc()
                result = "ALREADY_USED"
                resp.update(first_used_at=cached.get("used_at"), first_used_gate=cached.get("gate_id"))
                with engine.begin() as conn:
                    _record(conn, tid, gate, result, now, detail="cache")
            else:
                with engine.begin() as conn:
                    # Atomic check-and-set: only one concurrent scan can flip ISSUED -> USED.
                    burned = conn.execute(
                        tickets.update()
                        .where(tickets.c.id == tid, tickets.c.status == "ISSUED", tickets.c.travel_date == today)
                        .values(status="USED", used_at=now, used_gate=gate)
                        .returning(tickets.c.passenger_name, tickets.c.travel_date)
                    ).first()
                    if burned:
                        result = "ACCEPTED"
                        resp.update(passenger_name=burned.passenger_name, travel_date=burned.travel_date)
                    else:
                        t = conn.execute(
                            sa.select(
                                tickets.c.status, tickets.c.travel_date, tickets.c.passenger_name,
                                tickets.c.used_at, tickets.c.used_gate,
                            ).where(tickets.c.id == tid)
                        ).first()
                        if t is None:
                            result = "UNKNOWN_TICKET"
                        else:
                            resp.update(passenger_name=t.passenger_name, travel_date=t.travel_date)
                            if t.status == "USED":
                                result = "ALREADY_USED"
                                resp.update(first_used_at=t.used_at, first_used_gate=t.used_gate)
                            elif t.travel_date < today:
                                result = "EXPIRED"
                            else:
                                result = "NOT_YET_VALID"
                    _record(conn, tid, gate, result, now)
                if result == "ACCEPTED":
                    cache.mark_used(tid, now.isoformat(), gate)
                elif result == "ALREADY_USED" and t.used_at is not None:
                    cache.mark_used(tid, t.used_at.isoformat(), t.used_gate or "")

        VALIDATIONS.labels(result, gate).inc()
        VALIDATION_LATENCY.observe(time.perf_counter() - started)
        log.info("validation gate=%s ticket=%s result=%s", gate, resp.get("ticket_id"), result)
        body = ValidateResponse(result=result, valid=result == "ACCEPTED", message=MESSAGES[result], **resp)
        return JSONResponse(body.model_dump(mode="json"), status_code=RESULT_STATUS[result])

    @app.get("/validations")
    def list_validations(limit: int = Query(20, ge=1, le=200), ticket_id: str | None = None) -> list[dict]:
        q = validations.select().order_by(validations.c.id.desc()).limit(limit)
        if ticket_id:
            q = q.where(validations.c.ticket_id == ticket_id)
        with engine.connect() as conn:
            return [dict(r._mapping) for r in conn.execute(q)]

    @app.get("/stats")
    def stats() -> dict:
        """Durable counts from Postgres (Prometheus counters reset on restart; these don't)."""
        start_of_day = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
        with engine.connect() as conn:
            by_result = dict(
                conn.execute(sa.select(validations.c.result, sa.func.count()).group_by(validations.c.result)).all()
            )
            today = dict(
                conn.execute(
                    sa.select(validations.c.result, sa.func.count())
                    .where(validations.c.validated_at >= start_of_day)
                    .group_by(validations.c.result)
                ).all()
            )
        return {
            "total": sum(by_result.values()),
            "by_result": by_result,
            "today_total": sum(today.values()),
            "today_by_result": today,
        }

    @app.get("/health")
    def health() -> dict:
        try:
            with engine.connect() as conn:
                conn.execute(sa.text("SELECT 1"))
            db_ok = True
        except Exception:  # noqa: BLE001
            db_ok = False
        body = {"status": "ok" if db_ok else "degraded", "service": SERVICE_NAME, "version": APP_VERSION,
                "database": db_ok, "redis": cache.ping()}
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
