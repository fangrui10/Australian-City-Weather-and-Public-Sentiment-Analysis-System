import json
from typing import Any, Dict, Tuple

import requests
from flask import current_app, request



ES_URL = "https://elasticsearch-es-http.elastic.svc.cluster.local:9200"
INDEX_NAME = "reddit_test"


ES_USERNAME_PATH = "/configs/default/shared-data/ES_USERNAME"
ES_PASSWORD_PATH = "/configs/default/shared-data/ES_PASSWORD"


ES_TIMEOUT = 5


ES_VERIFY_SSL = False


ALLOWED_FIELDS = (
    "id",
    "source",
    "city",
    "title",
    "body",
    "tags",
    "sentiment",
    "topics",
    "create_time",
)



def _read_config(path: str) -> str:
    with open(path, "r") as f:
        return f.read().strip()


def _build_es_doc(doc: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:

    doc_id = str(doc.get("id", "")).strip()
    if not doc_id:
        raise ValueError("incoming doc 缺少 id 字段，无法作为 ES _id 使用")

    es_body = {k: doc[k] for k in ALLOWED_FIELDS if k in doc}

    return doc_id, es_body


def main() -> Tuple[Dict[str, Any], int]:
    try:
        data = request.get_json()

        if isinstance(data, str):
            data = json.loads(data)

        docs = data if isinstance(data, list) else [data]

        auth = (
            _read_config(ES_USERNAME_PATH),
            _read_config(ES_PASSWORD_PATH),
        )

        results = []
        created_count = 0
        conflict_count = 0

        for doc in docs:
            doc_id, es_body = _build_es_doc(doc)


            res = requests.put(
                f"{ES_URL}/{INDEX_NAME}/_create/{doc_id}",
                json=es_body,
                verify=ES_VERIFY_SSL,
                auth=auth,
                timeout=ES_TIMEOUT,
            )

            entry = {
                "id": doc_id,
                "status": res.status_code,
                "response": res.json(),
            }

            if res.status_code == 201:
                created_count += 1
            elif res.status_code == 409:
                conflict_count += 1
                current_app.logger.info(
                    f"Doc id={doc_id} already exists in {INDEX_NAME}, skipped"
                )
            else:
                current_app.logger.warning(
                    f"Unexpected ES status {res.status_code} "
                    f"for id={doc_id}: {entry['response']}"
                )

            results.append(entry)

        current_app.logger.info(
            f"reddittest_add done: index={INDEX_NAME} "
            f"received={len(docs)} created={created_count} duplicates={conflict_count}"
        )

        return {
            "ok": True,
            "index": INDEX_NAME,
            "received": len(docs),
            "created": created_count,
            "duplicates": conflict_count,
            "results": results,
        }, 200

    except Exception as e:
        current_app.logger.error(f"Failed to insert reddit-test document: {e}")
        return {"ok": False, "error": str(e)}, 500
