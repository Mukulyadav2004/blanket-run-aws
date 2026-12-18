# Task queue (agent)

Each task is self-contained: files + definition of done (DoD).
1. Take the FIRST unchecked task whose Needs are ticked.
2. Read AGENTS.md and only the files the task names.
3. Implement, run `bash scripts/gate.sh`. Red gate = not done.
4. One commit per task "T<nn>: <what changed>", box ticked in the same commit. Push.
5. Undecidable? Write it to docs/QUESTIONS.md with the assumption taken, continue.
6. Never run AWS write commands. HUMAN rows are deferred until AWS setup (Sat morning): skip them, run the same check against `make local`, note the result in docs/LEARNINGS.md.
7. Every task keeps `make local` working and wires its local adapter in the same commit.

## Block A: skeleton
- [x] T00 Repo scaffold, AGENTS.md, README, LICENSE, Makefile, gate. DoD: gate passes.
- [x] T01 CDK stack v0: table (stream, TTL, no GSIs), idempotency table, ApiFn, HTTP API, outputs + assertions. Needs: T00.
- [x] T02 Scenario + POST /sessions + GET board + tests (seed fixes: no lease on seed claim, volunteer ids vol:*, scenario on META). Needs: T01.
- [x] T03 Invariants module + scripts/invariants.py + tests. Needs: T02.
- [x] T03b Local mode: `make local` on :8787, real handlers on moto, adapters in backend/blanketrun/local/ (stream poller, lease Timer, async invoke thread, AI off). Needs: T03.
- [ ] HUMAN H1 deploy, curl, invariants PASS x4.

## Block B: ledger
- [x] T04 commit_claim: no version condition, open_qty guard, 8 retries full jitter, typed errors; tests incl. injected TransactionConflict -> Contention. Needs: T03.
- [x] T05 Idempotency on POST claims: key required, replay header, 422 on reused key, record deleted on exception. Needs: T04.
- [x] T06 Pickup / deliver with status conditions, invariants hold. Needs: T05.
- [x] T07 PUT need: read-modify-write with pledged/delivered/version condition, 5 retries, STALE_VERSION, surplus_qty. Needs: T06.
- [x] T08 StormFn: fresh storm hub per run, barrier, 45 + 5 replays, client retry on Contention, invariants, STORM item, timeout 28 s. Needs: T07.
- [x] T09 storm_http.py via storm-hub route, Semaphore(8), same assertions. Needs: T08.
- [ ] HUMAN H2 live storm 10/35/5, invariants PASS.

## Block C: leases
- [x] T10 LeaseFn: pickup_deadline (conditional release, else return status + delivery_due_at), delivery_deadline (OVERDUE, never restock), audit; tests. Needs: T09.
- [x] T11 ClaimLease state machine (Standard, Wait TimestampPath, Choice, Retry, Catch -> Failsafe) in CDK; test walks the definition (happy, expiry, failsafe). Needs: T10.
- [x] T12 StreamRouterFn: ESM filter, partial batch failures, bisect, DLQ; router starts a lease workflow only on CLAIM INSERT with status == CLAIMED (name <sid>-<claim>, already-exists = success); reconcile trigger only when new.open_qty < 0 and new.version > old.version; best-effort publish hook. Pure tests on sample records. Needs: T11.
- [ ] HUMAN H3 live 60 s lease expiry, Step Functions graph screenshot.

## Block D: reroutes
- [x] T13 Scorer (pure): haversine, 10 km cutoff, CRITICAL x2, Code Frost x1.5, stale x0.5, greedy excess selection. Needs: T12.
- [x] T14 ReconcilerFn deterministic: consistent query, surplus, excess claims, candidates, deterministic proposal id, attribute_not_exists put, async retries + DLQ. Needs: T13.
- [ ] T15 Accept/decline: 4-item transaction, TARGET_FILLED re-invokes reconciler, expired proposal refused. Needs: T14.
- [ ] T16 wording.py: Strands + 10 s deadline + guards + template fallback, AI asset, IAM by bedrockMode, SSM kill switch, session AI toggle; fake-agent tests. Needs: T15.
- [ ] HUMAN H4 live reroute within 10 s, AI toggle shows fallback pill.

## Block E: what a judge sees
- [ ] T17 Web scaffold: Vite + React + TS, api client, 3 s polling, ?s= session, three tabs. Needs: T16.
- [ ] T18 Volunteer view: claim (Idempotency-Key per tap), pickup/deliver, lease countdown, reroute card with provenance pill. Needs: T17.
- [ ] T19 Shelter desk view: need edit, Need met, Critical, stale tag. Needs: T17.
- [ ] T20 Judge console: storm + invariant ticks, abandoned pickup, Municipal van arrived, AI toggle, reset, event log, SIMULATED badges. Needs: T18, T19.
- [ ] T21 "Play the whole story": storm -> abandoned pickup -> van -> accept, captions, own session. Needs: T20.
- [ ] T22 Outcome tally from real data: delivered, oversells refused (META counter), returned by leases, reroutes accepted. Needs: T20.
- [ ] HUMAN H5 Amplify deploy + stranger test.

## Block F: reach (cut order if late: T26, T25, T24, T23)
- [ ] T23 AppSync Events + polling fallback + Live/Polling badge.
- [ ] T24 SNS coordinator alerts (none for simulated claims).
- [ ] T25 WeatherFn + Scheduler + Code Frost banner + multiplier.
- [ ] T26 CloudWatch dashboard + DLQ + weather alarms.

## Block G: proof (Sunday, docs only)
- [ ] T27 README: promise, "Judge this in 90 seconds", architecture, every claim next to its test, honest limits, AI tools used, setup.
- [ ] T28 docs/correctness.md: invariant -> code -> test.
- [ ] T29 make preflight: green/red table before recording.
