"""Per-category rules for listings.

One place decides, for each kind of clothing, which marketplace category to
use, whether a size is expected, which measurements a buyer needs, and which
item specifics a good listing must have. The vision step labels each item with
one of these category keys, and listing generation, post-processing, scoring
and the few-shot examples all read the same table.

To support a new kind of item, add a CategoryConfig here (and an example for it
in prompts.py). Nothing else needs to know about the new category.
"""

from dataclasses import dataclass

import structlog

logger = structlog.get_logger(__name__)

# Keys the vision model may return. "other" is the safe fallback.
CATEGORY_KEYS = (
    "tops",
    "bottoms",
    "outerwear",
    "dresses",
    "footwear",
    "headwear",
    "accessories",
    "other",
)


@dataclass(frozen=True)
class CategoryConfig:
    key: str
    label: str
    # Is a size normally printed on this kind of item and expected in the listing?
    sized: bool
    # What a buyer needs measured when the size is missing, in plain words.
    measurements: tuple[str, ...]
    # Item-specific keys an eBay listing should contain for this category.
    required_specifics: tuple[str, ...]
    # Poshmark hashtags used to pad up to five, most useful first.
    fallback_hashtags: tuple[str, ...]
    # (keyword in item_type, eBay category, Poshmark category), checked in order.
    # The first row is also the default for the whole category.
    category_rows: tuple[tuple[str, str, str], ...]
    # Names of the top-level nodes in each marketplace's category tree that this
    # category lives under, most preferred first. Used to pick the right leaf
    # when the stored tree is available.
    tree_roots: tuple[str, ...] = ()

    def measurement_note(self) -> str:
        """Sentence added to a description when the size is unknown."""
        if not self.measurements:
            return ""
        return "Size tag not visible. Please see photos for measurements (" + ", ".join(self.measurements) + ")."


CATEGORIES: dict[str, CategoryConfig] = {
    "tops": CategoryConfig(
        key="tops",
        label="Tops (tees, shirts, sweaters, hoodies)",
        sized=True,
        measurements=("chest pit to pit", "length"),
        required_specifics=("Brand", "Color", "Size", "Material"),
        fallback_hashtags=("#thrifted", "#gentlyused", "#mensclothing", "#vintagestyle", "#unisex"),
        category_rows=(
            ("graphic tee", "Men's T-Shirts", "Men's T-Shirts"),
            ("t-shirt", "Men's T-Shirts", "Men's T-Shirts"),
            ("tee", "Men's T-Shirts", "Men's T-Shirts"),
            ("raglan", "Men's T-Shirts", "Men's T-Shirts"),
            ("crewneck", "Men's T-Shirts", "Men's T-Shirts"),
            ("polo", "Men's Casual Shirts", "Men's Shirts"),
            ("button", "Men's Casual Shirts", "Men's Shirts"),
            ("flannel", "Men's Casual Shirts", "Men's Shirts"),
            ("shirt", "Men's Casual Shirts", "Men's Shirts"),
            ("hoodie", "Men's Sweats & Hoodies", "Men's Sweatshirts & Hoodies"),
            ("sweatshirt", "Men's Sweats & Hoodies", "Men's Sweatshirts & Hoodies"),
            ("sweater", "Men's Sweaters", "Men's Sweaters"),
            ("cardigan", "Men's Sweaters", "Men's Sweaters"),
        ),
        tree_roots=("Men's Clothing", "Women's Clothing"),
    ),
    "bottoms": CategoryConfig(
        key="bottoms",
        label="Bottoms (jeans, pants, shorts, skirts)",
        sized=True,
        measurements=("waist", "inseam", "rise"),
        required_specifics=("Brand", "Color", "Size", "Material", "Inseam"),
        fallback_hashtags=("#thrifted", "#gentlyused", "#mensclothing", "#vintagestyle", "#unisex"),
        category_rows=(
            ("jeans", "Men's Jeans", "Men's Jeans"),
            ("denim", "Men's Jeans", "Men's Jeans"),
            ("shorts", "Men's Shorts", "Men's Shorts"),
            ("skirt", "Women's Skirts", "Women's Skirts"),
            ("pants", "Men's Pants", "Men's Pants"),
            ("trousers", "Men's Pants", "Men's Pants"),
            ("chino", "Men's Pants", "Men's Pants"),
            ("cargo", "Men's Pants", "Men's Pants"),
        ),
        tree_roots=("Men's Clothing", "Women's Clothing"),
    ),
    "outerwear": CategoryConfig(
        key="outerwear",
        label="Outerwear (jackets, coats, vests)",
        sized=True,
        measurements=("chest pit to pit", "length", "sleeve length"),
        required_specifics=("Brand", "Color", "Size", "Material"),
        fallback_hashtags=("#thrifted", "#gentlyused", "#mensclothing", "#outerwear", "#layers"),
        category_rows=(
            ("vest", "Men's Vests", "Men's Vests"),
            ("jacket", "Men's Coats, Jackets & Vests", "Men's Jackets & Coats"),
            ("coat", "Men's Coats, Jackets & Vests", "Men's Jackets & Coats"),
            ("puffer", "Men's Coats, Jackets & Vests", "Men's Jackets & Coats"),
            ("parka", "Men's Coats, Jackets & Vests", "Men's Jackets & Coats"),
            ("windbreaker", "Men's Coats, Jackets & Vests", "Men's Jackets & Coats"),
        ),
        tree_roots=("Men's Clothing", "Women's Clothing"),
    ),
    "dresses": CategoryConfig(
        key="dresses",
        label="Dresses and jumpsuits",
        sized=True,
        measurements=("bust", "waist", "length"),
        required_specifics=("Brand", "Color", "Size", "Material", "Dress Length"),
        fallback_hashtags=("#thrifted", "#gentlyused", "#womensclothing", "#vintagestyle", "#dress"),
        category_rows=(
            ("jumpsuit", "Women's Jumpsuits & Rompers", "Women's Jumpsuits & Rompers"),
            ("dress", "Women's Dresses", "Women's Dresses"),
        ),
        tree_roots=("Women's Clothing",),
    ),
    "footwear": CategoryConfig(
        key="footwear",
        label="Shoes and boots",
        sized=True,
        measurements=("insole length",),
        required_specifics=("Brand", "Color", "US Shoe Size", "Style"),
        fallback_hashtags=("#thrifted", "#gentlyused", "#shoes", "#vintagestyle", "#unisex"),
        category_rows=(
            ("sneaker", "Men's Athletic Shoes", "Men's Sneakers"),
            ("boot", "Men's Boots", "Men's Boots"),
            ("loafer", "Men's Casual Shoes", "Men's Shoes"),
            ("sandal", "Men's Sandals", "Men's Sandals"),
            ("shoe", "Men's Casual Shoes", "Men's Shoes"),
        ),
        tree_roots=("Men's Shoes", "Women's Shoes"),
    ),
    "headwear": CategoryConfig(
        key="headwear",
        label="Hats, caps and beanies",
        sized=False,
        measurements=(),
        required_specifics=("Brand", "Color", "Material"),
        fallback_hashtags=("#thrifted", "#gentlyused", "#hat", "#vintagestyle", "#unisex"),
        category_rows=(
            ("beanie", "Men's Hats", "Men's Hats"),
            ("cap", "Men's Hats", "Men's Hats"),
            ("hat", "Men's Hats", "Men's Hats"),
        ),
        tree_roots=("Men's Accessories", "Women's Accessories"),
    ),
    "accessories": CategoryConfig(
        key="accessories",
        label="Accessories (scarves, belts, bags, gloves)",
        sized=False,
        measurements=("length", "width"),
        required_specifics=("Brand", "Color", "Material"),
        fallback_hashtags=("#thrifted", "#gentlyused", "#accessories", "#vintagestyle", "#unisex"),
        category_rows=(
            ("scarf", "Men's Scarves & Wraps", "Men's Scarves"),
            ("belt", "Men's Belts", "Men's Belts"),
            ("bag", "Handbags & Purses", "Bags"),
            ("glove", "Men's Gloves & Mittens", "Men's Gloves"),
        ),
        tree_roots=("Men's Accessories", "Women's Accessories"),
    ),
    "other": CategoryConfig(
        key="other",
        label="Anything else",
        sized=False,
        measurements=(),
        required_specifics=("Brand", "Color"),
        fallback_hashtags=("#thrifted", "#gentlyused", "#vintagestyle", "#unisex", "#preloved"),
        category_rows=(),
    ),
}


def get_category(key: str | None) -> CategoryConfig:
    """Config for a category key. Unknown or missing keys fall back to 'other'."""
    return CATEGORIES.get(key or "other", CATEGORIES["other"])


def marketplace_category(item_type: str, category_key: str | None, platform: str) -> str | None:
    """Marketplace category name for an item, or None to keep the model's own hint.

    A keyword in the item type wins (so 'denim jacket' is outerwear's jacket row
    only when the vision step labelled it outerwear). If no keyword matches, the
    first row of the category is the default.
    """
    leaf = resolve_leaf(platform, item_type, category_key)
    if leaf is not None:
        return leaf.name
    cfg = get_category(category_key)
    if not cfg.category_rows:
        return None
    column = 2 if platform == "poshmark" else 1
    item_type = (item_type or "").lower()
    for row in cfg.category_rows:
        if row[0] in item_type:
            return row[column]
    return cfg.category_rows[0][column]


def infer_category(item_type: str) -> str:
    """Guess a category key from the item type words. Used when the vision
    model leaves the category as 'other' or omits it. Returns 'other' if
    nothing matches. Checks the more specific categories first."""
    item_type = (item_type or "").lower()
    for key in ("footwear", "headwear", "accessories", "dresses", "outerwear", "bottoms", "tops"):
        if any(row[0] in item_type for row in CATEGORIES[key].category_rows):
            return key
    return "other"


# ---------------------------------------------------------------------------
# Marketplace category trees
#
# The real category hierarchy for each marketplace lives in
# app.services.category_tree (stored data, no network calls). Everything below
# works when that module is missing or its data is empty: lookups then return
# nothing and the keyword rows above are used instead.
# ---------------------------------------------------------------------------


def _tree():
    """The category_tree module, or None if it is not available."""
    try:
        from app.services import category_tree
    except ImportError:
        return None
    return category_tree


def _safe(call, default):
    """Run a tree lookup; a lookup failure must never fail a listing."""
    try:
        return call()
    except Exception as exc:  # noqa: BLE001 - stored-data lookup, fall back quietly
        logger.warning("category_tree_lookup_failed", error=str(exc))
        return default


def resolve_leaf(marketplace: str, item_type: str, category_key: str | None):
    """Best leaf node in the marketplace tree for this item, or None.

    Searches leaves by the item type and keeps the first result under one of the
    category's preferred roots, in preference order.
    """
    tree = _tree()
    cfg = get_category(category_key)
    if tree is None or not cfg.tree_roots or not item_type:
        return None
    nodes = _safe(lambda: tree.search(marketplace, item_type, leaves_only=True, limit=20), [])
    for root in cfg.tree_roots:
        for node in nodes:
            if node.path and node.path[0] == root:
                return node
    return None


def find_leaf(marketplace: str, category_name: str):
    """The leaf node whose name is exactly category_name, or None if unknown."""
    tree = _tree()
    if tree is None or not category_name:
        return None
    nodes = _safe(lambda: tree.search(marketplace, category_name, leaves_only=True, limit=20), [])
    return next((n for n in nodes if n.name.lower() == category_name.lower()), None)


def leaf_status(marketplace: str, category_name: str) -> bool | None:
    """True if category_name is a leaf in the marketplace tree, False if the tree
    has data but no such leaf, None if there is no tree data to judge by."""
    tree = _tree()
    if tree is None or not category_name:
        return None
    if find_leaf(marketplace, category_name) is not None:
        return True
    any_nodes = _safe(lambda: tree.search(marketplace, category_name, limit=1), [])
    return False if any_nodes else None


def required_specifics(marketplace: str, category_name: str, category_key: str | None) -> tuple[str, ...]:
    """Required item-specific names. From the marketplace's own aspects for the
    chosen leaf when known, otherwise this category's built-in list."""
    tree = _tree()
    node = find_leaf(marketplace, category_name)
    if tree is not None and node is not None:
        aspects = _safe(lambda: tree.aspects(marketplace, node.id), [])
        names = tuple(a.name for a in aspects if a.required)
        if names:
            return names
    return get_category(category_key).required_specifics
