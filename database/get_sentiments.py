# Fission function: top sentiments from the reddit_test ES index.
# Route: GET /elasticsearch/reddit_test/sentiments?sort=count_desc&limit=10
# Source of truth; deployment copy lives at backend/fission/functions/get_sentiments.py.

from typing import Any, Dict, Tuple

from elasticsearch8 import Elasticsearch
from flask import current_app, request


ES_URL = "https://elasticsearch-es-http.elastic.svc.cluster.local:9200"
INDEX_NAME = "reddit_test"

ES_USERNAME_PATH = "/configs/default/shared-data/ES_USERNAME"
ES_PASSWORD_PATH = "/configs/default/shared-data/ES_PASSWORD"

LIMIT_DEFAULT = 10
LIMIT_MIN = 1
LIMIT_MAX = 100

ALLOWED_SORTS: Dict[str, Dict[str, str]] = {
    "count_desc": {"_count": "desc"},
    "count_asc": {"_count": "asc"},
    "key_asc": {"_key": "asc"},
    "key_desc": {"_key": "desc"},
}
DEFAULT_SORT = "count_desc"


def _read_config(path: str) -> str:
    with open(path, "r") as f:
        return f.read().strip()


def main() -> Tuple[Dict[str, Any], int]:
    """Return top-N sentiments with their occurrence counts.

    Query params:
        limit: int in [1, 100], default 10.
        sort:  one of count_desc / count_asc / key_asc / key_desc, default count_desc.

    Returns:
        (payload, http_status). Success payload includes items[{sentiment,count}],
        echoed limit/sort, and total matched docs.
    """
    raw_limit = request.args.get("limit", default=str(LIMIT_DEFAULT))
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError):
        return {"error": f"invalid 'limit': {raw_limit!r}, must be integer"}, 400
    if limit < LIMIT_MIN or limit > LIMIT_MAX:
        return {
            "error": f"'limit' out of range: {limit}, must be in [{LIMIT_MIN}, {LIMIT_MAX}]"
        }, 400

    sort_key = request.args.get("sort", default=DEFAULT_SORT)
    if sort_key not in ALLOWED_SORTS:
        return {
            "error": f"invalid 'sort': {sort_key!r}, allowed: {list(ALLOWED_SORTS.keys())}"
        }, 400

    es_client: Elasticsearch = Elasticsearch(
        ES_URL,
        verify_certs=False,
        ssl_show_warn=False,
        basic_auth=(_read_config(ES_USERNAME_PATH), _read_config(ES_PASSWORD_PATH)),
    )

    query_body: Dict[str, Any] = {
        "size": 0,
        "aggs": {
            "top_sentiments": {
                "terms": {
                    "field": "sentiment",
                    "size": limit,
                    "order": ALLOWED_SORTS[sort_key],
                }
            }
        },
    }

    current_app.logger.info(
        f"Aggregating sentiments: index={INDEX_NAME} limit={limit} sort={sort_key}"
    )

    res: Dict[str, Any] = es_client.search(index=INDEX_NAME, body=query_body)

    buckets = res.get("aggregations", {}).get("top_sentiments", {}).get("buckets", [])
    total_hits = res.get("hits", {}).get("total", {})
    total = total_hits.get("value", 0) if isinstance(total_hits, dict) else total_hits

    return {
        "index": INDEX_NAME,
        "total": total,
        "limit": limit,
        "sort": sort_key,
        "items": [{"sentiment": b["key"], "count": b["doc_count"]} for b in buckets],
    }, 200
