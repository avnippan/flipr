import os

for _key, _value in {
    "EBAY_APP_ID": "x", "EBAY_CERT_ID": "x", "TOKENS_TABLE_NAME": "t",
    "RATE_LIMITS_TABLE_NAME": "r", "BEDROCK_MODEL_ID": "m",
}.items():
    os.environ.setdefault(_key, _value)

import json

import pytest

from app.models.item import CompResult, ItemMetadata, ListingDraft
from app.services.categories import CATEGORY_KEYS, CATEGORIES, infer_category, marketplace_category
from app.services.listing import _build_prompt, _validate_listing, score_listing
from app.services.prompts import examples_for, _EXAMPLE_ITEMS


def _item(**kw):
    base = dict(item_type="graphic tee", category="tops", search_query="q")
    base.update(kw)
    return ItemMetadata(**base)


def _comps():
    return CompResult(
        search_query="q", sample_size=5, low_price=10, median_price=20, high_price=30, suggested_price=19,
    )


def _draft(platform="ebay", **kw):
    base = dict(
        platform=platform, title="A title", description="Nice item.", suggested_price=20,
        category_hint="x", hashtags=[], item_specifics={},
    )
    base.update(kw)
    return ListingDraft(**base)


def test_every_category_has_a_config():
    assert set(CATEGORIES) == set(CATEGORY_KEYS)


def test_every_non_tops_category_has_an_example():
    for key in CATEGORY_KEYS:
        if key not in ("tops", "other"):
            assert key in _EXAMPLE_ITEMS


def test_examples_render_valid_json_listings():
    for key in _EXAMPLE_ITEMS:
        for platform in ("ebay", "poshmark"):
            block = examples_for(platform, key)
            payload = block.split("Listing:\n", 1)[1]
            data = json.loads(payload)
            assert data["platform"] == platform


@pytest.mark.parametrize("item_type,expected", [
    ("wide-leg corduroy pants", "bottoms"),
    ("wool beanie", "headwear"),
    ("denim jacket", "outerwear"),
    ("Nike Air Max 90 sneakers", "footwear"),
    ("graphic tee", "tops"),
    ("mystery object", "other"),
])
def test_infer_category(item_type, expected):
    assert infer_category(item_type) == expected


def test_marketplace_category_uses_item_type_then_category_default():
    assert marketplace_category("hoodie", "tops", "ebay") == "Men's Sweats & Hoodies"
    assert marketplace_category("something odd", "bottoms", "poshmark") == "Men's Jeans"
    assert marketplace_category("anything", "other", "ebay") is None


def test_headwear_prompt_says_size_not_applicable():
    prompt = _build_prompt(_item(item_type="wool beanie", category="headwear"), _comps(), "ebay")
    assert "not applicable" in prompt


def test_missing_size_adds_measurements_for_bottoms_only():
    bottoms = _validate_listing(_draft(), _item(item_type="jeans", category="bottoms"), "ebay")
    assert "waist, inseam, rise" in bottoms.description
    hat = _validate_listing(
        _draft(description="Warm hat. Please check photos for measurements."),
        _item(item_type="beanie", category="headwear"), "ebay",
    )
    assert "measurements" not in hat.description


def test_poshmark_hashtag_padding_follows_category():
    draft = _validate_listing(_draft("poshmark"), _item(item_type="beanie", category="headwear"), "poshmark")
    assert "#hat" in draft.hashtags and "#mensclothing" not in draft.hashtags
    assert len(draft.hashtags) == 5


def test_required_specifics_scored_per_category():
    item = _item(item_type="jeans", category="bottoms", size="32")
    good = _draft(item_specifics={"Brand": "Levi's", "Color": "Blue", "Size": "32", "Material": "Cotton", "Inseam": "30"})
    bad = _draft(item_specifics={"Brand": "Levi's"})
    assert score_listing(good, item, "ebay")["required_specifics"] == 1.0
    assert score_listing(bad, item, "ebay")["required_specifics"] < 0.5


# --- marketplace category tree (stubbed; the real data store is separate) ---

from types import SimpleNamespace  # noqa: E402

from app.services import categories  # noqa: E402


def _node(id_, path, leaf=True):
    return SimpleNamespace(id=id_, name=path[-1], path=path, is_leaf=leaf, parent_id=None, level=len(path))


class _FakeTree:
    NODES = [
        _node("1", ["Men's Clothing", "Jeans"]),
        _node("2", ["Women's Clothing", "Jeans"]),
        _node("3", ["Men's Clothing", "Coats, Jackets & Vests"]),
    ]

    def search(self, marketplace, text, under_id=None, leaves_only=False, limit=10):
        hits = [n for n in self.NODES if text.lower().split()[-1] in n.name.lower()]
        return hits[:limit]

    def aspects(self, marketplace, node_id):
        return [SimpleNamespace(name="Brand", required=True), SimpleNamespace(name="Waist Size", required=True),
                SimpleNamespace(name="Fabric", required=False)]


def test_tree_leaf_is_preferred_over_keyword_rows(monkeypatch):
    monkeypatch.setattr(categories, "_tree", lambda: _FakeTree())
    assert marketplace_category("blue jeans", "bottoms", "ebay") == "Jeans"
    leaf = categories.resolve_leaf("ebay", "blue jeans", "bottoms")
    assert leaf.path[0] == "Men's Clothing"  # preferred root wins the tie


def test_required_specifics_come_from_tree_aspects(monkeypatch):
    monkeypatch.setattr(categories, "_tree", lambda: _FakeTree())
    assert categories.required_specifics("ebay", "Jeans", "bottoms") == ("Brand", "Waist Size")


def test_leaf_status_distinguishes_leaf_unknown_and_missing_tree(monkeypatch):
    monkeypatch.setattr(categories, "_tree", lambda: _FakeTree())
    assert categories.leaf_status("ebay", "Jeans") is True
    assert categories.leaf_status("ebay", "Jeans Unicorn") is None
    monkeypatch.setattr(categories, "_tree", lambda: None)
    assert categories.leaf_status("ebay", "Jeans") is None


def test_without_tree_keyword_rows_still_work(monkeypatch):
    monkeypatch.setattr(categories, "_tree", lambda: None)
    assert marketplace_category("blue jeans", "bottoms", "ebay") == "Men's Jeans"
    assert categories.required_specifics("ebay", "Men's Jeans", "bottoms") == CATEGORIES["bottoms"].required_specifics


def test_tree_lookup_error_falls_back(monkeypatch):
    class Broken:
        def search(self, *a, **k):
            raise RuntimeError("s3 down")
    monkeypatch.setattr(categories, "_tree", lambda: Broken())
    assert marketplace_category("blue jeans", "bottoms", "ebay") == "Men's Jeans"
