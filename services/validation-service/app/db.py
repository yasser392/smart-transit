"""Database access for the validation service.

`validations` is owned (created) by this service. `tickets` is owned by the
booking service; it is mirrored here only so the service can mark a ticket as
used with a single atomic UPDATE.
"""

import logging
import time

import sqlalchemy as sa
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool

log = logging.getLogger("validation-service.db")

metadata = sa.MetaData()

tickets = sa.Table(
    "tickets",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("booking_id", sa.String(36), nullable=False),
    sa.Column("passenger_name", sa.String(120), nullable=False),
    sa.Column("travel_date", sa.Date, nullable=False),
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("qr_token", sa.String(200), nullable=False),
    sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("used_at", sa.DateTime(timezone=True)),
    sa.Column("used_gate", sa.String(40)),
)

validations = sa.Table(
    "validations",
    metadata,
    sa.Column("id", sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True),
    sa.Column("ticket_id", sa.String(36), index=True),
    sa.Column("gate_id", sa.String(40), nullable=False),
    sa.Column("result", sa.String(20), nullable=False, index=True),
    sa.Column("detail", sa.String(200)),
    sa.Column("validated_at", sa.DateTime(timezone=True), nullable=False, index=True),
)


def make_engine(url: str) -> sa.Engine:
    if url.startswith("sqlite"):
        return sa.create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    return sa.create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=20)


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
    metadata.create_all(engine, tables=[validations])
