"""Items in plain words."""

ITEMS = {
    "BLANKET_WOOL": ("blanket", "blankets"),
    "JACKET_ADULT": ("jacket", "jackets"),
    "JACKET_CHILD": ("kids’ jacket", "kids’ jackets"),
}


def item_word(sku: str, qty: int) -> str:
    one, many = ITEMS.get(sku, ("item", "items"))
    return one if qty == 1 else many


def amount(qty: int, sku: str) -> str:
    return f"{qty} {item_word(sku, qty)}"
