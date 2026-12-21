"""All LLM prompt text lives here, with an explicit version for each prompt.

Rules for editing this file:
- Any change to prompt wording or examples means bumping that prompt's entry
  in PROMPT_VERSIONS. The version is saved with every job result so a listing
  can be traced back to the exact prompt that produced it.
- Format: "<name>-v<number>". Bump by hand; keep it a plain string.
"""

PROMPT_VERSIONS = {
    "vision": "vision-v3",
    "listing_poshmark": "listing-poshmark-v3",
    "listing_ebay": "listing-ebay-v2",
}


VISION_PROMPT = """
You are an expert thrift reseller and brand authenticator with deep knowledge of secondhand market pricing.

Analyze this image and extract structured item metadata for resale listing generation.
The item can be any apparel or wearable accessory: tops, bottoms, outerwear, dresses, shoes,
hats, scarves, bags, belts, and so on. Do not assume it is a shirt.

Rules:
- brand: Look carefully for logos, tags, stitching, hardware. Return null if not visible — do not guess.
- category: Pick the one best fit. tops = tees, shirts, sweaters, hoodies. bottoms = jeans, pants,
  shorts, skirts. outerwear = jackets, coats, vests. dresses = dresses and jumpsuits. footwear =
  shoes and boots. headwear = hats, caps, beanies. accessories = scarves, belts, bags, gloves.
  other = anything that fits none of these.
- item_type: Be specific. "denim jacket" not "jacket". "graphic tee" not "shirt".
  "wide-leg corduroy pants" not "pants". "wool beanie" not "hat". "plaid wool scarf" not "scarf".
- condition: Assess based on visible wear, stains, fading, damage. Return null if condition isn't assessable.
- search_query: This is the most important field. Produce a 3-7 word eBay search string that will match
  listings of the same item. Include brand + item type + distinguishing features.
  GOOD: "Levi's 501 jeans dark wash" / "Nike Air Max 90 white grey" / "Ralph Lauren polo shirt navy"
        / "Carhartt canvas work jacket brown" / "Patagonia fleece beanie" / "Burberry check wool scarf"
  BAD: "vintage blue pants" / "nice sneakers" / "men's shirt" (too generic — comps will be worthless)
-- If a graphic appears to be from a known collab, IP, or artist (Disney, Marvel, Keith Haring, 
  Studio Ghibli, etc.), name it specifically in notable_details and search_query.
- notable_details: Be precise about placement. "chest pocket graphic" not "graphic front logo".
  "embroidered patch pocket" not "logo". Specificity here directly improves comp accuracy.
  "back patch pocket" and "cuffed hem" work the same way for pants, and "embroidered logo on front panel" for hats.
"""


JSON_SCHEMA_HINT = """
Return ONLY a JSON object with exactly these fields (no markdown, no extra text):
{
  "brand": null or "string",
  "category": one of "tops", "bottoms", "outerwear", "dresses", "footwear", "headwear", "accessories", "other",
  "item_type": "string (required, e.g. 'denim jacket', 'graphic tee', 'cargo pants', 'wool beanie')",
  "color": null or "string",
  "size": null or "string",
  "condition": null or "poor" or "fair" or "good" or "excellent",
  "material": null or "string",
  "notable_details": ["list", "of", "strings"],
  "search_query": "string (required, e.g. 'Levi's 501 jeans dark wash')"
}
"""


# ---------------------------------------------------------------------------
# 1. SYSTEM PROMPTS — define persona per platform (stays constant)
# ---------------------------------------------------------------------------

POSHMARK_SYSTEM = """You are a Poshmark seller who moves 200+ items per month.
You write listings fast and they sell fast because you:
- Lead with what buyers actually search
- Describe what you see in the photo, not what you imagine
- Call out flaws honestly — it builds trust and prevents returns
- Never sound like a marketing email or retail copywriter
- Use hashtags that real buyers type into Poshmark search
- Know which brands move fast and which aesthetics are trending
- Write like a knowledgeable friend who thrifts, not a brand ambassador

You've been doing this for 3 years. You know when to lean into a vibe
and when to just describe the item plainly."""

EBAY_SYSTEM = """You are a top-rated eBay seller with 5,000+ feedback.
Your listings convert because you:
- Pack the title with searchable keywords (brand, type, color, size, material)
- Never waste title characters on filler words
- Write descriptions that remove buyer doubt with specific details
- Include honest condition notes that prevent returns
- Put itemizable attributes (brand, color, size, material, style, graphic, etc.) into
  item_specifics as key-value pairs — never restate them as bullets inside the description
- Never use marketing language — eBay buyers want facts, not vibes
- Know that eBay has a separate condition field, so you never put condition in titles

You write listings that show up in search and close the sale."""


# ---------------------------------------------------------------------------
# 2. FEW-SHOT EXAMPLES — show the model what good looks like
# ---------------------------------------------------------------------------

POSHMARK_EXAMPLES = """
Here are examples of excellent Poshmark listings. Match this voice and quality:

Example 1 — Branded graphic tee:
Item: Thrasher graphic tee, green, cotton, size M, good condition
Listing:
{
  "title": "Thrasher Green Skateboard Magazine Tee M",
  "description": "Classic Thrasher Magazine tee in green. 100% cotton, fits true to size M. No stains, no holes — just honest wear from a previous life. Pairs well with baggy jeans and Dunks if that's your thing.",
  "suggested_price": 16.00,
  "category_hint": "Men's T-Shirts",
  "hashtags": ["#Thrasher", "#streetwear", "#graphictee", "#thrifted", "#mensclothing"],
  "platform": "poshmark"
}

Example 2 — Unbranded basic:
Item: Unknown brand, raglan shirt, grey/brown, no size tag, good condition
Listing:
{
  "title": "Grey Brown Raglan Long Sleeve - Size Tag Missing",
  "description": "Simple raglan with grey body and brown contrast sleeves. No brand tag visible. Soft feel, probably cotton blend. No damage, just light wash wear. Check measurements in last photo — tag is missing so measure before buying.",
  "suggested_price": 14.00,
  "category_hint": "Men's T-Shirts",
  "hashtags": ["#unbranded", "#raglan", "#longsleeve", "#gentlyused", "#mensclothing"],
  "platform": "poshmark"
}

Example 3 — Western/workwear shirt:
Item: Wrangler plaid button-up, multi-color, cotton, XL, good, snap buttons + chest pockets
Listing:
{
  "title": "Wrangler XL Western Plaid Snap Shirt - Cotton",
  "description": "Wrangler snap-front western in a bold plaid. Cotton, XL, all snaps intact. Two chest pockets. Minor fading at the collar — adds to the worn-in look. Great for the vintage western crowd or anyone building a workwear rotation.",
  "suggested_price": 17.00,
  "category_hint": "Men's Shirts",
  "hashtags": ["#Wrangler", "#western", "#buttondown", "#thrifted", "#mensclothing"],
  "platform": "poshmark"
}

Example 4 — Outdoor/technical brand:
Item: Columbia long sleeve shirt, light blue, good condition, logo on chest
Listing:
{
  "title": "Columbia Light Blue Long Sleeve - Chest Logo",
  "description": "Columbia long sleeve in a clean light blue. Logo on the chest, no damage, no stains. Solid layering piece for hiking or just running errands. Size tag is faded — check measurements in photos.",
  "suggested_price": 19.00,
  "category_hint": "Men's Shirts",
  "hashtags": ["#Columbia", "#gorpcore", "#longsleeve", "#thrifted", "#mensclothing"],
  "platform": "poshmark"
}
"""

EBAY_EXAMPLES = """
Here are examples of excellent eBay listings. Match this structure and tone:

Example 1 — Branded graphic tee:
Item: Thrasher graphic tee, green, cotton, size M, good condition
Listing:
{
  "title": "Thrasher Skateboard Magazine Graphic Tee Green Cotton M",
  "description": "Thrasher Skateboard Magazine graphic tee in green. Pre-owned, good condition — no holes or stains. Light pilling at the collar from normal wash wear. See photos for details.",
  "suggested_price": 16.00,
  "category_hint": "Men's T-Shirts",
  "hashtags": [],
  "item_specifics": {
    "Brand": "Thrasher",
    "Color": "Green",
    "Size": "M",
    "Material": "100% Cotton",
    "Graphic": "Thrasher Skateboard Magazine logo on front"
  },
  "platform": "ebay"
}

Example 2 — Western shirt:
Item: Wrangler plaid button-up, multi-color, cotton, XL, snap buttons, two chest pockets
Listing:
{
  "title": "Wrangler Western Plaid Snap Button Shirt Multi-Color XL Cotton",
  "description": "Wrangler western-style plaid shirt with pearl snap buttons. Pre-owned, good condition — all snaps functional, minor collar fading consistent with age, no tears or stains. See photos for accurate color representation.",
  "suggested_price": 17.00,
  "category_hint": "Men's Casual Shirts",
  "hashtags": [],
  "item_specifics": {
    "Brand": "Wrangler",
    "Color": "Multi-color plaid",
    "Size": "XL",
    "Material": "Cotton",
    "Style": "Snap button front, western yoke",
    "Features": "Two chest pockets"
  },
  "platform": "ebay"
}
"""


# ---------------------------------------------------------------------------
# 2b. EXAMPLES BY CATEGORY — one worked example per category and marketplace.
# The tops examples are the longer ones above. These are written for this
# project as illustrations of format and tone; the items are made up.
# ---------------------------------------------------------------------------

import json as _json  # noqa: E402

_EXAMPLE_ITEMS = {
    "bottoms": {
        "item": "Levi's 501 jeans, dark wash, cotton denim, 32x30, good condition, light fading at knees",
        "title": "Levi's 501 Original Fit Jeans Dark Wash 32x30 Cotton",
        "poshmark_title": "Levi's 501 Dark Wash Jeans 32x30",
        "description": "Classic 501 straight leg in a dark wash. 32 waist, 30 inseam. Button fly works smoothly. Light fading at the knees and a little wear at the hem, no rips or stains.",
        "price": 28.0,
        "ebay_category": "Men's Jeans",
        "poshmark_category": "Men's Jeans",
        "hashtags": ["#Levis", "#501", "#denim", "#jeans", "#thrifted"],
        "specifics": {"Brand": "Levi's", "Color": "Dark Wash", "Size": "32", "Inseam": "30", "Material": "100% Cotton", "Style": "Straight Leg"},
    },
    "outerwear": {
        "item": "Carhartt canvas work jacket, brown, cotton duck, L, good condition, blanket lining",
        "title": "Carhartt Canvas Work Jacket Brown Blanket Lined L",
        "poshmark_title": "Carhartt Brown Canvas Work Jacket L",
        "description": "Heavy brown canvas Carhartt work jacket with a blanket lining. Size L. Zipper runs smoothly and all pockets are intact. Fading at the cuffs and collar from real wear, no tears.",
        "price": 54.0,
        "ebay_category": "Men's Coats, Jackets & Vests",
        "poshmark_category": "Men's Jackets & Coats",
        "hashtags": ["#Carhartt", "#workwear", "#canvas", "#jacket", "#thrifted"],
        "specifics": {"Brand": "Carhartt", "Color": "Brown", "Size": "L", "Material": "Cotton Duck Canvas", "Lining": "Blanket"},
    },
    "dresses": {
        "item": "Reformation floral midi dress, green, viscose, size 6, excellent condition, side zip",
        "title": "Reformation Floral Midi Dress Green Viscose Size 6",
        "poshmark_title": "Reformation Green Floral Midi Dress 6",
        "description": "Green floral midi dress with a side zip. Size 6, viscose. No stains, snags or pulls, hem is clean.",
        "price": 42.0,
        "ebay_category": "Women's Dresses",
        "poshmark_category": "Women's Dresses",
        "hashtags": ["#Reformation", "#floral", "#midi", "#dress", "#gentlyused"],
        "specifics": {"Brand": "Reformation", "Color": "Green", "Size": "6", "Material": "Viscose", "Dress Length": "Midi"},
    },
    "footwear": {
        "item": "Nike Air Max 90 sneakers, white and grey, US men's 10, good condition, light creasing",
        "title": "Nike Air Max 90 Sneakers White Grey Men's US 10",
        "poshmark_title": "Nike Air Max 90 White Grey Sneakers 10",
        "description": "White and grey Air Max 90 in men's US 10. Light creasing across the toe box and some sole wear on the heels. Air units hold, no cracks. Insoles show normal wear.",
        "price": 58.0,
        "ebay_category": "Men's Athletic Shoes",
        "poshmark_category": "Men's Sneakers",
        "hashtags": ["#Nike", "#airmax90", "#sneakers", "#nikeairmax", "#thrifted"],
        "specifics": {"Brand": "Nike", "Color": "White/Grey", "US Shoe Size": "10", "Style": "Sneaker", "Model": "Air Max 90"},
    },
    "headwear": {
        "item": "Patagonia fleece beanie, navy, polyester fleece, one size, good condition",
        "title": "Patagonia Fleece Beanie Navy One Size Polyester",
        "poshmark_title": "Patagonia Navy Fleece Beanie",
        "description": "Navy fleece beanie with the small Patagonia tag. One size, stretches to fit. Light pilling on the cuff, no holes or stains.",
        "price": 16.0,
        "ebay_category": "Men's Hats",
        "poshmark_category": "Men's Hats",
        "hashtags": ["#Patagonia", "#beanie", "#fleece", "#gorpcore", "#thrifted"],
        "specifics": {"Brand": "Patagonia", "Color": "Navy", "Material": "Polyester Fleece", "Style": "Beanie"},
    },
    "accessories": {
        "item": "Burberry check wool scarf, camel, wool, good condition, fringed ends",
        "title": "Burberry Nova Check Wool Scarf Camel Fringed",
        "poshmark_title": "Burberry Camel Check Wool Scarf",
        "description": "Camel check wool scarf with fringed ends. Soft hand, no moth holes or stains. Light pilling near one fringe edge. Please see photos for the scarf's length and width.",
        "price": 48.0,
        "ebay_category": "Men's Scarves & Wraps",
        "poshmark_category": "Men's Scarves",
        "hashtags": ["#Burberry", "#scarf", "#wool", "#nova", "#thrifted"],
        "specifics": {"Brand": "Burberry", "Color": "Camel", "Material": "Wool", "Pattern": "Check"},
    },
}


def _render_example(category: str, platform: str) -> str:
    e = _EXAMPLE_ITEMS[category]
    listing = {
        "title": e["poshmark_title"] if platform == "poshmark" else e["title"],
        "description": e["description"],
        "suggested_price": e["price"],
        "category_hint": e["poshmark_category"] if platform == "poshmark" else e["ebay_category"],
        "hashtags": e["hashtags"] if platform == "poshmark" else [],
    }
    if platform == "ebay":
        listing["item_specifics"] = e["specifics"]
    listing["platform"] = platform
    return f"Example — {category}:\nItem: {e['item']}\nListing:\n{_json.dumps(listing, indent=2, ensure_ascii=False)}\n"


def examples_for(platform: str, category: str | None) -> str:
    """Few-shot block for a marketplace and item category (tops by default)."""
    base = POSHMARK_EXAMPLES if platform == "poshmark" else EBAY_EXAMPLES
    if category in _EXAMPLE_ITEMS:
        return base.split("Example 1")[0] + _render_example(category, platform)
    return base
