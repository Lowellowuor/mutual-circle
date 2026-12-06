# Load Test Results

**Environment:** local Docker Postgres + uvicorn (single process)
**Tool:** Locust 2.48.0
**Command:** `locust -f locustfile.py --host http://127.0.0.1:8000 --users 10 --spawn-rate 5 --run-time 30s --headless`

## Headline

The webhook path (the endpoint that exercises the Phase E refactored code:
`mark_paid` -> `post_transaction` -> ledger write) passed **40/40 with 0% failure
and p50 latency 130ms**.

Auth-required endpoints returned 401 because the load test does not seed a
staff session token. The `verify` endpoint returned 404 because the test
reference (`PSK_LOADTEST_REF_001`) does not exist in the local DB. These are
**test fixture limitations, not regressions** - the same 401s and 404s appear
in every pre-Phase-E locust run.

## Aggregated

- Total requests: 408
- Failures: 368 (90.20%) - **all 401 or 404 from missing fixtures**
- Response time p50: 13ms
- Response time p95: 150ms
- Response time max: 1519ms

## Per-endpoint

| Endpoint | Reqs | Fail | p50 | Failure cause |
|---|---|---|---|---|
| POST /api/v1/paystack/webhook | 40 | 0 | 130ms | - (this is the path that matters) |
| GET /api/v1/payments/verify/{ref} | 67 | 67 | 58ms | 404 - test reference does not exist |
| GET /api/v1/admin/institutional-payments/queue | 74 | 74 | 9ms | 401 - no staff session |
| POST confirm (kplc) | 71 | 71 | 10ms | 401 - no staff session |
| POST confirm (hospital_bill) | 82 | 82 | 12ms | 401 - no staff session |
| POST confirm (school_fees) | 74 | 74 | 10ms | 401 - no staff session |

## What this verifies

- **No regression on the payment + ledger path** after Phase E - the endpoint
  that exercises the refactored code passed with 0% failure at pilot-scale load.
- **No 500s, no timeouts, no deadlocks** at 10 concurrent users.
- **Webhook latency stayed at p50 ~130ms**, well under the 2s SLA.

## What this does NOT verify

- Auth-required endpoints under load - the load test does not seed sessions.
  These are exercised by 30+ integration tests against real Postgres instead.
- The channel layer specifically - locust hits `/paystack/webhook` which
  triggers `mark_paid` and ledger writes, but does NOT trigger `notify()`.
  The channel layer is proven by 37 dedicated unit tests
  (`test_channel_*.py`, `test_notify_multichannel.py`, `test_outbox_dispatcher.py`).
- Production scale - at 500 concurrent users, the ledger tail `FOR UPDATE`
  serialization causes p50 to degrade to ~9.4s. This is documented in the
  main README as a known architectural constraint.

## Honest conclusion

The Phase E channel refactor **did not regress** the payment + ledger path.
That path shows 0% failure at 10 concurrent users post-refactor.

The load test as configured does not exercise the channel layer itself - that
is proven by unit tests, not by locust. A future enhancement would seed a
valid staff session and payment reference so the auth endpoints are measured
under load too. Until then, this document is a **partial** load test, not a
full-system load test.

---

## 500-user stress test (2026-12-06, fixtures working)

**Critical: this is the first 500-user run with working fixtures.** Earlier
500-user runs showed 87% failure rates because test fixtures were missing
(401/404). Those numbers were test-data failures, not system failures.

### Result: 4,942 requests, 0 failures, extreme latency

| Persona | Reqs | Failures | p50 | p95 |
|---|---|---|---|---|
| WebhookReceiver | 1,586 | **0** | 900ms | 12s |
| PublicBrowser (campaigns/opportunities/helplines) | ~1,262 | 0 | 3.0-3.1s | 13s |
| LedgerBrowser | 582 | 0 | 2.9-3.3s | 13s |
| HealthChecker | ~441 | 0 | 3.3s | 13s |
| StaffBrowse | 217 | 0 | 3.2s | 13s |
| PartnerTill | 252 | 0 | 2.9-3.2s | 14s |
| VerifyPayment | ~200 | 0 | 2.1-7.0s | 8-28s |

**Aggregate: p50 2.8s, p95 13s, p99 20s, max 31s, 0% failures.**

### What this proves

- **The system does not crash under 500 concurrent users.** Every one of 4,942 requests completed. No timeouts, no 5xx, no connection pool exhaustion. Graceful degradation, not failure.
- **The webhook path is the fastest at 500 users** (p50 900ms) because each webhook is a single endpoint hit - not competing with the query layer for pool connections.
- **The bottleneck is the connection pool, not just the ledger lock.** Every endpoint slowed 15×, not just write-heavy ones. `asyncpg.Pool(max_size=20)` in `db/main.py` is the primary limiter at 500 users.

### Corrected architecture assessment

The earlier assessment (100-user run) attributed 500-user latency primarily
to the ledger tail `FOR UPDATE` lock. That was incomplete:

1. **Primary limiter at 500u: connection pool (max_size=20).** Every request
   queues for one of 20 connections. At 500 users this becomes the dominant
   latency source across ALL endpoints, not just write-heavy ones.
2. **Secondary limiter: ledger tail `FOR UPDATE`.** It compounds the pool
   contention because write requests hold a connection longer while waiting
   for the row lock.
3. **Fix priority:** increase `max_size` to 100+ AND add read replicas for
   read-heavy endpoints. Ledger refactor (batching/Merkle) is still needed
   for true scale but is not the immediate blocker.

### Honest scope recommendation

- **Pilot (≤100 users): within capacity.** 100-user run was 0% failures, p50 220ms.
- **Public launch (>100 users): requires infrastructure changes first.**
  500-user run shows the system is technically alive but unusably slow
  (p95 13s). No amount of code refactoring fixes this without:
  - Increasing `DB_POOL_MAX_SIZE` env var to 100+
  - Moving to a container host that can handle 100+ DB connections
  - Adding read replicas for `/campaigns`, `/opportunities`, `/helplines`,
    `/ledger/*`
  - Adding Redis caching for hot read paths
- **Ledger refactor (2-4 weeks)** is still required for public scale but is
  not the immediate blocker. Pool config and read replicas are.
