# Additions to merge into docs/TASKS.md

`docs/TASKS.md` is not in this repo yet. These are the edits requested for it; merge them in when the file is added, then delete this one.

## T12, add to the DoD

- router starts a lease workflow only on CLAIM INSERT with status == CLAIMED

## T03b: local mode (insert after T03)

- `make local` starts a dev server on http://localhost:8787 that serves the same routes by converting HTTP requests into API Gateway v2 events and calling the real Lambda handlers. DynamoDB is moto in-process, with tables created from the definitions the CDK stack uses, and the scenario is seeded on start.
- Adapters live in `backend/blanketrun/local/`, the only place allowed to know we are local:
  - stream: a background thread polls moto's DynamoDB stream every 500 ms and feeds the real StreamRouterFn handler (stub until T12);
  - lease: a `threading.Timer` calls the real LeaseFn handler at the deadline (stub until T10/T11);
  - reconciler async invoke: the handler runs in a background thread;
  - Bedrock: `AI_AVAILABLE=false`, so the deterministic fallback is used.
- `BLANKETRUN_LOCAL=1` selects these adapters; production code never imports `local/`.
- DoD: with `make local` running, `curl -X POST localhost:8787/sessions` and `curl localhost:8787/sessions/<sid>/board` work; a test boots the local app and does the same.

## Loop rule (replaces the HUMAN-row rule)

- HUMAN rows are deferred: there is no AWS account yet. Skip them and continue. At each HUMAN row, run the same check against `make local` and note the result in `docs/LEARNINGS.md`.

## When docs/TASKS.md is added

- Change the Claude Code line in the README to: "implementation, tracked in `docs/TASKS.md` from T07 onward; the Block B commits predate it."
- Compare T04-T09 with what is built, and tick only what meets its DoD.
