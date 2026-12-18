class LedgerError(Exception):
    """A ledger action was refused. Nothing was written."""

    code = "LEDGER"
    message = "The action was refused."

    def __init__(self, live: dict | None = None):
        super().__init__(self.message)
        self.live = live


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
