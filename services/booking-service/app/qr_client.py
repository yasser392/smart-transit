"""HTTP client for the QR service."""

import httpx


class QRServiceError(Exception):
    pass


class QRClient:
    def __init__(self, base_url: str, timeout: float = 5.0):
        transport = httpx.HTTPTransport(retries=2)  # retries connection errors only
        self._http = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)

    def issue_token(self, ticket_id: str) -> str:
        try:
            r = self._http.post("/qr/tokens", json={"ticket_id": ticket_id})
            r.raise_for_status()
            return r.json()["token"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise QRServiceError(f"could not issue token: {exc}") from exc

    def render_png(self, data: str, box_size: int = 8) -> bytes:
        try:
            r = self._http.post("/qr/render", json={"data": data, "box_size": box_size})
            r.raise_for_status()
            return r.content
        except httpx.HTTPError as exc:
            raise QRServiceError(f"could not render QR: {exc}") from exc

    def ping(self) -> bool:
        try:
            return self._http.get("/health", timeout=2.0).status_code == 200
        except httpx.HTTPError:
            return False
