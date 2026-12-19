# Open questions, with the assumption taken

- **T10, audit:** the task says "audit" without a shape. Assumed: one `AUDIT#<time>#<claim>#<action>` row (entity_type AUDIT) in the session partition, written in the same transaction as the change. The board and the stream router ignore these rows.
- **T10, missing claim:** if the claim no longer exists (for example after a session reset), LeaseFn returns status `GONE` and the workflow ends normally.
- **T12, publish hook:** a failure in it never fails the record.
- **T12, start of the stream:** the mapping starts at TRIM_HORIZON, so claims made while the first deployment finishes still get a lease.
- **T14, proposal id:** the id is a hash of (sid, claim_id, need.version), as specified. When a target fills up, the reconciler runs again for the same need.version, and that id is taken. Assumed: after n superseded proposals, n is added to the hash, so the first id is unchanged and retries stay deterministic.
- **T14, one live proposal per claim:** the id also contains the shelter the claim is going to, so a claim can be rerouted more than once. Each proposal is stored in one transaction that also writes its id on the claim (`latest_proposal`). Of two runs at the same time, only the first to commit proposes; the other leaves the claim alone.
- **T14, no repeat:** a claim whose proposal was declined or expired is not proposed again until the shelter desk edits the need again. A "no", or a claim that was already done, makes the reconciler look once more, so another volunteer on the way there can be asked.
- **T14, nothing fits:** if no shelter can take a claim, the coordinator gets one email. The reconciler looks again as soon as another shelter can take more of that item: its desk asks for more, a claim for it expires, or a proposal to go there is declined. These later looks send no email.
- **T14, overlapping proposals:** quantities of live proposals count as already promised to their target, so two proposals never rely on the same need.
- **T15, claim already done:** if the claim was delivered, expired or moved before the answer, the proposal becomes SUPERSEDED and the caller gets 409 PROPOSAL_CLOSED.
- **T16, where Bedrock runs:** Nova Lite is called in ap-southeast-2, the only Region the account allows. `bedrockMode` is gone. If Bedrock does not answer, every proposal falls back to the template.
- **Language model:** `LLM_PROVIDER` picks `groq` (the default), `bedrock` or `none`. `LLM_MODEL` applies to Groq only. `none` behaves like `aiAvailable=false`: standard messages, and no `AiFallback` metric.
- **Model on Groq (decided 19 Dec):** `openai/gpt-oss-120b`, because Groq [retired](https://console.groq.com/docs/deprecations) `llama-3.3-70b-versatile` for free and developer accounts. The pill only says "Written by AI". `decision_source` (`GROQ` or `BEDROCK_NOVA`) and the dashboard name the provider. The model reasons before it answers; it is asked for low effort to stay within the 10 seconds.
- **Groq key:** it is read at the first AI call of a Lambda instance and then kept. A failed read is tried again at the next call.
- **T16, time limit:** the 10 seconds cover all claims of one reconcile run together, not each claim. Later claims use the template once the time is spent.
- **T16, kill switch:** the stack does not create the SSM parameter `/blanketrun/ai_enabled`, so a deploy can never switch AI back on. While it does not exist, AI is on. The operator switches AI off by creating it: `aws ssm put-parameter --name /blanketrun/ai_enabled --value false --type String --overwrite --region ap-southeast-2`. If it cannot be read for any other reason, AI counts as off.
- **CORS:** the deployed web app's address is the CDK context value `webOrigin`. `http://localhost:5173` stays allowed, so the local web app can use the deployed API.
- **T19, "Need met":** it sets the request to what was already delivered. Anything still on the way becomes surplus and is offered elsewhere. The desk can undo it with one tap.
- **T20, simulated claims:** `POST claims` takes an optional `simulated: true`, which the judge console uses for the abandoned pickup. It only adds the SIMULATED tag; the ledger treats the claim like any other. T24 should not send alerts for simulated claims.
- **T20, van:** `PUT needs` takes an optional `cause: "municipal_van"`, which marks the edit as simulated in the event log.
- **T20, need history:** every need edit now writes an AUDIT row in the same transaction. The event log is built from stored rows only.
- **T20, reset:** it puts the same session back to its seed, including the AI toggle. It is not one transaction, so a claim made at the same instant could be lost or leave a counter off. Assumed fine for a one-person demo board; a second reset repairs it.
- **T21, pickup times:** Rohit's claim in the story is held for 20 seconds and the storm's claims for 15, so nobody waits long for a real timer. Every other claim has 60 seconds, also while the story plays.
- **T21, two pages:** the steps of the story happen once per round of the board, however many pages play it. If one page starts the board over, the other one stops and says why.
- **T21, used board:** if anything has already happened on the board, the story resets it first. The play bar says so before the click.
- **T21, viewer joins in:** if the viewer answers Maya's card before the story does, that answer counts, even a "no".
- **T22, tally:** "delivered" and "returned" count items, "refused" counts claims, "redirected" counts the items whose volunteer accepted a reroute. Refusals are stored in two META counters, real and simulated, so the simulated share can be shown. Every refused attempt counts, including a retry of the same claim. A reset sets the tally back to zero.
- **T25, Code Frost:** it is on when the coldest hour of the next 24 is 10 °C or below, the IMD cold-wave level for the plains. WeatherFn reads Open-Meteo every 30 minutes. If a run fails, or no run succeeded for 90 minutes, the banner says "Weather unavailable" and the multiplier is off.
- **T25, multiplier:** Code Frost multiplies the score of CRITICAL shelters by 1.5 and leaves the others alone, so on such a night a critical shelter can win in spite of a longer detour. The model gets the same fact (`code_frost`) in its prompt.
- **T24, what sends an email:** a late delivery, a claim timer that failed, and a surplus that no other shelter can take. An expired pickup sends nothing, because the stock goes back by itself. Simulated claims never send one. An email that cannot be sent is logged and counted (`AlertFailed`), and the work goes on.
- **T24, address:** `make deploy ALERT_EMAIL=...` subscribes the coordinator. The address is never stored in the repo. Without it, later deploys remove the subscription.
- **T26, alarms:** one per dead-letter queue (stream router, reconciler, weather schedule), one for a failed lease workflow, and one when no forecast was stored for an hour. All go to the coordinator's SNS topic. The weather alarm may go off once right after the first deploy, until the first forecast is stored.
- **T23, event content:** an event only says that a session's board changed, and the page then reads the board. The stream router sends one event per session and batch. While live, pages still poll every 15 seconds.
- **T23, key:** the web app needs `VITE_EVENTS_KEY` besides `VITE_EVENTS_URL`; with either one missing it polls. The key is public by design and can only listen. It expires on 2027-06-30. Someone with the key could listen to every session, but would only learn that something changed.
- **Simulated cold wave:** the switch is stored on the session and a reset turns it off. It turns Code Frost on even if the forecast cannot be read. Proposals made while it is on are scored as on a real Code Frost night.

## Decided (Fri 18 Dec)

- **T15, who may answer:** pickup, deliver, accept and decline need `X-Actor` to be the claim's volunteer, or they return 403 `NOT_YOUR_CLAIM`. Storm and demo routes are exempt.
- **T15, need raised again:** accepting also requires shelter A's `open_qty <= -qty`. Otherwise the proposal becomes SUPERSEDED and the caller gets 409 `SURPLUS_GONE`. The reconciler then runs once more, because a smaller surplus may still fit another claim.
- **T16, stricter guards:** the model may also name the shelter being left. The number check and the check for other shelters apply to the volunteer message only; the rationale is stored, but no page shows it. `AiFallback` has the dimensions `provider` and `reason`: kill_switch (the operator's switch or the session toggle), timeout, bad_choice, foreign_name, bad_number or error.

## Known, not fixed

From the code quality review of Fri 18 Dec. Left as they are for the hackathon.

**Ledger and API**
- `pickup()` returns the claim as it read it before the transaction. If a reroute is accepted at the same instant, the response names the old shelter. The stored claim is right.
- A claim may pair a real hub with a storm shelter, or the other way round. Only a hand-made request does that.
- When the hub is empty and the shelter does not exist, the answer is `OUT_OF_STOCK` instead of `UNKNOWN_ITEM`, and it counts as a refused claim.
- Idempotency records outlive a reset. Repeating a key from before the reset within an hour returns a claim that is gone. The reset is not one transaction either.
- `mark_overdue` does not check the shelter, so a reroute at the same instant can leave the old shelter in the audit row.
- A version conflict on the last retry of a need edit gives `CONTENTION` (503) instead of `STALE_VERSION` (409).
- `ClaimConflictRetry` counts the retries of every transaction, not only of claims.
- Ownership checks read claims and proposals that the ledger then reads again.
- An `Idempotency-Key` of spaces only is accepted, and `claims.py` reads its table name at import.
- The event log says "no longer critical" even if the severity was already normal, and "needs no more" for every van.

**Reroutes and AI**
- If a session's META row expires before its other rows, the reconciler fails and the event ends in its dead-letter queue. A missing shelter row does the same.
- A surplus that fits nowhere can send the same alert again when the reconciler runs again.
- The Bedrock client is built again for each claim. A call that times out keeps its thread until its own 8-second limit.
- The check for other shelters compares first words only, so two shelters with the same first word would reject good answers. The number check ignores minus signs, and trips over digits in a shelter's name.
- `wording.py` has its own list of item words, next to `common/words.py`.
- `haversine_km` does not guard against a rounding error for places on opposite sides of the Earth.

**Storm and local mode**
- A reset during a storm can make the storm's final check fail with an error.
- Local mode: a timer that fires while the server stops can reach the closed database; a failed start cannot be stopped cleanly; a slow forecast holds up other handlers for up to 8 seconds; the lease timers do not retry before the failsafe, as Step Functions does.
- `publish()` creates a new boto3 session for each event.

**Infrastructure and scripts**
- LeaseFn and StormFn may do more with the table than they need to (Scan, DeleteItem). Some functions get table names they do not use.
- No access logs for the API, no overall timeout for the lease workflow, and the reconciler's events may wait up to 6 hours, although a proposal lives for 5 minutes.
- `boto3` is not pinned. `infra/requirements.txt` repeats `requirements-dev.txt`. Nothing uses `config/env.example.json`. `.ruff_cache/` is not in `.gitignore`.
- `scripts/invariants.py --url` needs an address without a slash at the end, has no timeout, and sees only the latest storm. `scripts/storm_http.py` hangs with `--concurrency 0`.

**Web app**
- A slow failed poll can show "Reconnecting…" over a newer board until the next poll. Requests of an old board are not cancelled when a new one starts. Changing the persona restarts polling. The clock offset only ever moves one way.
- The desk's exact-number form closes before the change is saved, so a failure loses what was typed. Its message does not mention a surplus. Cancel loses the keyboard focus. After a version conflict, Undo goes back to the number from before the refresh.
- The map draws all its pins again with every new board. While the story plays on a desktop, its bar can cover the top of the map.
- Only `board()` encodes the ids in its address. Claim retries wait a fixed time. An error without a message shows an empty notice. Malformed live events are not caught.
- Views with a countdown draw themselves twice a second. The text size is fixed at 17 px instead of following the browser's setting. Some decorative signs are read out by screen readers. An invalid date shows as "NaN:NaN". The notices above some buttons have no space below them.
- Small leftovers: `personaName`, the `map` ref in `Map.tsx`, the unused `rationale`, and ESLint comments without ESLint.

**Tests that are missing**
- Web components, `session.tsx`, and stopping or failing in the middle of the story.
- HTTP answers for a successful decline and for each reroute conflict, upper limits, and calls without `X-Actor`.
- `reroute.handler`, the reconciler skipping storm hubs, and that WeatherFn runs without the AI packages.
- CDK: separate packages for the core and the AI function, and who may invoke the reconciler.
- `test_events.py` runs the reconciler by hand while local mode's own may run as well. `test_local.py` waits for real seconds.
