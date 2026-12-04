"""Database schema owned by the booking service (bookings + tickets)."""

import logging
import time

import sqlalchemy as sa
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool

log = logging.getLogger("booking-service.db")

metadata = sa.MetaData()

bookings = sa.Table(
    "bookings",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("passenger_name", sa.String(120), nullable=False),
    sa.Column("passenger_email", sa.String(254)),
    sa.Column("origin", sa.String(80), nullable=False),
    sa.Column("destination", sa.String(80), nullable=False),
    sa.Column("travel_date", sa.Date, nullable=False),
    sa.Column("quantity", sa.Integer, nullable=False),
    sa.Column("amount", sa.Numeric(10, 2), nullable=False),
    sa.Column("currency", sa.String(3), nullable=False),
    sa.Column("payment_status", sa.String(20), nullable=False),
    sa.Column("payment_reference", sa.String(40), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

# Validation service updates `status`, `used_at` and `used_gate` atomically when a
# ticket is scanned; everything else is written once here at booking time.
tickets = sa.Table(
    "tickets",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("booking_id", sa.String(36), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False, index=True),
    sa.Column("passenger_name", sa.String(120), nullable=False),
    sa.Column("travel_date", sa.Date, nullable=False),
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("qr_token", sa.String(200), nullable=False, unique=True),
    sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("used_at", sa.DateTime(timezone=True)),
    sa.Column("used_gate", sa.String(40)),
)


def make_engine(url: str) -> sa.Engine:
    if url.startswith("sqlite"):
        return sa.create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    return sa.create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=10)


def wait_for_db(engine: sa.Engine, attempts: int = 30, delay: float = 1.0) -> None:
    for attempt in range(1, attempts + 1):
        try:
            with engine.connect() as conn:
                conn.execute(sa.text("SELECT 1"))
            return
        except OperationalError as exc:
            log.warning("database not ready (attempt %d/%d): %s", attempt, attempts, exc.__class__.__name__)
            time.sleep(delay)
    raise RuntimeError("database unavailable")


def init_schema(engine: sa.Engine) -> None:
    metadata.create_all(engine)
