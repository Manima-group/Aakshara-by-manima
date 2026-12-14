# Load test summary (V4-35)

Environment: a single shared 4-vCPU sandbox running the whole Compose stack (api with 3 uvicorn workers, Postgres 16, Redis, worker, scheduler, web) **and** the load generator. Load average reached 8.5 during the runs, so the box is CPU-saturated. These numbers show behaviour under contention; they do not show production capacity.

Data: about 100,000 synthetic `LOADTEST-` students across School A, School B and College C, plus 300 minted per-user sessions (`scripts/load/mint_sessions.py`). Each virtual user thinks for 1–3 s between calls.

| Run | Requests | rps | 5xx / client errors | Rate-limited | p50 range | p95 range |
|---|---|---|---|---|---|---|
| Before trigram/count cap (`load-100vu-60s.json`, 100 VU) | – | ~149 | 0 | – | – | – |
| After trigram/count cap, run 1 (2026-12-14 20:29 UTC) | 8,352 | 131 | 1 client timeout | 0 | 65–253 ms | 474–812 ms |
| After trigram/count cap, run 2 (`load-300users-think1-3s-run2.json`) | 7,298 | 114 | 2 client timeouts | 0 | 174–461 ms | 1.5–2.0 s |

Run 1 also counted 521 expected 403s: admission counsellors don't hold `connect.notices` read, so deny-by-default answered correctly. Before run 2 the script was changed to send that branch to an allowed call.

**Result:** functional correctness held under load: no 5xx from the server, no tenant leakage and no rate-limit false positives. **The V4-35 proposed target (p95 < 500 ms) is NOT met** in this environment. Run 1 came close: every endpoint except student search was within ±130 ms of 500. Variance between runs is dominated by host contention.

**Pending:** re-run on staging-sized infrastructure (separate DB instance, load generator on its own host) before accepting V4-35.
