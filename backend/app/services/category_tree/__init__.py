"""Each marketplace's real category tree, stored and searchable.

A marketplace organises items in its own tree of categories (eBay: Clothing, Shoes
& Accessories > Men's Clothing > Shirts > T-Shirts). Listings must name a *leaf* of
that tree, and each leaf has its own required "item specifics" (aspects) such as Size.
This module answers questions about the tree without calling the marketplace:

    get_node(marketplace, node_id)            one node, or None
    children(marketplace, node_id)            its direct children
    ancestors(marketplace, node_id)           parents from the root down (the node itself excluded)
    search(marketplace, text, under_id=None)  nodes ranked by how well their name matches
    aspects(marketplace, node_id)             the item specifics a leaf asks for

It reads stored data only (see store.py), so it is safe to call while processing a job.
A marketplace plugs in by adding a module like ebay.py that can fetch and parse its tree.
If nothing has been stored yet, every lookup simply finds nothing.
"""
import re
from dataclasses import dataclass, field

from app.services.category_tree import store


@dataclass(frozen=True)
class Node:
    id: str
    name: str
    parent_id: str | None
    path: tuple[str, ...]  # names from the root, ending with this node's own name
    is_leaf: bool
    level: int  # 1 at a root


@dataclass(frozen=True)
class Aspect:
    name: str
    required: bool
    mode: str  # "SELECTION_ONLY" (only the listed values) or "FREE_TEXT"
    values: tuple[str, ...] = field(default_factory=tuple)


class _Tree:
    """One marketplace's nodes, indexed for fast lookups."""

    def __init__(self, rows: list[dict]):
        self.rows = {r["id"]: r for r in rows}
        self.kids: dict[str, list[str]] = {}
        for r in rows:
            if r.get("parent_id"):
                self.kids.setdefault(r["parent_id"], []).append(r["id"])
        self._nodes: dict[str, Node] = {}

    def node(self, node_id: str) -> Node | None:
        if node_id in self._nodes:
            return self._nodes[node_id]
        row = self.rows.get(node_id)
        if row is None:
            return None
        names, seen, cur = [], set(), row
        while cur is not None and cur["id"] not in seen:  # `seen` guards against a bad cycle in the data
            seen.add(cur["id"])
            names.append(cur["name"])
            cur = self.rows.get(cur.get("parent_id") or "")
        node = Node(row["id"], row["name"], row.get("parent_id"), tuple(reversed(names)),
                    bool(row.get("is_leaf")), len(names))
        self._nodes[node_id] = node
        return node


def _tree(marketplace: str) -> _Tree | None:
    rows = store.load_tree(marketplace)
    if not rows:
        return None
    cached = _TREES.get(marketplace)
    if cached is None or cached[0] is not rows:  # rebuild only when the stored rows were reloaded
        cached = _TREES[marketplace] = (rows, _Tree(rows))
    return cached[1]


_TREES: dict[str, tuple[list[dict], _Tree]] = {}


def get_node(marketplace: str, node_id: str) -> Node | None:
    t = _tree(marketplace)
    return t.node(str(node_id)) if t else None


def children(marketplace: str, node_id: str) -> list[Node]:
    t = _tree(marketplace)
    if not t:
        return []
    return [t.node(c) for c in t.kids.get(str(node_id), [])]


def ancestors(marketplace: str, node_id: str) -> list[Node]:
    t = _tree(marketplace)
    node = t.node(str(node_id)) if t else None
    out: list[Node] = []
    while node is not None and node.parent_id:
        node = t.node(node.parent_id)
        if node is None or node in out:
            break
        out.append(node)
    return list(reversed(out))


def _words(text: str) -> list[str]:
    """Lower-case words with a trailing plural 's' dropped, so "shirts" matches "Shirt"."""
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower().replace("'s", "")):
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") else w)
    return out


def _score(query: list[str], node: Node) -> float:
    name_words = _words(node.name)
    path_words = [w for part in node.path[:-1] for w in _words(part)]
    score = 0.0
    for q in query:
        if q in name_words:
            score += 3
        elif any(w.startswith(q) for w in name_words):
            score += 2
        elif any(q in w for w in name_words):
            score += 1
        elif q in path_words:
            score += 1  # a hint from the parents, like "Men" in Men's Clothing > Shirts
    if score and name_words == query:
        score += 2  # exact name
    return score


def search(marketplace: str, text: str, under_id: str | None = None,
           leaves_only: bool = False, limit: int = 10) -> list[Node]:
    """Best-matching nodes first. `under_id` limits the search to that node's subtree (itself included)."""
    t = _tree(marketplace)
    query = _words(text)
    if not t or not query:
        return []
    scored = []
    for node_id in t.rows:
        node = t.node(node_id)
        if leaves_only and not node.is_leaf:
            continue
        if under_id is not None and str(under_id) not in _chain_ids(t, node):
            continue
        s = _score(query, node)
        if s > 0:
            scored.append((-s, node.level, len(node.name), node.id, node))
    scored.sort(key=lambda x: x[:4])
    return [x[4] for x in scored[:limit]]


def _chain_ids(t: _Tree, node: Node) -> set[str]:
    ids, cur = {node.id}, node
    while cur.parent_id and cur.parent_id not in ids:
        ids.add(cur.parent_id)
        parent = t.node(cur.parent_id)
        if parent is None:
            break
        cur = parent
    return ids


def aspects(marketplace: str, node_id: str) -> list[Aspect]:
    """The item specifics for a category (empty if none are stored for it)."""
    return [
        Aspect(a["name"], bool(a.get("required")), a.get("mode", "FREE_TEXT"), tuple(a.get("values", [])))
        for a in store.load_aspects(marketplace, str(node_id))
    ]
