"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
from flask import request, current_app
from typing import Dict, Any, Tuple
import requests
import json


def config(k: str) -> str:
    with open(f'/configs/default/shared-data/{k}', 'r') as f:
        return f.read().strip()


def main() -> Tuple[Dict[str, Any], int]:
    es_url = 'https://elasticsearch-es-http.elastic.svc.cluster.local:9200'
    index_name = 'demo'

    try:
        data = request.get_json()

        if isinstance(data, str):
            data = json.loads(data)

        docs = data if isinstance(data, list) else [data]

        inserted = []

        for doc in docs:
            es_doc = {
                "id": str(doc["id"]),
                "content": str(doc["content"])
            }

            res = requests.post(
                f'{es_url}/{index_name}/_doc',
                json=es_doc,
                verify=False,
                auth=(config('ES_USERNAME'), config('ES_PASSWORD')),
                timeout=5
            )

            inserted.append({
                "doc": es_doc,
                "status": res.status_code,
                "response": res.json()
            })

        current_app.logger.info(f'Inserted {len(inserted)} docs into {index_name}')

        return {
            "ok": True,
            "index": index_name,
            "inserted": len(inserted),
            "results": inserted
        }, 200

    except Exception as e:
        current_app.logger.error(f'Failed to insert demo document: {str(e)}')

        return {
            "ok": False,
            "error": str(e)
        }, 500