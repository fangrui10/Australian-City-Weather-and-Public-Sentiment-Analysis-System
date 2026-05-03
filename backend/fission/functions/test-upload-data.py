from flask import current_app
from typing import Dict, Any, Tuple
import requests
import random
from datetime import datetime


def config(k: str) -> str:
    """Reads configuration from file."""
    with open(f'/configs/default/shared-data/{k}', 'r') as f:
        return f.read().strip()


def main() -> Tuple[Dict[str, Any], int]:
    """Add one random document into test-index."""

    es_url = 'https://elasticsearch-es-http.elastic.svc.cluster.local:9200'
    index_name = 'test-index'

    random_value = random.randint(1, 1000)

    doc = {
        "value": random_value,
        "created_at": datetime.utcnow().isoformat()
    }

    try:
        res = requests.post(
            f'{es_url}/{index_name}/_doc',
            json=doc,
            verify=False,
            auth=(config('ES_USERNAME'), config('ES_PASSWORD')),
            timeout=5
        )

        current_app.logger.info(
            f'Inserted random value {random_value} into {index_name}, status={res.status_code}'
        )

        return {
            "ok": True,
            "index": index_name,
            "inserted_doc": doc,
            "elasticsearch_response": res.json()
        }, res.status_code

    except Exception as e:
        current_app.logger.error(f'Failed to insert random document: {str(e)}')

        return {
            "ok": False,
            "error": str(e)
        }, 500