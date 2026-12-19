# AGENTS.md: project rules

Every change to this repo must follow these rules.

## Backend
- Python 3.12, arm64 Lambdas, AWS Lambda Powertools v3 (Logger, Metrics, Tracer, APIGatewayHttpResolver).

## Infra
- ONE AWS CDK stack in Python (`infra/`), stack name `BlanketRunStack`, region `ap-southeast-2` (Sydney; `REGION` overrides it).
- Tests with pytest (backend + `aws_cdk.assertions`).

## Packaging (WITHOUT Docker)
- `pip install --platform manylinux2014_aarch64 --implementation cp --python-version 3.12 --only-binary=:all: --target build/core`,
  then copy `backend/blanketrun` into it.
- CDK uses `lambda_.Code.from_asset("build/core")`.

## Data
- Single table `BlanketRunTable`: PK/SK strings, on-demand, stream NEW_AND_OLD_IMAGES, TTL attribute `ttl`, NO GSIs.
- All data of a demo session lives in partition `SESS#<sid>`; reads use `Query` with `ConsistentRead=True`.
- Never put arithmetic in a DynamoDB ConditionExpression. Maintain derived attributes (e.g. `open_qty`) via UpdateExpression SET.
- Never add a `version` condition to stock-counter updates; version-OCC is only for read-modify-write of shelter needs.
- No ClientRequestToken on TransactWriteItems (idempotency is Powertools-only).

## Invariants (must hold after every action)
1. STOCK: `available_qty + reserved_qty + in_transit_qty + delivered_qty == total_qty`, all >= 0
2. NEED: `open_qty == requested_qty - pledged_qty - delivered_qty` (`open_qty < 0` means surplus)
3. Per hub+sku: sum(qty of CLAIMED claims) == `reserved_qty`; sum(qty of PICKED_UP|OVERDUE claims) == `in_transit_qty`
4. Per shelter+sku: sum(qty of CLAIMED|PICKED_UP|OVERDUE claims) == `pledged_qty`

## API
- Errors are JSON `{code, message, live?}`.
- Every request may carry header `X-Actor` (e.g. `vol:maya`).

## Local mode
- `make local` runs the real Lambda handlers against in-process DynamoDB (moto). Only `backend/blanketrun/local/` may know that we are local; production code never imports it.
- Every task must keep `make local` working and wire its local adapter (stream, lease, async invoke) in the same commit.

## Git
- Run `bash scripts/gate.sh` before every commit; it must be green.
- Small commits with clear messages.
- No secrets in the repo. Never commit `.env*`.
