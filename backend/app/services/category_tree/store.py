"""Where the stored category data lives.

Private S3 objects under the `category-trees/` prefix of the images bucket:
    category-trees/<marketplace>/tree.json                 {"tree_version", "fetched_at", "nodes": [...]}
    category-trees/<marketplace>/aspects/<category id>.json   {"aspects": [...]}
Each node row is {"id", "name", "parent_id", "is_leaf"}. Each aspect row is
{"name", "required", "mode", "values"}.

Reads are cached in memory for the life of the Lambda container (the data changes only
when the sync function runs; a new container, or a call to clear_cache(), picks it up).
S3 clients are created lazily. Tests put data in with set_test_data() and never touch S3.
"""
import json
import os

PREFIX = "category-trees"

_trees: dict[str, list[dict]] = {}
_aspects: dict[tuple[str, str], list[dict]] = {}
_test_mode = False


def _s3():
    import boto3

    return boto3.client("s3")


def tree_key(marketplace: str) -> str:
    return f"{PREFIX}/{marketplace}/tree.json"


def aspects_key(marketplace: str, node_id: str) -> str:
    return f"{PREFIX}/{marketplace}/aspects/{node_id}.json"


def _read_json(key: str) -> dict | None:
    from botocore.exceptions import ClientError

    try:
        body = _s3().get_object(Bucket=os.environ["S3_BUCKET_NAME"], Key=key)["Body"].read()
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise
    return json.loads(body)


def write_json(key: str, data: dict) -> None:
    _s3().put_object(
        Bucket=os.environ["S3_BUCKET_NAME"], Key=key,
        Body=json.dumps(data, separators=(",", ":")).encode(), ContentType="application/json",
    )
    clear_cache()


def exists(key: str) -> bool:
    from botocore.exceptions import ClientError

    try:
        _s3().head_object(Bucket=os.environ["S3_BUCKET_NAME"], Key=key)
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def load_tree(marketplace: str) -> list[dict]:
    if marketplace not in _trees:
        if _test_mode:
            return []
        data = _read_json(tree_key(marketplace))
        _trees[marketplace] = (data or {}).get("nodes", [])
    return _trees[marketplace]


def load_aspects(marketplace: str, node_id: str) -> list[dict]:
    k = (marketplace, node_id)
    if k not in _aspects:
        if _test_mode:
            return []
        data = _read_json(aspects_key(marketplace, node_id))
        _aspects[k] = (data or {}).get("aspects", [])
    return _aspects[k]


def clear_cache() -> None:
    global _test_mode
    _trees.clear()
    _aspects.clear()
    _test_mode = False


def set_test_data(marketplace: str, nodes: list[dict], aspects: dict[str, list[dict]] | None = None) -> None:
    """Load a tiny tree for tests; no S3 is touched. Undo with clear_cache()."""
    global _test_mode
    _test_mode = True
    _trees[marketplace] = nodes
    for node_id, rows in (aspects or {}).items():
        _aspects[(marketplace, node_id)] = rows
