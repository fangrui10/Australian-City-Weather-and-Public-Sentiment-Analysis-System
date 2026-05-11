import json
from typing import Any, Dict, Tuple

import requests
from flask import current_app, request



ES_URL = "https://elasticsearch-es-http.elastic.svc.cluster.local:9200"
INDEX_NAME = "reddit_data"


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
    "topic",
    "created_at",
    "ingested_at",
)



def _read_config(path: str) -> str:
    with open(path, "r") as f:
        return f.read().strip()


def _build_es_doc(doc: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:

    doc_id = str(doc.get("id", "")).strip()
    if not doc_id:
        raise ValueError("no id in document")

    es_body = {k: doc[k] for k in ALLOWED_FIELDS if k in doc}

    return doc_id, es_body


def main() -> Tuple[Dict[str, Any], int]:
    try:
        data = request.get_json()

        if isinstance(data, str):
            data = json.loads(data)

        docs = data if isinstance(data, list) else [data]

        # 修改原因: 上游 reddit_processor 现在会做 ES _mget 去重，全部命中时会返回 []。
        # 如果不在这里短路，下面会构造一个只有 "\n" 的 _bulk payload 发给 ES，
        # 触发 400 Bad Request。空 batch 直接返回 200 即可。
        if not docs:
            try:
                current_app.logger.info(
                    f"reddit_add received empty payload, skip ES bulk"
                )
            except Exception:
                pass
            return {
                "ok": True,
                "index": INDEX_NAME,
                "received": 0,
                "created": 0,
                "duplicates": 0,
                "skipped_no_id": 0,
                "results": [],
            }, 200

        auth = (
            _read_config(ES_USERNAME_PATH),
            _read_config(ES_PASSWORD_PATH),
        )

        # 修改前:
        #     bulk_lines = []
        #     bulk_doc_ids = []
        #     for doc in docs:
        #         doc_id, es_body = _build_es_doc(doc)   # 无 id 会抛 ValueError 导致整批 500
        #         bulk_lines.append(json.dumps({"create": {"_id": doc_id}}))
        #         bulk_lines.append(json.dumps(es_body, ensure_ascii=False))
        #         bulk_doc_ids.append(doc_id)
        #     bulk_payload = "\n".join(bulk_lines) + "\n"
        #
        # 修改原因: 用户要求"没有 id 或 id 重复都丢弃"。无 id 应该是丢弃单条，
        # 而不是让整批 _bulk 请求失败，因此把 ValueError 改成跳过当前 doc。
        bulk_lines = []
        bulk_doc_ids = []
        skipped_no_id = 0
        for doc in docs:
            try:
                doc_id, es_body = _build_es_doc(doc)
            except ValueError:
                skipped_no_id += 1
                continue
            bulk_lines.append(json.dumps({"create": {"_id": doc_id}}))
            bulk_lines.append(json.dumps(es_body, ensure_ascii=False))
            bulk_doc_ids.append(doc_id)

        if not bulk_lines:
            try:
                current_app.logger.info(
                    f"reddit_add: all {len(docs)} docs missing id, skip ES bulk"
                )
            except Exception:
                pass
            return {
                "ok": True,
                "index": INDEX_NAME,
                "received": len(docs),
                "created": 0,
                "duplicates": 0,
                "skipped_no_id": skipped_no_id,
                "results": [],
            }, 200

        bulk_payload = "\n".join(bulk_lines) + "\n"

        bulk_res = requests.post(
            f"{ES_URL}/{INDEX_NAME}/_bulk",
            data=bulk_payload.encode("utf-8"),
            headers={"Content-Type": "application/x-ndjson"},
            verify=ES_VERIFY_SSL,
            auth=auth,
            timeout=ES_TIMEOUT,
        )
        bulk_res.raise_for_status()
        bulk_body = bulk_res.json()

        results = []
        created_count = 0
        conflict_count = 0
        for doc_id, item in zip(bulk_doc_ids, bulk_body.get("items", [])):
            op = item.get("create", {})
            status = op.get("status")
            entry = {"id": doc_id, "status": status, "response": op}
            if status == 201:
                created_count += 1
            elif status == 409:
                conflict_count += 1
                current_app.logger.info(
                    f"Doc id={doc_id} already exists in {INDEX_NAME}, skipped"
                )
            else:
                current_app.logger.warning(
                    f"Unexpected ES status {status} for id={doc_id}: {op}"
                )
            results.append(entry)


        current_app.logger.info(
            f"reddit_add done: index={INDEX_NAME} "
            f"received={len(docs)} created={created_count} "
            f"duplicates={conflict_count} skipped_no_id={skipped_no_id}"
        )

        return {
            "ok": True,
            "index": INDEX_NAME,
            "received": len(docs),
            "created": created_count,
            "duplicates": conflict_count,
            # 新增: 报告因为缺 id 而被跳过的条数（配合 processor 的去重逻辑）
            "skipped_no_id": skipped_no_id,
            "results": results,
        }, 200

    except Exception as e:
        current_app.logger.error(f"Failed to insert reddit_data document: {e}")
        return {"ok": False, "error": str(e)}, 500
