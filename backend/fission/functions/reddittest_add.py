import json
from typing import Any, Dict, Tuple

import requests
from flask import current_app, request


# ====== 全局配置 ======
ES_URL = "https://elasticsearch-es-http.elastic.svc.cluster.local:9200"
INDEX_NAME = "reddit_test"

# ES 凭据所在的 ConfigMap 文件路径
ES_USERNAME_PATH = "/configs/default/shared-data/ES_USERNAME"
ES_PASSWORD_PATH = "/configs/default/shared-data/ES_PASSWORD"

# 写入 ES 时的请求超时（秒）
ES_TIMEOUT = 5

# 是否对自签名证书 verify SSL（集群内部用 self-signed 通常关闭）
ES_VERIFY_SSL = False

# 期望写入的字段白名单（多余字段不送进 ES，保护 dynamic: strict 索引）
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
# ======================


def _read_config(path: str) -> str:
    with open(path, "r") as f:
        return f.read().strip()


def _build_es_doc(doc: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """
    从 processor 给的文档里挑出白名单字段，并取出 id 作为 ES 的 _id。
    返回 (doc_id, body)。
    """

    doc_id = str(doc.get("id", "")).strip()
    if not doc_id:
        raise ValueError("incoming doc 缺少 id 字段，无法作为 ES _id 使用")

    es_body = {k: doc[k] for k in ALLOWED_FIELDS if k in doc}

    return doc_id, es_body


def main() -> Tuple[Dict[str, Any], int]:
    try:
        data = request.get_json()

        # MQTrigger 有时把 body 当字符串传过来
        if isinstance(data, str):
            data = json.loads(data)

        # 兼容 processor 输出单条 dict 或 list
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

            # 用 PUT _create/{id} 实现"同一 id 只能写入一次"。
            # 重复时 ES 返回 409 version_conflict_engine_exception，老数据保留。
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
