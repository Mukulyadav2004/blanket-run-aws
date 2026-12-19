# Blanket Run

A serverless dispatch ledger for winter blanket drives: volunteers claim stock from hubs for shelters, and every blanket stays accounted for.

Built for the WeMakeDevs x AWS Winter Hacks (Dec 17–20, 2026).

## Why the messages are in Hinglish

When a shelter is full, the volunteer gets one question, worded by a language model or by a fixed template. It is in Hinglish, Hindi in Latin letters mixed with English, because that is how volunteers in Pune text each other. The rest of the app is in plain English, and the question itself is also asked in English above the message.

## AI tools used

- Claude Code (Anthropic): implementation, from the project's build spec.
- Claude: spec review.

Work is tracked in docs/TASKS.md; Block B (T04–T09) was built before the file was added to the repo.

## Honest limits

- Local mode runs one DynamoDB call at a time, so it never produces a real `TransactionConflict`. The unit tests inject conflicts to cover the retries; only the deployed storm shows real contention.
- A volunteer's position is not tracked. Reroute distances are measured from the hub, so a detour is an estimate.
- The storm over HTTP sends at most 8 requests at once, because a new AWS account can run only a few Lambdas at the same time.

## Setup

Prerequisites: Python 3.12, Node.js (for `npx aws-cdk`), and AWS credentials. Docker is not needed.

```sh
make setup                                       # create .venv and install dev dependencies
make test                                        # backend + infra tests

make local                                       # API on http://localhost:8787, no AWS needed
curl -X POST localhost:8787/sessions/<sid>/demo/storm   # 45 simulated volunteers, 10 blankets
make storm-http                                  # the same idea over HTTP
make web                                         # the web app on http://localhost:5173 (in a second terminal)
make invariants SID=<sid> LOCAL=1                # check a session of the local server

make deploy                                      # build the Lambdas and deploy; first time: see docs/DEPLOY.md
make llm-smoke LLM_PROVIDER=groq                 # one real call to the language model (or bedrock)
make web-zip                                     # build/web.zip for Amplify, pointed at the deployed API

curl -X POST "$ApiUrl/sessions"                  # returns {"sid": "..."}
curl "$ApiUrl/sessions/<sid>/board"
make invariants SID=<sid>                        # check the stock ledger of a session
```

docs/DEPLOY.md has the first deploy step by step, and all deploy settings.

The web app reads these settings when it is built. `make web-env` writes them to `web/.env.production` from the stack outputs. None of them is needed for local use:

| Setting | Stack output | Without it |
|---|---|---|
| `VITE_API_URL` | `ApiUrl` | `http://localhost:8787` |
| `VITE_EVENTS_URL`, `VITE_EVENTS_KEY` | `EventsUrl`, `EventsKey` | The page polls every 3 seconds and says "Polling" instead of "Live" |
