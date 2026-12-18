# Open questions, with the assumption taken

- **T10, audit:** the task says "audit" without a shape. Assumed: one `AUDIT#<time>#<claim>#<action>` row (entity_type AUDIT) in the session partition, written in the same transaction as the change. The board and the stream router ignore these rows.
- **T10, missing claim:** if the claim no longer exists (for example after a session reset), LeaseFn returns status `GONE` and the workflow ends normally.
- **T12, reconcile trigger:** ReconcilerFn arrives in T14. Until `RECONCILER_FUNCTION` is set, the router logs the surplus instead of invoking anything.
- **T12, publish hook:** it does nothing until T23 adds AppSync Events; a failure in it never fails the record.
- **T12, start of the stream:** the mapping starts at TRIM_HORIZON, so claims made while the first deployment finishes still get a lease.
