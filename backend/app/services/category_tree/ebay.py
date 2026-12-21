"""eBay's Taxonomy API: download the apparel part of the category tree and each leaf's item specifics.

Used only by the sync function (never while processing a job). Calls use an application
token (client-credentials grant), so no seller needs to be signed in.

Response shapes, from eBay's Taxonomy API docs (re-check against a real response):
  GET /commerce/taxonomy/v1/category_tree/{tree}/get_category_subtree?category_id=N
      {"categoryTreeId", "categoryTreeVersion",
       "categorySubtreeNode": {"category": {"categoryId", "categoryName"}, "categoryTreeNodeLevel",
                               "leafCategoryTreeNode": true (leaves only), "childCategoryTreeNodes": [...]}}
  GET /commerce/taxonomy/v1/category_tree/{tree}/get_item_aspects_for_category?category_id=N
      {"aspects": [{"localizedAspectName", "aspectConstraint": {"aspectRequired", "aspectMode", ...},
                    "aspectValues": [{"localizedValue"}]}]}
"""
import os

import httpx

BASE = "https://api.ebay.com"
TOKEN_URL = f"{BASE}/identity/v1/oauth2/token"
APP_SCOPE = "https://api.ebay.com/oauth/api_scope"
DEFAULT_TREE_ID = "0"  # the US marketplace's tree
# "Clothing, Shoes & Accessories" in the US tree
APPAREL_ROOTS = ["11450"]


def app_token() -> str:
    resp = httpx.post(
        TOKEN_URL,
        data={"grant_type": "client_credentials", "scope": APP_SCOPE},
        auth=(os.environ["EBAY_APP_ID"], os.environ["EBAY_CERT_ID"]),
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def _get(path: str, params: dict, token: str) -> dict:
    resp = httpx.get(f"{BASE}{path}", params=params, headers={"Authorization": f"Bearer {token}"}, timeout=60)
    resp.raise_for_status()
    return resp.json()


def fetch_subtree(root_id: str, token: str, tree_id: str = DEFAULT_TREE_ID) -> dict:
    return _get(f"/commerce/taxonomy/v1/category_tree/{tree_id}/get_category_subtree",
                {"category_id": root_id}, token)


def fetch_aspects(category_id: str, token: str, tree_id: str = DEFAULT_TREE_ID) -> dict:
    return _get(f"/commerce/taxonomy/v1/category_tree/{tree_id}/get_item_aspects_for_category",
                {"category_id": category_id}, token)


def flatten_subtree(response: dict, parent_id: str | None = None) -> list[dict]:
    """Turn eBay's nested subtree into flat rows: {"id", "name", "parent_id", "is_leaf"}."""
    rows: list[dict] = []

    def walk(node: dict, parent: str | None) -> None:
        cat = node["category"]
        kids = node.get("childCategoryTreeNodes") or []
        rows.append({
            "id": str(cat["categoryId"]),
            "name": cat["categoryName"],
            "parent_id": parent,
            "is_leaf": bool(node.get("leafCategoryTreeNode")) or not kids,
        })
        for kid in kids:
            walk(kid, str(cat["categoryId"]))

    walk(response["categorySubtreeNode"], parent_id)
    return rows


def parse_aspects(response: dict) -> list[dict]:
    """Turn eBay's aspect list into rows: {"name", "required", "mode", "values"}."""
    out = []
    for a in response.get("aspects", []):
        c = a.get("aspectConstraint") or {}
        out.append({
            "name": a["localizedAspectName"],
            "required": bool(c.get("aspectRequired")),
            "mode": c.get("aspectMode", "FREE_TEXT"),
            "values": [v["localizedValue"] for v in a.get("aspectValues", [])],
        })
    return out
