"""The session's event log, in plain sentences, worked out from what the ledger stored."""

from collections import defaultdict

from blanketrun.common.store import public_row
from blanketrun.common.words import amount, item_word
from blanketrun.storm.ids import is_storm_place

MOST = 40
MUNICIPAL_VAN = "municipal_van"
# Times are whole seconds. Within the same second, things are told in the order they can happen.
ORDER = ("storm", "need", "claim", "pickup", "reroute", "answer", "delivery", "expired", "late", "alert")


def build_events(items: list[dict], volunteers: list[dict], now: str) -> list[dict]:
    """Return the latest events, newest first: {id, at, kind, text, simulated}."""
    rows = defaultdict(list)
    for item in items:
        rows[item["entity_type"]].append({**public_row(item), "id": item["SK"].split("#", 1)[-1]})
    people = {person["id"]: person["name"] for person in volunteers}
    shelters = {row["id"]: row["name"] for row in rows["SHELTER"]}
    log = _Log(people, shelters)

    for storm in rows["STORM_RUN"]:
        log.storm(storm)
    log.storm_expiries([row for row in rows["AUDIT"] if is_storm_place(row.get("hub_id", ""))])
    for claim in rows["CLAIM"]:
        if not is_storm_place(claim["hub_id"]):
            moves = [r for r in rows["REROUTE"] if r["claim_id"] == claim["id"] and r["status"] == "ACCEPTED"]
            log.claim(claim, sorted(moves, key=lambda move: move["answered_at"]))
    for row in rows["AUDIT"]:
        if not is_storm_place(row.get("hub_id", "")):
            log.audit(row)
    simulated = {claim["id"] for claim in rows["CLAIM"] if claim["simulated"]}
    for proposal in rows["REROUTE"]:
        log.reroute(proposal, proposal["claim_id"] in simulated, now)

    log.events.sort(key=lambda event: (event["at"], ORDER.index(event["kind"]), event["id"]), reverse=True)
    return _without_repeats(log.events)[:MOST]


def _without_repeats(events: list[dict]) -> list[dict]:
    """Of lines in a row that say the same, keep the newest."""
    kept: list[dict] = []
    for event in events:
        if not kept or kept[-1]["text"] != event["text"]:
            kept.append(event)
    return kept


class _Log:
    def __init__(self, people: dict[str, str], shelters: dict[str, str]):
        self.people, self.shelters = people, shelters
        self.events: list[dict] = []

    def add(self, id: str, at: str, kind: str, text: str, simulated: bool = False) -> None:
        self.events.append({"id": f"{id}:{kind}", "at": at, "kind": kind, "text": text, "simulated": simulated})

    def person(self, id: str) -> str:
        return self.people.get(id, "A volunteer")

    def shelter(self, id: str) -> str:
        return self.shelters.get(id, "a shelter")

    def storm(self, run: dict) -> None:
        text = (
            f"{run['unique']} volunteers reached for {amount(run['stock'], 'BLANKET_WOOL')} at once. "
            f"{run['committed']} got one, {run['out_of_stock']} were told there was nothing left"
        )
        self.add(run["id"], run["created_at"], "storm", text, True)

    def storm_expiries(self, audits: list[dict]) -> None:
        """One line per storm, not one per claim."""
        by_hub = defaultdict(list)
        for row in audits:
            if row["action"] == "LEASE_EXPIRED":
                by_hub[row["hub_id"]].append(row)
        for hub, rows in by_hub.items():
            back = amount(sum(row["qty"] for row in rows), rows[0]["sku"])
            text = f"Nobody picked up the storm’s blankets — {back} back at the storm hub"
            self.add(hub, max(row["at"] for row in rows), "expired", text, True)

    def claim(self, claim: dict, moves: list[dict]) -> None:
        who, what = self.person(claim["volunteer_id"]), amount(claim["qty"], claim["sku"])
        simulated = claim["simulated"]

        def target(at: str) -> str:
            """Where the claim was heading at that moment."""
            later = [move["from_shelter"] for move in moves if move["answered_at"] >= at]
            return self.shelter(later[0] if later else claim["shelter_id"])

        created, picked_up, delivered = claim["created_at"], claim.get("picked_up_at"), claim.get("delivered_at")
        if "lease_expires_at" in claim:  # the seeded delivery starts on the road
            self.add(claim["id"], created, "claim", f"{who} claimed {what} for {target(created)}", simulated)
        else:
            picked_up = created
        if picked_up:
            text = f"{who} picked up {what} for {target(picked_up)}"
            self.add(claim["id"], picked_up, "pickup", text, simulated)
        if delivered:
            text = f"{who} delivered {what} to {self.shelter(claim['shelter_id'])}"
            self.add(claim["id"], delivered, "delivery", text, simulated)

    def audit(self, row: dict) -> None:
        if row["action"] == "NEED_SET":
            self.need(row)
            return
        who, what = self.person(row["volunteer_id"]), amount(row["qty"], row["sku"])
        kind, text = {
            "LEASE_EXPIRED": ("expired", f"{who}’s pickup expired — {what} back on the board"),
            "DELIVERY_OVERDUE": ("late", f"{who} is late with {what} for {self.shelter(row['shelter_id'])}"),
            "LEASE_FAILED": ("alert", f"The timer for {who}’s {what} failed. Please check on {who}"),
        }[row["action"]]
        self.add(row["id"], row["at"], kind, text, row["simulated"])

    def need(self, row: dict) -> None:
        where, what = self.shelter(row["shelter_id"]), amount(row["requested_qty"], row["sku"])
        if row.get("cause") == MUNICIPAL_VAN:
            text = f"Municipal van arrived at {where}. It needs no more {item_word(row['sku'], 2)}"
        elif row["requested_qty"] != row["previous_qty"]:
            text = f"{where} changed its need from {row['previous_qty']} to {what}"
        elif row.get("severity"):
            text = f"{where} is {'now' if row['severity'] == 'CRITICAL' else 'no longer'} critical"
        else:
            text = f"{where} checked its numbers. They are still right"
        self.add(row["id"], row["at"], "need", text, row["simulated"])

    def reroute(self, proposal: dict, simulated: bool, now: str) -> None:
        who, what = self.person(proposal["volunteer_id"]), amount(proposal["qty"], proposal["sku"])
        source, target = self.shelter(proposal["from_shelter"]), self.shelter(proposal["to_shelter"])
        text = f"{source} has enough, so {who} was asked to take {what} to {target}"
        self.add(proposal["id"], proposal["created_at"], "reroute", text, simulated)

        status, answered = proposal["status"], proposal.get("answered_at")
        if status == "ACCEPTED":
            self.add(proposal["id"], answered, "answer", f"{who} said yes. {what} now going to {target}", simulated)
        elif status == "DECLINED":
            self.add(proposal["id"], answered, "answer", f"{who} said no and keeps going to {source}", simulated)
        elif status == "PROPOSED" and proposal["expires_at"] <= now:
            text = f"{who} didn’t answer in time and keeps going to {source}"
            self.add(proposal["id"], proposal["expires_at"], "answer", text, simulated)
