# Problem 24: Custom Business Metrics and SLO Burn-Rate Alerting

This simulated, code-only lab uses a small Flask order service and the Prometheus Python client to measure business transactions. It defines illustrative availability and latency objectives and alerts when the error budget burns too quickly. No real orders, cloud infrastructure, or notification integrations are involved.

**Original problem:** Implement a Python or Node.js service that exposes custom business metrics and includes SLI/SLO burn-rate alerting.

Infrastructure health alone does not tell an operator whether customers can successfully complete orders. Business metrics connect operational response to actual transaction success and latency.

## Architecture

```mermaid
flowchart LR
  T[Synthetic requests] --> A[Flask order service]
  A --> M[Prometheus metrics]
  M --> P[Prometheus scrape every 15 seconds]
  P --> R[SLI and burn-rate recording rules]
  R --> AL[Multi-window alerts]
  AL --> UI[Local Prometheus Alerts UI]
```

The project lives in `prometheus-business-metrics-slo/`: `app.py` contains the service; `prometheus/` contains the scrape configuration, recording rules, alerts and synthetic rule tests; `examples/` has an order and bounded traffic generator; `tests/` has Flask tests. Docker Compose is optional. The root `.github/workflows/ci.yml` validates the project without deploying anything.

## Application and metrics

`GET /health` returns a health response. `POST /orders` accepts a synthetic `order_id` and positive finite `amount`; invalid inputs return 400 and are excluded from the SLI. Valid attempts return 200 on success or 500 on a simulated failure. `GET /metrics` exposes Prometheus text format.

| Metric | Type | Meaning |
| --- | --- | --- |
| `orders_processed_total{status}` | Counter | Completed valid order attempts by `success` or `failure` |
| `order_processing_duration_seconds{status}` | Histogram | Duration measured with a monotonic clock for each completed valid attempt |

Both labels are initialized to zero before traffic. The histogram includes 0.05, 0.1, 0.25, **0.5**, 1, 2.5 and 5 second buckets plus `+Inf`. Order identifiers and amounts are never metric labels. A single Gunicorn worker avoids multi-process metrics aggregation; its threads share the in-process registry.

Simulation is disabled unless `ENABLE_SIMULATION=true`. When enabled, the request field `simulate` accepts `failure` or `slow`; slow sleeps 0.7 seconds. Unknown or disabled modes return 400 without recording an order attempt. Do not use this service for real orders.

## SLI, SLO and error budget

These targets are examples, not agreements with a customer:

| Objective | Good events / total valid attempts | Target | 30-day error budget |
| --- | --- | --- | --- |
| Availability | Successful attempts / all valid attempts | 99.9% | 0.1% |
| Latency | Successful attempts at or below 500 ms / all valid attempts | 99% | 1% |

Failed orders count as bad for both objectives; successful orders over 500 ms also count as bad for latency. The 30-day remaining budget is `max(0, 1 - observed_bad_ratio / allowed_bad_ratio)`. It reports a fraction between 0 and 1 when the underlying data is consistent. Accurate rolling 30-day reporting requires at least 30 days of retained, continuously scraped history. Before then, `increase` uses available samples and the result is **not** a complete 30-day SLO.

For any analysis window, `burn rate = observed bad-event ratio / allowed bad-event ratio`. A burn rate of 1 consumes budget at the sustainable rate; 14.4 consumes it 14.4 times faster. Recording rules calculate success, error and burn for 5m, 30m, 1h and 6h. They also calculate the rolling 30-day SLI and remaining budget. No-traffic windows return no ratio rather than dividing by zero or reporting healthy.

## Alerts

| Alert | Both windows must exceed | Severity |
| --- | --- | --- |
| AvailabilityFastBurn | 14.4 over 1h and 5m | critical |
| AvailabilitySlowBurn | 6 over 6h and 30m | warning |
| LatencyFastBurn | 14.4 over 1h and 5m | critical |
| LatencySlowBurn | 6 over 6h and 30m | warning |

Each alert also requires at least 10 valid attempts in its short window. This basic guard reduces low-volume noise; tune it to the service. Alerts contain investigation guidance and make no changes to infrastructure. Prometheus exposes them in its UI; there is no Alertmanager or notification configuration in this lab. A small sample of traffic will not necessarily trigger a multi-window alert immediately. Prometheus `rate` and `increase` use available samples, so a newly started server does not establish full long-window history immediately; treat early long-window results with care.

## Run locally on Windows

From `coding-clinic\prometheus-business-metrics-slo`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m ruff check .
python -m pytest -v
```

Run the service without containers using `python app.py`, or use Docker Compose:

```powershell
docker compose config --quiet
docker compose up --build -d
```

The app is at http://localhost:8000/health, metrics at http://localhost:8000/metrics, Prometheus at http://localhost:9090 and alerts at http://localhost:9090/alerts. Ports are bound to localhost. Prometheus uses a named volume and 31-day retention; actual retention also depends on disk capacity.

Example synthetic order:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/orders -ContentType 'application/json' -Body (Get-Content examples/order.json -Raw)
python examples/generate_traffic.py --scenario normal --count 100
```

To test errors or slow orders with Compose, set `$env:ENABLE_SIMULATION = "true"` **before** starting the services, then run:

```powershell
python examples/generate_traffic.py --scenario errors --count 100
python examples/generate_traffic.py --scenario slow --count 100
```

The generator permits only localhost HTTP targets, refuses redirects, and limits requests to 1–1000. The slow scenario takes at least 0.7 seconds per request. Example Prometheus queries:

```promql
slo:availability:success_ratio_rate5m
slo:latency:burn_rate1h
slo:availability:error_budget_remaining_30d
```

Stop the local services with `docker compose down`. Adding `--volumes` deletes the named volume and all stored Prometheus history.

## Validation and CI

Install Prometheus **promtool 3.3.0** and run the same commands used by CI:

```powershell
promtool check config prometheus/prometheus.yml
promtool check rules prometheus/slo-rules.yml prometheus/alert-rules.yml
promtool test rules prometheus/rules.test.yml
```

The synthetic rule tests cover healthy traffic, fast and slow burns for both objectives, a short-only spike, no traffic, low volume and recording-rule calculations. Flask tests use isolated registries and mocked time for the slow case. The GitHub Actions workflow runs Ruff, Pytest, promtool checks and rule tests, and `docker compose config --quiet`; it uses read-only repository permissions and does not start containers or send notifications.

## Security, idempotency and limitations

Metrics do not contain customer information or unbounded IDs. Restrict the metrics endpoint in a real deployment; localhost bindings are for this lab. The container runs as a non-root user, simulation is off by default, dependencies and image versions are pinned, and no credentials are required.

Health and metrics reads do not create orders. Configuration checks do not modify infrastructure; Compose manages its local services declaratively. Counters reset when the process restarts; PromQL `rate` and `increase` account for observed resets, but gaps and missing history still matter. Repeated POSTs are separate attempts: the service has no database, transaction deduplication or exactly-once order processing. The Flask development server is for local exploration only, and the single-worker Compose service is a teaching setup, not a highly available production deployment.
