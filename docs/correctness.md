# Why the numbers stay right

Four invariants hold after every action on the ledger. This page gives, for each one, the exact condition in the code, why it holds when many people act at once, and the test that proves it.

The checker is one pure function, `check` in `backend/blanketrun/common/invariants.py`. The tests, the storm, `make invariants` and the Safety tab all use it. Code paths below start at `backend/blanketrun/`, test files are in `backend/tests/`.

## What every section relies on

**One action is one transaction.** Each action sends all its changes in one `TransactWriteItems`. DynamoDB applies all of them or none, and checks each condition against the item as it is at that moment, not as it was when we read it.

**Collisions are retried, refusals are not.** If two transactions touch the same item at the same time, DynamoDB may cancel one with `TransactionConflict`. `ledger/tx.py::transact` then tries again, up to 8 times with random waits, and the conditions are checked afresh each time. If it still collides, the caller gets `503 CONTENTION` and nothing was written. A false condition is final.

**Each action moves quantities, and never creates them:**

| Action | Hub stock | Shelter need | Claim status |
|---|---|---|---|
| Claim | available → reserved | open → pledged | new: `CLAIMED` |
| Pickup | reserved → in transit | | `CLAIMED` → `PICKED_UP` |
| Pickup missed | reserved → available | pledged → open | `CLAIMED` → `EXPIRED` |
| Delivery late | | | `PICKED_UP` → `OVERDUE` |
| Delivery | in transit → delivered | pledged → delivered | `PICKED_UP` or `OVERDUE` → `DELIVERED` |
| Reroute accepted | | first shelter: pledged → open; second: open → pledged | status stays, `shelter_id` changes |
| Desk edits a need | | requested and open change together | |

Tests for the retries: `test_ledger.py::test_conflicts_are_retried` and `test_ledger.py::test_contention_after_the_last_attempt`.

## Invariant 1: stock is conserved and never oversold

> `available_qty + reserved_qty + in_transit_qty + delivered_qty == total_qty`, and each is at least 0

**The condition**, on the hub's stock row in `ledger/claims.py::_transaction`:

```python
"UpdateExpression": "SET available_qty = available_qty - :q, reserved_qty = reserved_qty + :q",
"ConditionExpression": "available_qty >= :q",
```

**Why it holds under concurrency.** The check and the subtraction are the same write, so no claim can slip in between. When 45 claims want 10 blankets, each successful one lowers `available_qty`, and the eleventh finds 0.

The sum cannot change, because each update takes `:q` from one bucket and adds it to another. `total_qty` is written only when a hub is created.

The other buckets cannot go below 0 either. Their quantity is protected by the claim's status, which is checked in the same transaction. Pickup requires:

```python
"#status = :claimed",
```

A claim leaves `CLAIMED` only once, so its quantity leaves `reserved_qty` only once, whether the volunteer or the timer gets there first.

There is deliberately no version check on this row. It would let only one of many simultaneous claims through, even with plenty of stock.

**Tests**
- `test_storm.py::test_default_storm_commits_exactly_the_stock`: 45 claims on 10 blankets give 10 committed and 35 out of stock.
- `test_ledger.py::test_out_of_stock_reports_live_quantity_and_writes_nothing`
- `test_leases.py::test_pickup_wins_the_race_at_the_deadline`: a pickup lands between the timer's read and its write.
- `test_leases.py::test_missed_pickup_returns_the_stock_once`: the timer fires twice.

## Invariant 2: a shelter's open need is always current

> `open_qty == requested_qty - pledged_qty - delivered_qty` (below 0 means surplus)

A ConditionExpression cannot calculate, so `open_qty` is stored, and every write that changes one side changes the other.

**The conditions.** A claim, in `ledger/claims.py::_transaction`:

```python
"UpdateExpression": "SET pledged_qty = pledged_qty + :q, open_qty = open_qty - :q",
"ConditionExpression": "open_qty >= :q",
```

A desk edit, in `ledger/needs.py::_transaction`:

```python
"UpdateExpression": "SET requested_qty = :r, open_qty = :o, version = :next, updated_at = :at",
"ConditionExpression": "pledged_qty = :p AND delivered_qty = :d AND version = :v",
```

**Why it holds under concurrency.** Claims, expiries and reroutes shift the same `:q` between `pledged_qty` and `open_qty` in one update. A delivery moves `:q` from `pledged_qty` to `delivered_qty`, so `open_qty` stays as it is.

A desk edit is different: `open_qty` is calculated in Python from numbers read earlier. Claims change `pledged_qty` without raising `version`, so a version check alone would miss them. The condition therefore names every value that went into the calculation. If any of them moved, `set_need` reads again and starts over, up to 5 more times.

**Tests**
- `test_needs.py::test_a_claim_in_between_is_not_lost`: a claim lands between the read and the write.
- `test_needs.py::test_stale_version_reports_live_numbers_and_writes_nothing`
- `test_needs.py::test_need_met_mid_route_becomes_surplus`
- `test_ledger.py::test_need_filled_reports_live_quantity_and_writes_nothing`

## Invariant 3: the hub's counters match the claims

> Per hub and item: the `CLAIMED` quantities add up to `reserved_qty`, and the `PICKED_UP` and `OVERDUE` quantities add up to `in_transit_qty`

**The conditions.** A new claim is stored only if it does not exist yet, in the transaction that reserves the stock (`ledger/claims.py::_transaction`):

```python
"ConditionExpression": "attribute_not_exists(PK)",
```

Pickup, in `ledger/deliveries.py::pickup`:

```python
"#status = :claimed",
```

A missed pickup, in `ledger/leases.py::expire_pickup`:

```python
"#status = :claimed AND shelter_id = :shelter",
```

A late delivery, in `ledger/leases.py::mark_overdue`:

```python
"#status = :picked_up",
```

A delivery, in `ledger/deliveries.py::deliver`:

```python
"#status IN (:picked_up, :overdue) AND shelter_id = :shelter",
```

**Why it holds under concurrency.** The status and the counter change in the same transaction. Two actions on one claim both name the status they start from, so after the first commits, the other's condition is false and its counter change is cancelled with it. `mark_overdue` moves no stock, because `PICKED_UP` and `OVERDUE` count towards the same bucket.

A repeated request cannot create a second claim either. Powertools Idempotency stores the first answer under `[sid, actor, idem_key]` and returns it again. A refused claim leaves no record, so it can be retried with the same key.

**Tests**
- `test_ledger.py::test_pickup_then_deliver`
- `test_ledger.py::test_wrong_state_changes_nothing`: a second pickup and a second delivery write nothing.
- `test_leases.py::test_late_delivery_is_overdue_but_never_restocked`
- `test_ledger.py::test_replay_returns_the_same_claim_and_deducts_nothing`

## Invariant 4: a shelter's pledges match the claims on their way

> Per shelter and item: the `CLAIMED`, `PICKED_UP` and `OVERDUE` quantities add up to `pledged_qty`

**The conditions.** Accepting a reroute, in `ledger/reroutes.py::accept`, is one transaction with four conditions. The first shelter must still have the whole quantity to spare (`:surplus` is minus the quantity):

```python
condition="open_qty <= :surplus",
```

The second shelter must still need all of it:

```python
condition="open_qty >= :q"
```

The claim must still be on its way to the first shelter:

```python
"#status IN (:claimed, :picked_up, :overdue) AND shelter_id = :source",
```

And the question must still be open (`ledger/reroutes.py::_answer`):

```python
"#status = :proposed AND expires_at > :now",
```

**Why it holds under concurrency.** The claim's `shelter_id` and both pledges change together or not at all, so a claim never counts for two shelters, or for none. Accepting twice fails on the fourth condition.

Delivery and expiry take a quantity off a shelter's pledge, and they read the claim first to learn which shelter. If a reroute commits in between, that shelter is the wrong one. This is why both also check `shelter_id = :shelter`: the transaction is cancelled, and the next try sees the new shelter.

**Tests**
- `test_reroutes.py::test_accept_moves_the_pledge_from_a_to_b`
- `test_reroutes.py::test_accepting_twice_moves_it_once`
- `test_reroutes.py::test_target_filled_looks_for_another_shelter`
- `test_reroutes.py::test_a_surplus_that_is_gone_or_too_small_keeps_the_claim`
- `test_ledger.py::test_deliver_refuses_if_the_claim_was_rerouted_in_between`
- `test_leases.py::test_a_claim_that_moved_shelter_in_between_is_tried_again`

## Can the checker fail?

Yes, and that is tested. `test_scenario.py::test_breaking_one_value_fails_the_right_invariant` changes one value at a time and expects exactly the matching invariants to fail. `test_scenario.py::test_negative_bucket_fails_even_when_the_total_matches` covers a negative bucket that a plain sum would hide.

## What this does not prove

- **Real contention.** The tests use moto, an in-memory DynamoDB, behind a lock that lets one call through at a time. The storm test proves the outcome, not DynamoDB's behaviour under load. Conflicts are injected, and races are staged by running one action between another's read and write.
- **A reset is not one transaction.** A claim made at the same instant as "Reset the board" could be lost or leave a counter off. A second reset repairs it.
- **A read can be in between.** A query can see half of a transaction that commits meanwhile. The board therefore reads up to three times before it reports a failed check (`test_api.py::test_the_board_looks_again_before_it_says_that_stock_is_lost`).
