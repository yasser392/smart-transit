"""End-to-end smoke test against a running stack (stdlib only, so it runs in any
python image). Used by Jenkins after each deploy and handy locally:

    python scripts/smoke_test.py                      # BASE_URL defaults to http://localhost:8080
    BASE_URL=http://gateway EXPECT_VERSION=1.0.7 python scripts/smoke_test.py
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = os.getenv("BASE_URL", "http://localhost:8080").rstrip("/")
EXPECT_VERSION = os.getenv("EXPECT_VERSION")
CONCURRENT_SCANS = int(os.getenv("CONCURRENT_SCANS", "20"))


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers.get_content_type() == "application/json" else raw)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        sys.exit(1)


def wait_until_up(timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if all(call("GET", p)[0] == 200 for p in ("/api/booking/health", "/api/validation/health")):
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(2)
    check(False, f"services healthy at {BASE} within {timeout}s")


def main():
    print(f"Smoke test against {BASE}")
    wait_until_up()

    for svc in ("booking", "validation", "qr"):
        status, body = call("GET", f"/api/{svc}/version")
        check(status == 200, f"{svc}-service version {body.get('version')}")
        if EXPECT_VERSION:
            check(body.get("version") == EXPECT_VERSION, f"{svc}-service runs expected version {EXPECT_VERSION}")

    status, booking = call("POST", "/api/booking/bookings",
                           {"passenger_name": "Smoke Test", "origin": "Depot A", "destination": "Depot B", "quantity": 2})
    check(status == 201, f"booking created ({status})")
    t1, t2 = booking["tickets"]
    check(t1["qr_token"] != t2["qr_token"], "each ticket has a unique QR token")

    status, png = call("GET", "/api/booking" + t1["qr_image_path"])
    check(status == 200 and png[:4] == b"\x89PNG", "QR image rendered")

    status, v = call("POST", "/api/validation/validate", {"qr_data": t1["qr_token"], "gate_id": "SMOKE"})
    check(status == 200 and v["result"] == "ACCEPTED", f"first scan accepted ({v.get('result')})")
    status, v = call("POST", "/api/validation/validate", {"qr_data": t1["qr_token"], "gate_id": "SMOKE"})
    check(status == 409 and v["result"] == "ALREADY_USED", f"second scan rejected ({v.get('result')})")

    forged = t2["qr_token"][:-4] + "AAAA"
    status, v = call("POST", "/api/validation/validate", {"qr_data": forged, "gate_id": "SMOKE"})
    check(status == 403 and v["result"] == "INVALID_QR", f"tampered QR rejected ({v.get('result')})")

    # Race: many gates scan the same fresh ticket at once; exactly one may win.
    with ThreadPoolExecutor(CONCURRENT_SCANS) as pool:
        results = list(pool.map(
            lambda i: call("POST", "/api/validation/validate", {"qr_data": t2["qr_token"], "gate_id": f"SMOKE-{i}"})[1]["result"],
            range(CONCURRENT_SCANS)))
    check(results.count("ACCEPTED") == 1, f"{CONCURRENT_SCANS} concurrent scans -> exactly 1 accepted "
                                          f"({results.count('ACCEPTED')} accepted, {results.count('ALREADY_USED')} already used)")

    status, ticket = call("GET", f"/api/booking/tickets/{t2['ticket_id']}")
    check(ticket["status"] == "USED", f"ticket stored as USED at {ticket['used_gate']}")
    status, history = call("GET", f"/api/validation/validations?ticket_id={t2['ticket_id']}&limit=100")
    check(len(history) == CONCURRENT_SCANS, f"all {CONCURRENT_SCANS} attempts recorded")
    status, stats = call("GET", "/api/validation/stats")
    check(status == 200 and stats["total"] > 0, f"stats: {stats['total']} validations stored")
    print("Smoke test passed")


if __name__ == "__main__":
    main()
