# Open questions, with the assumption taken

- **T10, audit:** the task says "audit" without a shape. Assumed: one `AUDIT#<time>#<claim>#<action>` row (entity_type AUDIT) in the session partition, written in the same transaction as the change. The board and the stream router ignore these rows.
- **T10, missing claim:** if the claim no longer exists (for example after a session reset), LeaseFn returns status `GONE` and the workflow ends normally.
- **T12, publish hook:** it does nothing until T23 adds AppSync Events; a failure in it never fails the record.
- **T12, start of the stream:** the mapping starts at TRIM_HORIZON, so claims made while the first deployment finishes still get a lease.
- **T14, proposal id:** the id is a hash of (sid, claim_id, need.version), as specified. When a target fills up, the reconciler runs again for the same need.version, and that id is taken. Assumed: after n superseded proposals, n is added to the hash, so the first id is unchanged and retries stay deterministic.
- **T14, no repeat:** a claim whose proposal was declined or expired is not proposed again until the shelter desk edits the need again.
- **T14, nothing fits:** if no claim fits the surplus, or no shelter can take a claim, the reconciler only logs a warning. A coordinator alert would belong to T24.
- **T14, overlapping proposals:** quantities of live proposals count as already promised to their target, so two proposals never rely on the same need.
- **T15, who may answer:** any caller can accept or decline a proposal, and pick up or deliver any claim, because the demo has no login. Should these actions require `X-Actor` to match the claim's volunteer?
- **T15, need raised again:** if shelter A asks for blankets again while a proposal is open, the proposal stays valid and the volunteer may still accept it, which leaves A open again.
- **T15, claim already done:** if the claim was delivered, expired or moved before the answer, the proposal becomes SUPERSEDED and the caller gets 409 PROPOSAL_CLOSED.
- **T16, Bedrock mode:** the CDK context defaults to `bedrockMode=free` (Nova Lite in us-east-1) and `aiAvailable=true`. If Bedrock does not answer, every proposal falls back to the template.
- **T16, stricter guards:** beyond the task, the model's text is also rejected if it names any shelter other than the chosen one (even by its first word, and including the shelter the volunteer is leaving), or contains a number that is not the quantity, the open need or the detour. This may cause more fallbacks than expected.
- **T16, time limit:** the 10 seconds cover all claims of one reconcile run together, not each claim. Later claims use the template once the time is spent.
- **T16, kill switch unreadable:** if the SSM parameter cannot be read, AI counts as off.
