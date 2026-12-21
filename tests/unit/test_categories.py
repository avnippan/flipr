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
