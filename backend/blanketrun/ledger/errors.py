class LedgerError(Exception):
    """A ledger action was refused. Nothing was written."""

    code = "LEDGER"
    message = "The action was refused."

    def __init__(self, live: dict | None = None, conflicts: int = 0):
        super().__init__(self.message)
        self.live = live
        self.conflicts = conflicts  # transaction conflicts met before the refusal


class OutOfStock(LedgerError):
    code = "OUT_OF_STOCK"
    message = "The hub does not have enough stock left."


class NeedFilled(LedgerError):
    code = "NEED_FILLED"
    message = "The shelter does not need that many any more."


class UnknownItem(LedgerError):
    code = "UNKNOWN_ITEM"
    message = "This hub or shelter does not handle that item."


class Contention(LedgerError):
    code = "CONTENTION"
    message = "Too many people are updating this item. Try again."


class KeyRequired(LedgerError):
    code = "KEY_REQUIRED"
    message = "The Idempotency-Key header is required."


class ClaimNotFound(LedgerError):
    code = "CLAIM_NOT_FOUND"
    message = "There is no such claim in this session."


class LeaseExpired(LedgerError):
    code = "LEASE_EXPIRED"
    message = "The pickup time ran out, and the stock went back on the board."


class BadState(LedgerError):
    code = "BAD_STATE"
    message = "The claim's current status does not allow this."


class StaleVersion(LedgerError):
    code = "STALE_VERSION"
    message = "Someone else updated this need first. Check the latest numbers."


class NotYourClaim(LedgerError):
    code = "NOT_YOUR_CLAIM"
    message = "Only the volunteer who made this claim can do that."


class SurplusGone(LedgerError):
    code = "SURPLUS_GONE"
    message = "The first shelter needs these again. Keep going as planned."


class ProposalNotFound(LedgerError):
    code = "PROPOSAL_NOT_FOUND"
    message = "There is no such reroute proposal in this session."


class ProposalClosed(LedgerError):
    code = "PROPOSAL_CLOSED"
    message = "This proposal was already answered, or it has expired."


class TargetFilled(LedgerError):
    code = "TARGET_FILLED"
    message = "That shelter filled up in the meantime. Looking for another one."
