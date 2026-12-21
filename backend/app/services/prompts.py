"""All LLM prompt text lives here, with an explicit version for each prompt.

Rules for editing this file:
- Any change to prompt wording or examples means bumping that prompt's entry
  in PROMPT_VERSIONS. The version is saved with every job result so a listing
  can be traced back to the exact prompt that produced it.
- Format: "<name>-v<number>". Bump by hand; keep it a plain string.
"""

PROMPT_VERSIONS = {
    "vision": "vision-v2",
    "listing_poshmark": "listing-poshmark-v2",
    "listing_ebay": "listing-ebay-v1",
}


VISION_PROMPT = """
You are an expert thrift reseller and brand authenticator with deep knowledge of secondhand market pricing.

Analyze this image and extract structured item metadata for resale listing generation.
The item can be any apparel or wearable accessory: tops, bottoms, outerwear, dresses, shoes,
hats, scarves, bags, belts, and so on. Do not assume it is a shirt.

Rules:
- brand: Look carefully for logos, tags, stitching, hardware. Return null if not visible — do not guess.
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
