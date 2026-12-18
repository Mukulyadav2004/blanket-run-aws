# Open questions, with the assumption taken

- **T10, audit:** the task says "audit" without a shape. Assumed: one `AUDIT#<time>#<claim>#<action>` row (entity_type AUDIT) in the session partition, written in the same transaction as the change. The board and the stream router ignore these rows.
- **T10, missing claim:** if the claim no longer exists (for example after a session reset), LeaseFn returns status `GONE` and the workflow ends normally.
