"""Turn the size our vision step wrote into a size value eBay accepts.

For most clothing categories eBay only accepts sizes from a fixed list per
category (anything else fails with error 25129). Flipr's vision step writes free
text such as "Large", "X-Large", "2X" or "See measurements in photos".

map_size() returns eBay's own spelling of the matching allowed value, or None
when nothing matches. None means "ask the user", never "guess": a wrong size on
a live listing is worse than asking.

Not wired into posting yet. A later PR passes in the allowed list that eBay's
Taxonomy API returns for the item's category. DEFAULT_ALLOWED is only the
fallback when that list is not available.
"""
import re

DEFAULT_ALLOWED = ["XXS", "XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL", "5XL"]

# Words people and labels use -> the short letter code.
_WORDS = {
    "EXTRA EXTRA SMALL": "XXS", "XX SMALL": "XXS", "XXSMALL": "XXS",
    "EXTRA SMALL": "XS", "X SMALL": "XS", "XSMALL": "XS",
    "SMALL": "S", "MEDIUM": "M", "LARGE": "L",
    "EXTRA LARGE": "XL", "X LARGE": "XL", "XLARGE": "XL",
    "EXTRA EXTRA LARGE": "2XL", "XX LARGE": "2XL", "XXLARGE": "2XL", "XXL": "2XL", "2X": "2XL",
    "XXX LARGE": "3XL", "XXXL": "3XL", "3X": "3XL",
    "XXXX LARGE": "4XL", "XXXXL": "4XL", "4X": "4XL",
    "5X": "5XL", "XXXXXL": "5XL",
}


_ONE_SIZE = {"ONE SIZE", "OS", "OSFA", "ONE SIZE FITS ALL", "ONESIZE", "O/S"}


def canonical(raw: str | None) -> str | None:
    """Normalise a size to a comparable key, or None if it is not a single clear size.

    "x-large" -> "XL", " 2x " -> "2XL", "M/L" -> None (a range is not one size).
    """
    if not raw:
        return None
    text = re.sub(r"[-_]+", " ", raw.upper().strip())
    text = re.sub(r"\s+", " ", text)
    if text == "O/S":
        return "ONE SIZE"
    if "/" in text or re.search(r"\b(TO|OR)\b", text):  # ranges like M/L, S to M
        return None
    text = text.removeprefix("SIZE ").strip()
    if text in _WORDS:
        return _WORDS[text]
    if text in _ONE_SIZE:  # hats, scarves, belts, bags
        return "ONE SIZE"
    if re.fullmatch(r"(XXS|XS|S|M|L|XL|[2-5]XL)", text):
        return text
    if re.fullmatch(r"\d{1,2}(\.\d)?( ?[XW] ?\d{2})?", text):  # 10, 10.5, 34x32
        return text.replace(" ", "")
    return None


def map_size(raw: str | None, allowed: list[str] | None = None) -> str | None:
    """Return the allowed value that matches `raw`, in eBay's spelling, or None."""
    key = canonical(raw)
    if key is None:
        return None
    for value in (allowed if allowed is not None else DEFAULT_ALLOWED):
        if canonical(value) == key:
            return value
    return None
