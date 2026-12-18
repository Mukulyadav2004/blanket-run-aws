# Open questions, with the assumption taken

- **T10, audit:** the task says "audit" without a shape. Assumed: one `AUDIT#<time>#<claim>#<action>` row (entity_type AUDIT) in the session partition, written in the same transaction as the change. The board and the stream router ignore these rows.
- **T10, missing claim:** if the claim no longer exists (for example after a session reset), LeaseFn returns status `GONE` and the workflow ends normally.
- **T12, publish hook:** a failure in it never fails the record.
- **T12, start of the stream:** the mapping starts at TRIM_HORIZON, so claims made while the first deployment finishes still get a lease.
- **T14, proposal id:** the id is a hash of (sid, claim_id, need.version), as specified. When a target fills up, the reconciler runs again for the same need.version, and that id is taken. Assumed: after n superseded proposals, n is added to the hash, so the first id is unchanged and retries stay deterministic.
- **T14, one live proposal per claim:** the id also contains the shelter the claim is going to, so a claim can be rerouted more than once. Each proposal is stored in one transaction that also writes its id on the claim (`latest_proposal`). Of two runs at the same time, only the first to commit proposes; the other leaves the claim alone.
- **T14, no repeat:** a claim whose proposal was declined or expired is not proposed again until the shelter desk edits the need again. A "no", or a claim that was already done, makes the reconciler look once more, so another volunteer on the way there can be asked.
- **T14, nothing fits:** if no claim fits the surplus, or no shelter can take a claim, the reconciler only logs a warning. A coordinator alert would belong to T24.
- **T14, overlapping proposals:** quantities of live proposals count as already promised to their target, so two proposals never rely on the same need.
- **T15, claim already done:** if the claim was delivered, expired or moved before the answer, the proposal becomes SUPERSEDED and the caller gets 409 PROPOSAL_CLOSED.
- **T16, Bedrock mode:** the CDK context defaults to `bedrockMode=free` (Nova Lite in us-east-1) and `aiAvailable=true`. If Bedrock does not answer, every proposal falls back to the template.
- **T16, time limit:** the 10 seconds cover all claims of one reconcile run together, not each claim. Later claims use the template once the time is spent.
- **T16, kill switch:** the stack does not create the SSM parameter `/blanketrun/ai_enabled`, so a deploy can never switch AI back on. While it does not exist, AI is on. The operator switches AI off by creating it: `aws ssm put-parameter --name /blanketrun/ai_enabled --value false --type String --overwrite`. If it cannot be read for any other reason, AI counts as off.
- **CORS:** the deployed web app's address is the CDK context value `webOrigin`. `http://localhost:5173` stays allowed, so the local web app can use the deployed API.
- **T19, "Need met":** it sets the request to what was already delivered. Anything still on the way becomes surplus and is offered elsewhere. The desk can undo it with one tap.
- **T20, simulated claims:** `POST claims` takes an optional `simulated: true`, which the judge console uses for the abandoned pickup. It only adds the SIMULATED tag; the ledger treats the claim like any other. T24 should not send alerts for simulated claims.
- **T20, van:** `PUT needs` takes an optional `cause: "municipal_van"`, which marks the edit as simulated in the event log.
- **T20, need history:** every need edit now writes an AUDIT row in the same transaction. The event log is built from stored rows only.
- **T20, reset:** it puts the same session back to its seed, including the AI toggle. It is not one transaction, so a claim made at the same instant could be lost or leave a counter off. Assumed fine for a one-person demo board; a second reset repairs it.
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
- **T16, stricter guards:** the model may also name the shelter being left. The number check and the check for other shelters stay. `AiFallback` has a `reason` dimension: kill_switch (the operator's switch or the session toggle), timeout, bad_choice, foreign_name, bad_number or error.
