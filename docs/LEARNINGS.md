# Learnings

## Checks deferred until there is an AWS account

Each was run against `make local` on 2026-12-18 instead. Repeat them on the deployed stack.

| Check | Local result |
|---|---|
| `POST /sessions`, then `GET /sessions/{sid}/board` | 201 with a sid; 200 with the seeded board |
| `make invariants` on a fresh session | PASS ×4 |
| Claim, then the same request again | 201, then the same 201 with `X-Idempotent-Replay: true` |
| Storm, 45 claims + 5 replays on 10 blankets | 10 committed, 35 out of stock, 5 of 5 replays OK, invariants PASS |
| `make storm-http`, 45 claims + 5 replays on 10 blankets | 10 committed, 35 out of stock, 5 of 5 replays OK, invariants PASS |
| "Need met" at shelter A while 15 blankets are on the way | `surplus_qty` 15; the same version again gives 409 `STALE_VERSION`; invariants PASS |

## What the local storm does not prove

- Local mode runs DynamoDB calls one at a time, so `conflict_retries` is always 0 there. Retries and `CONTENTION` are covered only by unit tests that inject `TransactionConflict`.
- Local p50/p95 measure moto and its lock, not DynamoDB. Do not quote them.
- Route throttling, IAM permissions and the Lambda package running on arm64 are untested until the first deploy.
- API Gateway gives up after 30 seconds, so StormFn stops at 28. Check that a real storm, with real conflicts, finishes well before that.

## Library behaviour worth knowing

- moto undoes a cancelled transaction by restoring a copy of the whole table. With threads, that erases commits made in between, so local mode puts one lock around every AWS call. It also makes stream iterators stale, so the poller asks for a new one each time.
- Powertools marks an idempotency layer as configured before its settings are in place. With many threads, the first calls could use the wrong key, so `ledger/claims.py` configures it at import.
- Powertools' `raise_on_no_idempotency_key` only fires when every part of a multi-part key is missing. The ledger therefore checks for the `Idempotency-Key` itself.
