import os

import pytest

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("S3_BUCKET_NAME", "bucket-test")

from app.lambda_handlers import sync_category_tree  # noqa: E402
from app.services import category_tree as ct  # noqa: E402
from app.services.category_tree import ebay, store  # noqa: E402

# A tiny made-up tree (ids are for the tests only, not real eBay ids)
ROWS = [
    {"id": "1", "name": "Clothing, Shoes & Accessories", "parent_id": None, "is_leaf": False},
    {"id": "10", "name": "Men's Clothing", "parent_id": "1", "is_leaf": False},
    {"id": "11", "name": "Shirts", "parent_id": "10", "is_leaf": False},
    {"id": "12", "name": "T-Shirts", "parent_id": "11", "is_leaf": True},
    {"id": "13", "name": "Casual Button-Down Shirts", "parent_id": "11", "is_leaf": True},
    {"id": "14", "name": "Pants", "parent_id": "10", "is_leaf": True},
    {"id": "20", "name": "Women's Clothing", "parent_id": "1", "is_leaf": False},
    {"id": "21", "name": "Tops", "parent_id": "20", "is_leaf": False},
    {"id": "22", "name": "T-Shirts", "parent_id": "21", "is_leaf": True},
    {"id": "30", "name": "Hats", "parent_id": "1", "is_leaf": True},
]
ASPECTS = {"12": [
    {"name": "Size", "required": True, "mode": "SELECTION_ONLY", "values": ["S", "M", "L"]},
    {"name": "Brand", "required": True, "mode": "FREE_TEXT", "values": []},
]}


@pytest.fixture(autouse=True)
def tree():
    store.set_test_data("ebay", ROWS, ASPECTS)
    yield
    store.clear_cache()


def test_get_node_has_full_path_level_and_leaf_flag():
    n = ct.get_node("ebay", "12")
    assert n.path == ("Clothing, Shoes & Accessories", "Men's Clothing", "Shirts", "T-Shirts")
    assert (n.name, n.parent_id, n.level, n.is_leaf) == ("T-Shirts", "11", 4, True)
    assert ct.get_node("ebay", "1").parent_id is None and ct.get_node("ebay", "1").level == 1
    assert ct.get_node("ebay", "11").is_leaf is False
    assert ct.get_node("ebay", "nope") is None


def test_children_and_ancestors():
    assert [c.id for c in ct.children("ebay", "11")] == ["12", "13"]
    assert ct.children("ebay", "12") == []
    assert [a.id for a in ct.ancestors("ebay", "12")] == ["1", "10", "11"]  # root first, node excluded
    assert ct.ancestors("ebay", "1") == []


def test_nothing_stored_means_nothing_found_not_an_error(monkeypatch):
    store.clear_cache()
    store.set_test_data("ebay", [])
    assert ct.get_node("ebay", "12") is None
    assert ct.children("ebay", "1") == [] and ct.search("ebay", "shirt") == []
    assert ct.aspects("ebay", "12") == []
    assert ct.get_node("poshmark", "1") is None  # a marketplace with no data yet


def test_search_ranks_name_matches_and_handles_plurals_and_hyphens():
    names = [n.id for n in ct.search("ebay", "t-shirts")]
    assert set(names[:2]) == {"12", "22"}  # both T-Shirts leaves first
    assert ct.search("ebay", "pant")[0].id == "14"  # "pant" matches "Pants"
    assert ct.search("ebay", "shirts")[0].name in {"Shirts", "T-Shirts"}


def test_search_uses_parent_names_as_a_hint():
    assert ct.search("ebay", "men t-shirt")[0].id == "12"
    assert ct.search("ebay", "women t-shirt")[0].id == "22"


def test_search_can_stay_under_one_node_and_return_only_leaves():
    under_mens = [n.id for n in ct.search("ebay", "shirt", under_id="10")]
    assert "22" not in under_mens and "12" in under_mens
    assert all(n.is_leaf for n in ct.search("ebay", "shirt", leaves_only=True))
    assert "11" in [n.id for n in ct.search("ebay", "shirt")]
    assert ct.search("ebay", "shirt", under_id="30") == []
    assert len(ct.search("ebay", "shirt", limit=1)) == 1


def test_search_with_blank_text_or_no_match_returns_nothing():
    assert ct.search("ebay", "") == [] and ct.search("ebay", "zzzz") == []


def test_aspects_come_back_with_required_mode_and_allowed_values():
    size, brand = ct.aspects("ebay", "12")
    assert (size.name, size.required, size.mode, size.values) == ("Size", True, "SELECTION_ONLY", ("S", "M", "L"))
    assert brand.mode == "FREE_TEXT" and brand.values == ()
    assert ct.aspects("ebay", "14") == []


# ── eBay adapter parsing (response shapes from eBay's docs; confirm against a real response) ──

SUBTREE = {
    "categoryTreeVersion": "131",
    "categorySubtreeNode": {
        "category": {"categoryId": "11450", "categoryName": "Clothing, Shoes & Accessories"},
        "categoryTreeNodeLevel": 1,
        "childCategoryTreeNodes": [
            {"category": {"categoryId": "1059", "categoryName": "Men's Clothing"}, "categoryTreeNodeLevel": 2,
             "childCategoryTreeNodes": [
                 {"category": {"categoryId": "57989", "categoryName": "Pants"}, "categoryTreeNodeLevel": 3,
                  "leafCategoryTreeNode": True}]},
        ],
    },
}


def test_flatten_subtree_makes_flat_rows_with_parents_and_leaf_flags():
    rows = ebay.flatten_subtree(SUBTREE)
    assert rows == [
        {"id": "11450", "name": "Clothing, Shoes & Accessories", "parent_id": None, "is_leaf": False},
        {"id": "1059", "name": "Men's Clothing", "parent_id": "11450", "is_leaf": False},
        {"id": "57989", "name": "Pants", "parent_id": "1059", "is_leaf": True},
    ]


def test_parse_aspects_reads_required_mode_and_values():
    resp = {"aspects": [
        {"localizedAspectName": "Size", "aspectConstraint": {"aspectRequired": True, "aspectMode": "SELECTION_ONLY"},
         "aspectValues": [{"localizedValue": "S"}, {"localizedValue": "M"}]},
        {"localizedAspectName": "Style", "aspectConstraint": {}},
    ]}
    assert ebay.parse_aspects(resp) == [
        {"name": "Size", "required": True, "mode": "SELECTION_ONLY", "values": ["S", "M"]},
        {"name": "Style", "required": False, "mode": "FREE_TEXT", "values": []},
    ]


# ── Sync function ──────────────────────────────────────────────────────────────

@pytest.fixture
def sync(monkeypatch):
    written, existing = {}, set()
    monkeypatch.setattr(ebay, "app_token", lambda: "TOKEN")
    monkeypatch.setattr(ebay, "fetch_subtree", lambda root, token: SUBTREE)
    monkeypatch.setattr(ebay, "fetch_aspects", lambda cid, token: {"aspects": []})
    monkeypatch.setattr(store, "write_json", lambda key, data: written.__setitem__(key, data))
    monkeypatch.setattr(store, "exists", lambda key: key in existing)
    return written, existing


def test_sync_stores_the_tree_and_each_leafs_aspects(sync):
    written, _ = sync
    result = sync_category_tree.handler({}, None)
    assert result["nodes"] == 3 and result["leaves"] == 1 and result["aspects_fetched"] == 1
    assert written["category-trees/ebay/tree.json"]["tree_version"] == "131"
    assert "category-trees/ebay/aspects/57989.json" in written


def test_sync_skips_aspects_already_stored_and_can_be_rerun(sync):
    written, existing = sync
    existing.add("category-trees/ebay/aspects/57989.json")
    result = sync_category_tree.handler({}, None)
    assert result["aspects_fetched"] == 0 and result["aspects_already_stored"] == 1
    assert "category-trees/ebay/aspects/57989.json" not in written


def test_sync_stops_before_the_time_limit_and_reports_what_is_left(sync, monkeypatch):
    monkeypatch.setattr(sync_category_tree, "TIME_BUDGET_SECONDS", -1)
    result = sync_category_tree.handler({}, None)
    assert result["aspects_fetched"] == 0 and result["aspects_remaining"] == 1


def test_sync_refuses_a_marketplace_without_an_adapter(sync):
    assert "error" in sync_category_tree.handler({"marketplace": "poshmark"}, None)
