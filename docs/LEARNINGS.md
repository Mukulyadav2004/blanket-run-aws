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
| H3: a 60 s lease on an abandoned claim, next to a storm | Claim `EXPIRED` and stock back at the deadline; a claim picked up in time kept its stock; late pickup gives 409 `LEASE_EXPIRED`; one lease per claim; invariants PASS |
| H4: "need met" at shelter A, then accept the reroute | Proposal for Maya's 15 blankets within seconds, worded by the template; accept moves them to Swargate; invariants PASS. The AI wording itself has never run against Bedrock |

## What the local storm does not prove

- Local mode runs DynamoDB calls one at a time, so `conflict_retries` is always 0 there. Retries and `CONTENTION` are covered only by unit tests that inject `TransactionConflict`.
- Local p50/p95 measure moto and its lock, not DynamoDB. Do not quote them.
- Route throttling, IAM permissions and the Lambda package running on arm64 are untested until the first deploy.
- API Gateway gives up after 30 seconds, so StormFn stops at 28. Check that a real storm, with real conflicts, finishes well before that.

## Library behaviour worth knowing

- moto undoes a cancelled transaction by restoring a copy of the whole table. With threads, that erases commits made in between, so local mode puts one lock around every AWS call. It also leaves the discarded writes in existing stream iterators. The poller therefore asks for a new iterator each time and reads from it under the same lock; otherwise it saw claims that never existed.
- Powertools marks an idempotency layer as configured before its settings are in place. With many threads, the first calls could use the wrong key, so `ledger/claims.py` configures it at import.
- Powertools' `raise_on_no_idempotency_key` only fires when every part of a multi-part key is missing. The ledger therefore checks for the `Idempotency-Key` itself.

## Design decisions (Fri 18 Dec)

- A version condition on a stock counter serializes all claims: 45 simultaneous claims with the same version let exactly one through. The counter guard alone is enough; version checks stay on the shelter-need edit.
- DynamoDB ConditionExpressions have no arithmetic, so open_qty is maintained in the same transaction and compared directly.
- Free-plan accounts cannot use Bedrock cross-Region inference. The first plan, the stack in Mumbai with Nova in us-east-1, no longer holds: see "AWS constraints" below.
- New accounts have reduced Lambda concurrency, so the 45-way storm runs as threads inside one Lambda; the HTTP storm is capped at 8 in flight.
- DynamoDB TTL deletes asynchronously (typically within days), so leases use a Step Functions Wait to the exact deadline.

## AWS constraints (Sat 19 Dec)

- The account is on the Free plan as an AWS Project that only allows ap-southeast-2 (Sydney). ap-south-1 and us-east-1 are not available, so everything runs in Sydney.
- The CLI uses `aws login`, which gives temporary credentials.
- The account's Lambda concurrency limit is 10. The 45-way storm is threads inside one Lambda, and the HTTP storm has at most 8 requests in flight, so both stay under it.
- Bedrock answers `ValidationException: Operation not allowed` for `amazon.nova-lite-v1:0` and `apac.amazon.nova-lite-v1:0` in ap-southeast-2. A support case is open.

## Web app, checked against `make local` (Fri 18 Dec)

- `npm run screenshots` (in `web/`, with `make local` and `make web` running) opens every view at 390 px and 1280 px, plays the whole story from a fresh session with one click, and fails on a console error, a sideways scroll or a story that does not finish. It passed. The story takes about two minutes, of which one minute is the real pickup lease.
- The storm's latency figures in local mode say nothing about AWS: local mode runs one AWS call at a time.
- H5 (Amplify deploy and stranger test) is deferred. The views have been checked only in Chromium, not on a real phone.

## Block F, not yet seen on AWS (Fri 18 Dec)

- Local mode prints the coordinator's emails to the server log, reads the real Open-Meteo, and always polls. The SNS topic, the schedule, the alarms, the dashboard and AppSync Events are covered only by CDK assertions and unit tests.
- After the first deploy, check: the SNS confirmation email, a stored forecast (the banner shows a temperature), the "Live" badge, and that a claim in one browser shows up in another at once.
- The forecast for the night of 18 December is far above 10 °C, so the live banner does not show Code Frost.
