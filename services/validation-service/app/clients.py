"""Clients for the QR service (token verification) and Redis (used-ticket cache)."""

import json
import logging
from dataclasses import dataclass

import httpx
import redis

log = logging.getLogger("validation-service.clients")


class QRServiceError(Exception):
    pass


@dataclass
class Verification:
    valid: bool
    ticket_id: str | None
    reason: str | None


class QRVerifier:
    def __init__(self, base_url: str, timeout: float = 3.0):
        self._http = httpx.Client(base_url=base_url, timeout=timeout, transport=httpx.HTTPTransport(retries=2))

    def verify(self, token: str) -> Verification:
        try:
            r = self._http.post("/qr/verify", json={"token": token})
            r.raise_for_status()
            body = r.json()
            return Verification(bool(body["valid"]), body.get("ticket_id"), body.get("reason"))
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise QRServiceError(str(exc)) from exc


class UsedTicketCache:
    """Remembers tickets that were already accepted so repeated scans of a used
    ticket are rejected without a database write lock. Postgres stays the source
    of truth: if Redis is missing or down, every call degrades to a no-op."""

    TTL_SECONDS = 7 * 24 * 3600

    def __init__(self, url: str | None):
        self._r = redis.Redis.from_url(url, socket_timeout=0.3, socket_connect_timeout=0.3) if url else None

    @staticmethod
    def _key(ticket_id: str) -> str:
        return f"transit:ticket-used:{ticket_id}"

    def get(self, ticket_id: str) -> dict | None:
        if self._r is None:
            return None
        try:
            raw = self._r.get(self._key(ticket_id))
            return json.loads(raw) if raw else None
        except (redis.RedisError, ValueError) as exc:
            log.warning("redis get failed: %s", exc)
            return None

    def mark_used(self, ticket_id: str, used_at: str, gate_id: str) -> None:
        if self._r is None:
            return
        try:
            self._r.set(self._key(ticket_id), json.dumps({"used_at": used_at, "gate_id": gate_id}), ex=self.TTL_SECONDS)
        except redis.RedisError as exc:
            log.warning("redis set failed: %s", exc)

    def ping(self) -> bool | None:
        if self._r is None:
            return None
        try:
            return bool(self._r.ping())
        except redis.RedisError:
            return False
