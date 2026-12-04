# Smart Transit & QR Ticketing System

A simplified public-transport ticketing platform. It books passengers (payment is simulated), issues a unique signed QR code per ticket, validates tickets at gates through a REST API, and refuses any ticket that has already been used. Everything runs as independent containers, deploys through Jenkins, and is monitored with Prometheus and Grafana.

## Architecture

```
                         ┌───────────────────────── docker network "transit_default" ─────────────────────────┐
 browser / gate ──:8080──► gateway (nginx)                                                                   │
                         │   /                → web UI (React + TypeScript)                                   │
                         │   /api/booking/*   → booking-service ──HTTP──► qr-service  (signs tokens, renders  │
                         │   /api/validation/*→ validation-service ─HTTP─►            PNG, verifies tokens)  │
                         │                        │        │                                                 │
                         │                        ▼        ▼                                                 │
                         │                    PostgreSQL   Redis (cache of used tickets, optional)           │
                         │                                                                                   │
                         │   Prometheus :9090 ── scrapes /metrics of the 3 services ──► Grafana :3000         │
                         └───────────────────────────────────────────────────────────────────────────────────┘
 Jenkins :8088 (separate compose project) ── docker.sock ──► builds, tests and redeploys the stack above
```

| Component | Technology | Role |
|---|---|---|
| `booking-service` | Python / FastAPI | Creates bookings with simulated payment and one ticket per traveller. Owns the `bookings` and `tickets` tables. |
| `qr-service` | Python / FastAPI + `qrcode` | The QR generator and the only holder of the signing secret. Issues HMAC-SHA256 tokens `TT1.<ticket-id>.<signature>`, renders them as PNG QR codes, and verifies scanned tokens. |
| `validation-service` | Python / FastAPI | The gate API. Verifies the token, burns the ticket atomically, logs every attempt in `validations`, and exports Prometheus metrics. |
| PostgreSQL 16 | Database | Persistent storage in the `pgdata` volume. |
| Redis 7 | Cache (optional) | Remembers burned tickets so repeat scans are rejected quickly. If Redis is down, the service falls back to Postgres. |
| nginx + React/TypeScript | Gateway and web UI | Single entry point. Serves the compiled React app and routes `/api/*` to the services. Upstreams are re-resolved through Docker DNS, so redeploys don't break it. |
| Prometheus + Grafana | Monitoring | Validation counts by result and gate, latency, bookings, and service health. |
| Jenkins | CI/CD | Runs test → build → deploy → smoke test on every commit. |

### How "one use only" is guaranteed
1. The **QR token is signed** by `qr-service`. A forged or edited QR is rejected (`INVALID_QR`) before the database is touched.
2. The ticket is burned with a **single atomic statement**:
   `UPDATE tickets SET status='USED' … WHERE id=:id AND status='ISSUED' AND travel_date=:today RETURNING …`
   When gates scan the same ticket at the same moment, Postgres row locking lets exactly one of them win. The smoke test fires 20 simultaneous scans and checks that exactly 1 is accepted.
3. **Every attempt is recorded** in `validations`, whether the result is `ACCEPTED`, `ALREADY_USED`, `INVALID_QR`, `UNKNOWN_TICKET`, `EXPIRED` or `NOT_YET_VALID`. That gives durable statistics and an audit trail.

## Quick start

Requirements: Docker with Compose v2.

```bash
docker compose up -d --build --wait
```

| URL | What |
|---|---|
| http://localhost:8080 | Web UI: book a trip, get QR ticket stubs, validate them at a gate reader, watch gate activity |
| http://localhost:8080/api/booking/docs | Booking API (Swagger) |
| http://localhost:8080/api/validation/docs | Validation API (Swagger) |
| http://localhost:3000 | Grafana dashboard "Smart Transit – Ticket validations" (anonymous view; admin/admin) |
| http://localhost:9090 | Prometheus |

To change defaults (DB password, signing secret, fare, ports), copy `.env.example` to `.env`.

Run the end-to-end check:

```bash
python3 scripts/smoke_test.py
```

## API examples

```bash
# 1. Book (payment simulated); travel_date defaults to today
curl -s -X POST localhost:8080/api/booking/bookings -H 'Content-Type: application/json' \
  -d '{"passenger_name":"Amina Benali","origin":"Sidi Bel Abbes","destination":"Oran","quantity":1}'
# -> { "booking_id": "...", "payment": {"status":"SIMULATED_PAID", ...},
#      "tickets": [{ "ticket_id":"...", "qr_token":"TT1.<id>.<sig>", "qr_image_path":"/tickets/<id>/qr.png" }] }

# 2. QR image
curl -s localhost:8080/api/booking/tickets/<ticket_id>/qr.png -o ticket.png

# 3. Validate at a gate (qr_data = text decoded from the QR)
curl -s -X POST localhost:8080/api/validation/validate -H 'Content-Type: application/json' \
  -d '{"qr_data":"TT1.<id>.<sig>","gate_id":"GATE-1"}'
# 200 ACCEPTED   -> second time: 409 ALREADY_USED (with first_used_at / first_used_gate)
# 403 INVALID_QR | EXPIRED | NOT_YET_VALID      404 UNKNOWN_TICKET

# 4. History and durable statistics
curl -s 'localhost:8080/api/validation/validations?limit=10'
curl -s localhost:8080/api/validation/stats
```

Other endpoints: `GET /api/booking/bookings`, `GET /api/booking/bookings/{id}`, `GET /api/booking/tickets/{id}`. Every service also exposes `/health`, `/version` and `/metrics`.

## Monitoring

`validation-service` exports:
- `ticket_validations_total{result, gate}`: the number of ticket validations (the main DevOps metric)
- `ticket_validation_duration_seconds`: a latency histogram
- `ticket_validation_cache_hits_total`: repeat scans rejected from Redis

`booking-service` exports `bookings_created_total` and `tickets_issued_total`. All services export `http_requests_total{method,route,status}`.

The provisioned Grafana dashboard shows:
- validations in the selected range (total, accepted, rejected)
- validations per minute by result and by gate
- validations by result
- p50/p95 latency
- bookings and tickets issued
- service up/down
- HTTP traffic and 5xx errors

Example PromQL:
```
sum by (result) (increase(ticket_validations_total[1h]))
```
Prometheus counters restart from zero when a container is redeployed, and `increase()` handles that. For all-time totals that survive restarts, use `GET /api/validation/stats`, which comes from Postgres.

## CI/CD with Jenkins

Jenkins runs in its own container with the Docker CLI. It drives the host Docker daemon through the mounted socket and is configured entirely as code (`jenkins/casc.yaml`), so there is no setup wizard. The `smart-transit` pipeline job is created automatically. It polls the project's git repository every minute and runs the `Jenkinsfile`:

| Stage | What it does |
|---|---|
| Prepare | Version = `VERSION` file + build number (e.g. `1.1.7`) |
| Unit tests | `docker build --target test` for each service, in parallel (pytest runs inside the image build) |
| Build images | `docker compose build`, tagging images `transit/<service>:<build#>` |
| Deploy | `docker compose up -d --wait` on the same `transit` project. Only changed containers are recreated, and the Postgres/Redis volumes are kept. |
| Smoke test | `scripts/smoke_test.py` inside the stack network. It checks every service reports the new version, then runs book → validate → reuse → forged → 20 concurrent scans. |

### Setup

The pipeline builds the git repository at the project root, so the project has to be a git repo with a `main` branch:

```bash
git init -b main && git add -A && git commit -m "Smart Transit initial version"
```

```bash
cp -n jenkins/.env.example jenkins/.env   # -n: keeps an existing jenkins/.env; set JENKINS_ADMIN_PASSWORD
```

```bash
docker compose -f jenkins/docker-compose.yml up -d --build
```

Open http://localhost:8088 and log in with the credentials from `jenkins/.env`. The first build starts within a minute, or press **Build Now**.

> If Jenkins was started before the folder was a git repository, its first build fails at checkout. After that, polling always reports "No changes", because Jenkins only polls repositories a previous build checked out. Press **Build Now** once and polling works from then on.

### Demonstrating an update
1. Change something visible. For example, bump `VERSION` from `1.0` to `1.1`, or change a message in `services/validation-service/app/main.py`.
2. Commit it: `git commit -am "Release 1.1"`
3. Within about a minute Jenkins starts a build marked "Started by an SCM change". It runs the tests, rebuilds, redeploys and smoke-tests.
4. The version chips in the header of http://localhost:8080 change to `1.1.<build#>`, and `curl localhost:8080/api/booking/version` shows the same.
5. Earlier bookings and validations are still there, because the database volume is untouched.

A failing unit test stops the pipeline before deployment, so the running version stays live.

> Secrets for Jenkins deploys: the pipeline deploys from its own checkout, and `.env` is not committed. If you change `TICKET_SIGNING_SECRET` or `POSTGRES_PASSWORD`, set the same values as environment variables on the Jenkins container (`jenkins/docker-compose.yml`) or as Jenkins credentials. Otherwise a deploy falls back to the defaults, and a different signing secret invalidates every existing ticket.

## Web UI

The UI lives in `gateway/web` and is written in React with TypeScript (Vite). The gateway image builds it in a Node stage, where `npm run build` typechecks before bundling, and then serves the output with nginx. A type error therefore fails the Jenkins "Build images" stage before anything is deployed.

| Part | File |
|---|---|
| Typed client for every API call | `src/lib/api.ts` |
| Route form: stops, swap, travel day, travellers, simulated payment | `src/components/RoutePlanner.tsx` |
| Ticket stub: QR, fare, reference; stamped "Used" after a scan | `src/components/TicketStub.tsx` |
| Gate reader: signal light per verdict, gate picker, camera and picture scanning where the browser supports `BarcodeDetector` | `src/components/GateReader.tsx` |
| Today's gate activity as a sentence, a one-hour timeline and the latest scans (polls `/stats` and `/validations`) | `src/components/GateActivity.tsx` |
| Service versions and health in the header | `src/components/StatusStrip.tsx` |

The design uses station-signage vernacular: the Overpass typeface (bundled, so no external font requests), ultramarine line colour on platform grey, and green/amber/red signals that are used only for verdicts.

Local development with hot reload, against the running stack:

```bash
cd gateway/web && npm install && npm run dev   # http://localhost:5173, /api proxied to :8080
```

The price shown before paying uses `FARE_PER_TICKET` in `src/lib/format.ts`. If you change the fare in `docker-compose.yml`, change it there too. Tickets always show the amount actually charged.

## Tests

The unit tests (27 in total) run in Docker, with no local Python setup needed:
```bash
docker build --target test services/booking-service
docker build --target test services/qr-service
docker build --target test services/validation-service
```
They cover:
- token signing and tampering
- booking validation rules
- rollback when the QR service is down
- single use enforced through the database even with an empty cache
- expiry and not-yet-valid dates
- validation logging
- metrics

## Project layout

```
services/
  booking-service/     app/ (main.py, db.py, qr_client.py), tests/, Dockerfile (base → test → runtime)
  qr-service/          app/main.py, tests/, Dockerfile
  validation-service/  app/ (main.py, db.py, clients.py), tests/, Dockerfile
gateway/               nginx.conf, Dockerfile (builds the UI, then serves it with nginx)
  web/                 React + TypeScript UI (Vite): src/components/*.tsx, src/lib/api.ts (typed API client)
monitoring/            prometheus/prometheus.yml, grafana/ (provisioned datasource + dashboard)
jenkins/               Dockerfile, plugins.txt, casc.yaml, docker-compose.yml
scripts/smoke_test.py  end-to-end test (used by Jenkins)
docker-compose.yml     the application stack
Jenkinsfile            CI/CD pipeline
VERSION                major.minor; Jenkins appends the build number
```

## Notes and simplifications
- Payment is simulated: every booking is stored as `SIMULATED_PAID` with a `SIM-…` reference.
- A ticket is valid on its travel date only, in the `TRANSIT_TIMEZONE` time zone (default `Africa/Algiers`).
- Services share one Postgres database, but each service creates only its own tables. Validation writes to `tickets` only through the single atomic burn statement.
- Configuration is baked into images rather than bind-mounted, so the same compose file works from a laptop and from inside the Jenkins container.
- Jenkins runs as root with the Docker socket mounted. That's fine for a demo but not a production setup.

## Useful commands
```bash
docker compose ps
```
```bash
docker compose logs -f validation-service
```
```bash
docker compose down        # stop (data kept)
```
```bash
docker compose down -v     # stop and delete all data
```
