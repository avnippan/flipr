"""Download a marketplace's category tree (and each leaf's item specifics) into S3.

Run it by hand, and again now and then (eBay changes its tree a few times a year):
    aws lambda invoke --function-name flipr-sync-category-tree-dev --payload '{}' out.json
Optional payload: {"marketplace": "ebay", "root_ids": ["11450"], "with_aspects": true}.

Aspects are one API call per leaf, so a run stops before the Lambda time limit and the
result says how many are left. Run it again to continue: leaves that already have a file
are skipped.
"""
import time

import structlog

from app.core.observability import configure_logging, start_request
from app.services.category_tree import ebay, store

configure_logging()
logger = structlog.get_logger(__name__)

TIME_BUDGET_SECONDS = 780  # the function's timeout is 900


def handler(event, context):
    start_request(context)
    event = event or {}
    marketplace = event.get("marketplace", "ebay")
    if marketplace != "ebay":
        return {"error": f"No category tree adapter for {marketplace!r}."}
    started = time.time()
    token = ebay.app_token()

    rows: list[dict] = []
    version = None
    for root_id in event.get("root_ids") or ebay.APPAREL_ROOTS:
        sub = ebay.fetch_subtree(root_id, token)
        version = sub.get("categoryTreeVersion", version)
        rows.extend(ebay.flatten_subtree(sub))
    store.write_json(store.tree_key(marketplace), {
        "tree_version": version, "fetched_at": int(started), "nodes": rows,
    })
    leaves = [r["id"] for r in rows if r["is_leaf"]]
    logger.info("category_tree_stored", marketplace=marketplace, nodes=len(rows), leaves=len(leaves))

    done = skipped = 0
    remaining = 0
    if event.get("with_aspects", True):
        for i, leaf_id in enumerate(leaves):
            key = store.aspects_key(marketplace, leaf_id)
            if store.exists(key):
                skipped += 1
                continue
            if time.time() - started > TIME_BUDGET_SECONDS:
                remaining = len(leaves) - i
                break
            store.write_json(key, {"aspects": ebay.parse_aspects(ebay.fetch_aspects(leaf_id, token))})
            done += 1
    logger.info("category_aspects_stored", fetched=done, skipped=skipped, remaining=remaining)
    return {"nodes": len(rows), "leaves": len(leaves), "aspects_fetched": done,
            "aspects_already_stored": skipped, "aspects_remaining": remaining}
