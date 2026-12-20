# Blanket Run

**A blanket ledger for cold nights: 45 volunteers can reach for the same 10 blankets, and exactly 10 are promised.**
**If a pickup never happens, the stock goes back by itself. If a shelter fills up, the blankets find another one.**

Live: https://blanket-run-9c4rqc.amplify.app/ · Video: VIDEO_LINK · [Architecture](#architecture) · [Correctness](docs/correctness.md) · [Run locally](#run-it): `make setup && make local`

Built for the WeMakeDevs x AWS Winter Hacks (Dec 17–20, 2026).

## It is 2 AM

The temperature is dropping, and a night shelter is running low on blankets. Someone posts in the WhatsApp group, and the replies come fast: "I'll go." "I'll go." "On my way." Two people have now promised the same stack. A third promised and fell asleep, so those blankets sit at the hub, spoken for and going nowhere. A fourth is halfway across town when a city van fills the shelter they are driving to. Everybody meant well, and nobody knows where the blankets are.

Blanket Run keeps one ledger for all of it. A promise only counts if the blankets are really there, so the same one cannot be promised twice. Every promise has a deadline, and a missed pickup puts the stock back without anyone having to chase. When a shelter has enough, the volunteer on the way gets one question: can you take these somewhere that still needs them?

## Judge this in 90 seconds

The story plays by itself for about a minute and a half. The three attacks after it are a few taps.

1. **Open** https://blanket-run-9c4rqc.amplify.app/. You get a board of your own, with demo data.
2. **Tap "▶ Play the whole story".** 45 simulated volunteers reach for the same 10 blankets: **10 are committed, 35 are refused**. Then a pickup expires, and Maya is rerouted on the way.
3. **Read the scoreboard at the end:** "0 double claims · 0 blankets lost · 35 refused cleanly". The server counts these from the ledger.
4. **Open Judge console → Safety and try the three attacks.** Each one shows the server's real answer.

| Button | What you should see |
|---|---|
| Claim 999 blankets | `409 OUT_OF_STOCK`, and the stock does not move. The scoreboard counts one more refusal |
| Say yes for Maya | `403 NOT_YOUR_CLAIM`, because another volunteer is asking |
| Send it twice | The same claim both times, and only one blanket taken |

## What happens in one night

```text
 volunteer claims 5 blankets
          |
          v
 one DynamoDB transaction ---- not enough left ----> 409, nothing written
          |
       CLAIMED ---- Step Functions lease starts
          |
          +---- no pickup before the deadline -----> EXPIRED, stock back at the hub
          |
      PICKED_UP
          |
          +---- shelter still needs them ----------> DELIVERED
          |
          +---- shelter has enough now
                     |
                     v
          code ranks up to 3 shelters that can take the whole load
          (Code Frost night: critical shelters score 1.5 times as high)
                     |
                     v
          the Strands agent picks one of them and words the question
                     |
                     v
          volunteer says yes --> new shelter --> DELIVERED
```

**Code Frost** is a night forecast at 10 °C or below. It changes the ranking; the reroute itself starts when a shelter has more on the way than it needs. Nothing moves until the volunteer says yes. A volunteer who says no keeps going to the first shelter.

### Architecture

```mermaid
flowchart LR
  SPA["Web app<br/>Amplify Hosting"] -->|HTTPS| API["API Gateway<br/>HTTP API"]
  API --> ApiFn["ApiFn<br/>claims, needs, reroutes"]
  API --> StormFn["StormFn<br/>45 threads"]
  ApiFn --> DB[("DynamoDB<br/>BlanketRunTable")]
  StormFn --> DB
  DB -->|Streams| Router["StreamRouterFn"]
  Router -->|new claim| Lease["Step Functions<br/>ClaimLease"]
  Lease -->|deadline| LeaseFn["LeaseFn"]
  LeaseFn -->|return stock| DB
  Router -->|surplus| Rec["ReconcilerFn<br/>scores, then Strands agent"]
  Rec -->|proposal only| DB
  Rec <-->|choice and wording| Groq["Groq<br/>gpt-oss-120b"]
  SSM["SSM Parameter Store<br/>Groq key, AI switch"] --> Rec
  Router -->|board changed| Events["AppSync Events"]
  Events -->|live update| SPA
  Sched["EventBridge Scheduler"] --> Weather["WeatherFn<br/>Open-Meteo"]
  Weather --> DB
  LeaseFn -->|late delivery| SNS["SNS<br/>coordinator email"]
  Rec -->|nowhere to go| SNS
  CW["CloudWatch<br/>dashboard, alarms"] --> SNS
```

Everything except Amplify Hosting, Groq and the SSM parameters is created by one CDK stack.

### Screenshots

Taken on 18 December against the local server. Since then, the Safety tab was added, the story's pickup wait was cut to 20 seconds, and labels changed: the AI switch no longer says Bedrock, and "Standard message" became "Message: Rule-based fallback".

**A volunteer gets one question.** The message is in Hinglish, Hindi in Latin letters mixed with English, because that is how volunteers in Pune text each other.

![Volunteer view with a reroute question and a map](docs/screenshots/volunteer-1280.png)

**The end of the story in the judge console:** 10 got a blanket, 35 were told there's none left, 5 double taps were caught.

![Judge console at the end of the story](docs/screenshots/story-end-1280.png)

**A simulated cold wave** turns Code Frost on for one board. The real forecast stays visible.

![Code Frost banner during a simulated cold wave](docs/screenshots/cold-night-1280.png)

**The shelter desk on a phone.**

<img src="docs/screenshots/shelter-desk-390.png" width="260" alt="Shelter desk at 390 px">

## Safety model (the part that matters)

Code paths start at `backend/blanketrun/`, test files are in `backend/tests/`.

1. **Stock is checked and taken in the same write.** There is no gap for a second volunteer to slip into.
   `ledger/claims.py::_transaction`, tested by `test_storm.py::test_default_storm_commits_exactly_the_stock`
2. **Blankets move between counters, and are never created or dropped.** Free, set aside, on the road and delivered always add up to what the hub started with.
   `common/invariants.py::check`, tested by `test_ledger.py::test_pickup_then_deliver`
3. **A repeated tap counts once.** The same key gets the same answer back.
   `ledger/claims.py::commit_claim`, tested by `test_ledger.py::test_replay_returns_the_same_claim_and_deducts_nothing`
4. **A missed pickup returns the stock exactly once**, even if the timer fires twice or the volunteer arrives at the last moment.
   `ledger/leases.py::expire_pickup`, tested by `test_leases.py::test_missed_pickup_returns_the_stock_once` and `test_leases.py::test_pickup_wins_the_race_at_the_deadline`
5. **A late delivery is flagged, never restocked.** The blankets are with a person, not at the hub.
   `ledger/leases.py::mark_overdue`, tested by `test_leases.py::test_late_delivery_is_overdue_but_never_restocked`
6. **A reroute moves completely or not at all.** Both shelters and the claim change in one transaction.
   `ledger/reroutes.py::accept`, tested by `test_reroutes.py::test_accept_moves_the_pledge_from_a_to_b`
7. **Only the claim's volunteer can answer for it.** The demo has no sign-in, see [known gaps](#known-gaps-on-purpose-for-a-hackathon).
   `api/requests.py::require_owner`, tested by `test_api.py::test_only_the_claims_volunteer_may_act_on_it`
8. **The LLM has no tool that writes to the ledger.** The agent is built without tools. It sees up to three options, and returns a choice and two short texts. Ids and quantities come from code, which stores the result as a question to the volunteer.
   `reroute/wording.py::_build_agent`, with the ids and quantities tested by `test_wording.py::test_the_proposal_takes_ids_and_quantities_from_code`
9. **A bad answer from the LLM is thrown away.** A wrong number, another shelter's name or a slow reply means a fixed template is used.
   `reroute/wording.py::_check`, tested by `test_wording.py::test_a_bad_answer_falls_back_to_the_template`

[docs/correctness.md](docs/correctness.md) has the exact DynamoDB conditions, and why they hold when many people act at once.

### Every claim, next to its test

| Invariant or control | File::function | Test |
|---|---|---|
| No oversell | `ledger/claims.py::_transaction` | `test_storm.py::test_default_storm_commits_exactly_the_stock`<br>`test_ledger.py::test_out_of_stock_reports_live_quantity_and_writes_nothing` |
| Conservation: every blanket is in exactly one place | `common/invariants.py::check` | `test_ledger.py::test_pickup_then_deliver`<br>`test_scenario.py::test_breaking_one_value_fails_the_right_invariant` |
| Idempotent replay: the same key counts once | `ledger/claims.py::commit_claim` | `test_ledger.py::test_replay_returns_the_same_claim_and_deducts_nothing`<br>`test_api.py::test_claim_then_replay` |
| An expired lease returns the stock, once | `ledger/leases.py::expire_pickup` | `test_leases.py::test_missed_pickup_returns_the_stock_once` |
| A late delivery is flagged, never restocked | `ledger/leases.py::mark_overdue` | `test_leases.py::test_late_delivery_is_overdue_but_never_restocked` |
| `NOT_YOUR_CLAIM`: only the claim's volunteer may act on it | `api/requests.py::require_owner` | `test_api.py::test_only_the_claims_volunteer_may_act_on_it` |
| LLM guard: a wrong number, shelter or choice is rejected | `reroute/wording.py::_check` | `test_wording.py::test_a_bad_answer_falls_back_to_the_template` |
| LLM fallback: a slow or missing model never blocks a reroute | `reroute/wording.py::plan_reroute` | `test_wording.py::test_a_slow_model_is_given_up_on`<br>`test_llm.py::test_without_a_key_the_template_is_used_until_there_is_one` |
| Shelter ids and quantities come from code, not from the LLM | `reroute/reconciler.py::_proposal` | `test_wording.py::test_the_proposal_takes_ids_and_quantities_from_code` |

## Alternatives, and where they stop

| | Two people promise the same blankets | A pickup never happens | A shelter fills mid-route |
|---|---|---|---|
| **WhatsApp group** | Both messages go through. The chat does not know the stock | Someone has to notice and ask | Someone has to see it, then reach the right driver |
| **Shared Google Sheet** | Both can read "10 left" before either one types | The row stays until someone edits it | The cell can change, but nobody on the road is asked anything |
| **Blanket Run** | The second claim is refused if the stock is gone | The lease expires and the stock goes back | The volunteer gets one question with a new shelter |

A chat or a sheet needs no setup, and for a handful of people who all know each other it may be enough.

## Where AWS fits

Unless another file is named, "Where" is a function in [infra/blanketrun_stack.py](infra/blanketrun_stack.py).

| Service | Role | Where |
|---|---|---|
| API Gateway (HTTP API) | 13 routes, with throttling and CORS | `__init__`, routes in `backend/blanketrun/common/topology.py` |
| Lambda | Six Python 3.12 functions on arm64: API, storm, stream router, lease, reconciler, weather | `_function` |
| DynamoDB | One table for the ledger, one for idempotency records. Every stock change is a transaction | `_table` |
| DynamoDB Streams | Turns a new claim into a lease, and a surplus into a reroute | `_stream_router` |
| Step Functions | One `ClaimLease` workflow per new claim, which waits until the exact deadline | `_lease_workflow` |
| AppSync Events | Tells open pages that their board changed | `_events` |
| EventBridge Scheduler | Fetches the forecast every 30 minutes | `_weather` |
| SNS | Emails the coordinator when a person is needed | `_alerts` |
| SQS | Dead-letter queues for the stream, the reconciler and the weather schedule | `_dead_letter_queue` |
| SSM Parameter Store | Holds the encrypted Groq key, and an optional switch that turns AI off. The operator creates both; the stack only grants access | `_allow_ai` |
| CloudWatch | One dashboard, and alarms that go to SNS | `infra/monitoring.py` |
| X-Ray | Traces the Lambdas and the lease workflow | `_function`, `_lease_workflow` |

The web app is hosted on Amplify Hosting. That is set up in the console, not in the stack.

## Run it

### Locally, without AWS

You need Python 3.12 and Node.js. No Docker and no AWS account.

```sh
make setup && make local   # the real Lambda handlers on http://localhost:8787, with DynamoDB in memory
make web                   # in a second terminal: the web app on http://localhost:5173
```

Try the ledger without the web app:

```sh
curl -X POST localhost:8787/sessions                    # returns {"sid": "..."}
curl -X POST localhost:8787/sessions/<sid>/demo/storm   # 45 claims on 10 blankets
make invariants SID=<sid> LOCAL=1                       # check all four invariants of that session
```

Run the checks:

```sh
bash scripts/gate.sh       # lint, tests, cdk synth and type check. Never calls AWS
make preflight             # the gate and a production build of the web app, as a green/red list
```

The gate on 20 December 2026: **402 tests passed** (260 backend, 43 infrastructure, 99 web).

### On AWS

[docs/DEPLOY.md](docs/DEPLOY.md) goes from a new account to a live web app, step by step. After a deploy, `make invariants SID=<sid>` reads the real table.

`make web-env` writes `VITE_EVENTS_URL` and `VITE_EVENTS_KEY` for the web app. Without them, it polls every 3 seconds instead of getting live updates.

## Repository map

| Path | What is in it |
|---|---|
| `backend/blanketrun/api/` | HTTP routes, the board, and the owner check |
| `backend/blanketrun/ledger/` | Every transaction that moves a blanket. Start with `claims.py` |
| `backend/blanketrun/lease/` | What happens when a deadline passes |
| `backend/blanketrun/stream/` | Turns table changes into leases, reroutes and live updates |
| `backend/blanketrun/reroute/` | Scoring (`scorer.py`), proposals (`reconciler.py`), the LLM and its guards (`wording.py`, `llm.py`) |
| `backend/blanketrun/storm/` | The 45-volunteer stress test and its report |
| `backend/blanketrun/weather/` | Reads the forecast from Open-Meteo |
| `backend/blanketrun/scenarios/` | The demo evening in Pune |
| `backend/blanketrun/common/` | Shared code, with the ledger checks in `invariants.py` |
| `backend/blanketrun/local/` | The stand-ins for AWS behind `make local` |
| `backend/tests/` | Backend tests |
| `infra/` | The CDK stack, the dashboard and alarms, and their tests |
| `web/src/views/` | The volunteer, shelter desk and judge screens. The three attacks are in `web/src/lib/breakit.ts` |
| `scripts/` | The gate, the invariant checker, a storm over HTTP, and a smoke test of the LLM |
| `docs/` | Deploy guide, correctness, open questions, learnings and the task list |

## Production notes

| Concern | Where |
|---|---|
| Idempotency: claims need a key, and its first answer is kept for an hour | `backend/blanketrun/ledger/claims.py`, and `backend/blanketrun/api/once.py` for the storm and the reset |
| Collisions: up to 8 tries with random waits, then `503 CONTENTION` | `backend/blanketrun/ledger/tx.py` |
| Timeouts: every Lambda has one. The storm stops at 28 s, before API Gateway gives up at 30 | `infra/blanketrun_stack.py` |
| LLM time limit: 10 s for all claims of one reroute run | `backend/blanketrun/reroute/reconciler.py` |
| Dead-letter queues: three, which keep messages for 14 days | `infra/blanketrun_stack.py` |
| Alarms: one per dead-letter queue, one for a failed lease workflow, one for a missing forecast | `infra/monitoring.py` |
| CORS: only `http://localhost:5173` and the address given as `WEB_ORIGIN` | `infra/blanketrun_stack.py` |
| Throttling: 20 requests a second by default, 1 for new sessions, resets and storms | `backend/blanketrun/common/topology.py` |
| Secrets: the Groq key is an encrypted SSM parameter, read at run time | `backend/blanketrun/reroute/llm.py` |
| AI off switch: works without a deploy | `backend/blanketrun/reroute/wording.py` |
| Clean-up: demo sessions expire after 48 hours | `backend/blanketrun/scenarios/pune_coldwave.py` |

## Known gaps, on purpose for a hackathon

- **The LLM cannot change the ledger.** It gets a list of options and returns a choice and two short texts. Code checks the answer, or uses a fixed template instead.
- **A late delivery is flagged, never restocked.** The blankets are with the volunteer, not at the hub, so a person has to call.
- **The wording does not run on Bedrock yet.** Bedrock answered `Operation not allowed` for Nova Lite on our new Free-plan account, and a support case is open. So gpt-oss-120b on Groq does it, through the same Strands interface. Switching back is one setting: `LLM_PROVIDER=bedrock make deploy`, plus the usual ones.
- **One Region.** Our Free-plan account is limited to `ap-southeast-2` (Sydney).
- **The storm is 45 threads inside one Lambda.** The account may run only 10 Lambdas at once, so 45 separate calls would measure that cap and not the ledger.
- **Demo personas are SIMULATED, and there is no real sign-in.** The owner check compares the `X-Actor` header, which a hand-made request can set to any name. Production would use Amazon Cognito.
- **Detours are estimates.** We do not track volunteers, so distances are measured in a straight line from the hub.
- **Local runs do not prove real contention.** Local mode makes one DynamoDB call at a time. The unit tests inject conflicts to cover the retries.

[docs/QUESTIONS.md](docs/QUESTIONS.md) lists our assumptions and the known issues we left open.

### What we learned

- **Model access can be refused on a new account.** Bedrock answered `Operation not allowed`. One small interface (`backend/blanketrun/reroute/llm.py`) let us change provider without touching the guards.
- **The Lambda concurrency cap can be 10.** It shaped the storm, and it is why `make storm-http` keeps at most 8 requests in flight.
- **CDK needs a bootstrap once per account and Region.** Without it, a deploy stops with "This stack uses assets, so the toolkit stack must be deployed".
- **DynamoDB TTL is not a timer.** It deletes some time after the deadline, typically within days. Leases wait in Step Functions until the exact second; TTL only cleans up old sessions.
- **A ConditionExpression has no arithmetic.** You cannot write "requested minus pledged is at least 5". So `open_qty` is stored, updated in the same transaction, and compared directly.

## AI tools used

- Claude Code: built most of the code.
- Claude: architecture review and planning.
- OTHER_TOOLS: TODO

## License

See [LICENSE](LICENSE).
