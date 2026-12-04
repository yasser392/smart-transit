"""QR service: the single authority that signs ticket tokens, renders them as
QR codes and verifies tokens presented at a gate.

The signing secret lives only in this service. Booking asks it to issue a token
for a new ticket; validation asks it whether a scanned token is genuine.
"""

import base64
import hashlib
import hmac
import io
import logging
import os
import time

import qrcode
from fastapi import FastAPI, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

APP_VERSION = os.getenv("APP_VERSION", "dev")
SERVICE_NAME = "qr-service"
TOKEN_PREFIX = "TT1"

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger(SERVICE_NAME)

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["route"])
TOKENS_ISSUED = Counter("qr_tokens_issued_total", "Ticket tokens signed")
QR_RENDERED = Counter("qr_images_rendered_total", "QR images rendered")
VERIFICATIONS = Counter("qr_token_verifications_total", "Token verifications", ["valid"])


class TokenRequest(BaseModel):
    ticket_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


class TokenResponse(BaseModel):
    ticket_id: str
    token: str


class RenderRequest(BaseModel):
    data: str = Field(min_length=1, max_length=512)
    box_size: int = Field(default=8, ge=1, le=20)


class VerifyRequest(BaseModel):
    token: str = Field(max_length=512)


class VerifyResponse(BaseModel):
    valid: bool
    ticket_id: str | None = None
    reason: str | None = None


def _secret() -> bytes:
    return os.getenv("TICKET_SIGNING_SECRET", "dev-only-change-me").encode()


def _signature(ticket_id: str) -> str:
    mac = hmac.new(_secret(), f"{TOKEN_PREFIX}.{ticket_id}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def sign_ticket(ticket_id: str) -> str:
    return f"{TOKEN_PREFIX}.{ticket_id}.{_signature(ticket_id)}"


def verify_token(token: str) -> VerifyResponse:
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX or not parts[1]:
        return VerifyResponse(valid=False, reason="malformed")
    _, ticket_id, sig = parts
    if not hmac.compare_digest(sig, _signature(ticket_id)):
        return VerifyResponse(valid=False, reason="bad_signature")
    return VerifyResponse(valid=True, ticket_id=ticket_id)


def render_png(data: str, box_size: int = 8) -> bytes:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=box_size, border=4)
    qr.add_data(data)
    qr.make(fit=True)
    buf = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
    return buf.getvalue()


app = FastAPI(title="Smart Transit - QR service", version=APP_VERSION)


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    route = getattr(request.scope.get("route"), "path", "unmatched")
    HTTP_REQUESTS.labels(request.method, route, response.status_code).inc()
    HTTP_LATENCY.labels(route).observe(time.perf_counter() - start)
    return response


@app.post("/qr/tokens", response_model=TokenResponse, status_code=201)
def issue_token(req: TokenRequest) -> TokenResponse:
    TOKENS_ISSUED.inc()
    return TokenResponse(ticket_id=req.ticket_id, token=sign_ticket(req.ticket_id))


@app.post("/qr/render", response_class=Response, responses={200: {"content": {"image/png": {}}}})
def render(req: RenderRequest) -> Response:
    QR_RENDERED.inc()
    return Response(render_png(req.data, req.box_size), media_type="image/png")


@app.post("/qr/verify", response_model=VerifyResponse)
def verify(req: VerifyRequest) -> VerifyResponse:
    result = verify_token(req.token)
    VERIFICATIONS.labels(str(result.valid).lower()).inc()
    return result


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": SERVICE_NAME, "version": APP_VERSION}


@app.get("/version")
def version() -> dict:
    return {"service": SERVICE_NAME, "version": APP_VERSION}


@app.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
