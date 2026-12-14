# Runbook: queue failure and dead letters

- **Symptoms:** receipts not rendering, notifications missing, or inbox items not appearing. The `outbox_event` backlog grows.
- **Design:** business writes commit together with their outbox rows, so a Redis or worker outage delays side effects but never loses them. Handlers are idempotent on the dedupe key.

1. Check the worker and scheduler containers or services and Redis health. The API keeps accepting requests during a Redis outage (it returns 202 for queued work), and rate limits fall back to in-process limits.
2. Once the worker is back, the backlog drains automatically (dispatch every 10 s).
3. Events that failed 8 times are `dead`. Inspect them with `GET /api/v1/platform/outbox/dead` (no payloads are shown), fix the cause, then replay one event with `POST /api/v1/platform/outbox/{id}/replay` and body `{tenant_id, reason}` (needs `platform.queue.administer`; audited; it is idempotent, so the effect happens once).

Drill: `scripts/drills/queue_failure.sh` PASS (`docs/evidence/drill-queue-failure.log`): HTTP 202 during the Redis outage, and the backlog drained with no loss or duplicates.
