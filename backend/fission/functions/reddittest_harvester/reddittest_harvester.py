import json
import os
import random
from urllib.request import Request, urlopen

from flask import current_app


# ====== 全局配置 ======
# 数据文件相对当前 .py 所在目录的路径。部署时需要把 reddit_test.json 跟本文件
# 一起打进 Fission package（在对应的 ArchiveUploadSpec 里 include 它）。
DATA_FILE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "reddit_test.json"
)

# enqueue 函数的入口（demo 同款）。Topic 名字 reddittest_raw 即 Redis list 名。
ENQUEUE_URL = "http://router.fission/enqueue/reddittest_raw"

# 请求超时（秒）
ENQUEUE_TIMEOUT = 5
# ======================


# 把整个 JSON 缓存在 module 级别，避免 pod 复用时反复读盘。
# Fission pool manager 会复用 pod，模块只在第一次调用时加载一次。
_DATASET_CACHE = None


def _load_dataset() -> list:
    """惰性加载 reddit_test.json 到内存。"""
    global _DATASET_CACHE

    if _DATASET_CACHE is None:
        with open(DATA_FILE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        if not isinstance(data, list):
            raise ValueError(
                f"{DATA_FILE_PATH} 顶层必须是 list，实际是 {type(data).__name__}"
            )

        _DATASET_CACHE = data

    return _DATASET_CACHE


def main() -> str:
    """
    Reddit-test harvester.

    每次触发：
    1. 从 reddit_test.json 中随机抽一条
    2. POST 到 /enqueue/reddittest_raw
    3. enqueue 函数把它写入 Redis list reddittest_raw
    """

    dataset = _load_dataset()

    if not dataset:
        current_app.logger.warning("reddit_test.json 为空，本次不发送任何数据")
        return "EMPTY"

    # 随机抽一条；ES 端用 _create + _id 做去重，重复抽到的同 id 不会重复入库
    item = random.choice(dataset)

    payload = json.dumps(item, ensure_ascii=False).encode("utf-8")

    req = Request(
        ENQUEUE_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urlopen(req, timeout=ENQUEUE_TIMEOUT) as response:
        response_body = response.read().decode("utf-8", errors="replace")

    current_app.logger.info(
        f"Harvested reddit item id={item.get('id')} "
        f"and enqueued to reddittest_raw, enqueue_response={response_body}"
    )

    return "OK"
