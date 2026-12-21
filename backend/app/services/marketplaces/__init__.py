"""The marketplaces Flipr knows about, in one list.

Everything that loops over marketplaces (the landing page's connect step, the
"Listing for" dropdown, the connect and callback routes) reads this registry.
To add a marketplace, add one module in this folder and one entry below.

Two kinds:
  "oauth"      the user signs in on the marketplace and approves Flipr; we store their
               tokens and post through their own account. The module must provide
               is_enabled(), consent_url(state) and exchange_code(code).
  "copy_only"  no official posting API (Poshmark): Flipr shows copy-ready fields, and
               there is nothing to connect.
"""
from dataclasses import dataclass
from types import ModuleType

from app.services.marketplaces import ebay


@dataclass(frozen=True)
class Marketplace:
    id: str
    name: str
    kind: str  # "oauth" or "copy_only"
    adapter: ModuleType | None = None


REGISTRY: dict[str, Marketplace] = {
    "ebay": Marketplace("ebay", "eBay", "oauth", ebay),
    "poshmark": Marketplace("poshmark", "Poshmark", "copy_only"),
}


def get(marketplace_id: str) -> Marketplace | None:
    return REGISTRY.get(marketplace_id)


def is_enabled(m: Marketplace) -> bool:
    return True if m.kind == "copy_only" else bool(m.adapter and m.adapter.is_enabled())


def describe(user_id: str, has_tokens) -> list[dict]:
    """What the browser needs for each marketplace. `has_tokens(user_id, id)` says if the user connected it."""
    out = []
    for m in REGISTRY.values():
        enabled = is_enabled(m)
        connected = m.kind == "oauth" and enabled and has_tokens(user_id, m.id)
        out.append({
            "id": m.id,
            "name": m.name,
            "kind": m.kind,
            "enabled": enabled,
            "connected": connected,
            "can_post": connected,  # posting needs the user's own connected account
        })
    return out
