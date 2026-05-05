import json
import random

from flask import request, current_app


# ====== 全局配置 ======
# 候选情绪列表，每条数据随机抽 1 个
SENTIMENT_CANDIDATES = [
    "positive",
    "negative",
    "neutral",
    "mixed",
    "unknown",
]

# 候选 topic 列表，每条数据随机抽 2 个（不重复）
TOPIC_CANDIDATES = [
    "weather",
    "transport",
    "infrastructure",
    "politics",
    "lifestyle",
    "health",
    "environment",
    "events",
    "housing",
    "food",
]

# 默认值（源数据缺字段时兜底）
DEFAULT_SOURCE = "reddit"
DEFAULT_CITY = "unknown"

# 每条文档随机抽多少个 topic
TOPIC_PICK_COUNT = 2
# ======================


def _read_request_json():
    """
    兼容 Fission MQTrigger 传入的不同 body 形式：
    - application/json
    - text/plain 但内容是 JSON 字符串
    - JSON string 再套一层
    """

    data = request.get_json(silent=True)

    if data is None:
        raw = request.get_data(as_text=True)
        data = json.loads(raw) if raw else {}

    if isinstance(data, str):
        data = json.loads(data)

    return data


def _process_one(item: dict) -> dict:
    """把一条原始 reddit 数据重组成 ES index raddit_test 需要的字段结构。"""

    # 从候选 list 随机抽 1 个 sentiment、2 个不重复的 topic
    sentiment = random.choice(SENTIMENT_CANDIDATES)
    topics = random.sample(
        TOPIC_CANDIDATES,
        k=min(TOPIC_PICK_COUNT, len(TOPIC_CANDIDATES)),
    )

    # raw 里 weather_keywords 直接当 tags；没有就给空 list
    tags = item.get("weather_keywords") or []
    if not isinstance(tags, list):
        tags = [str(tags)]

    return {
        "id": str(item.get("id", "")),
        "source": str(item.get("source", DEFAULT_SOURCE)),
        # raw 里字段叫 city_hint，ES mapping 里叫 city
        "city": str(item.get("city_hint", DEFAULT_CITY)),
        "title": str(item.get("title", "")),
        "body": str(item.get("body", "")),
        "tags": [str(t) for t in tags],
        "sentiment": sentiment,
        "topics": topics,
        # raw 里字段叫 created_at，ES mapping 里叫 create_time
        "create_time": item.get("created_at"),
    }


def main() -> str:
    """
    Reddit-test processor.

    输入：Redis list reddittest_raw 里的原始 reddit 数据
    输出：处理后的文档；返回值由 MQTrigger 的 respTopic 写入 reddittest_processed
    """

    data = _read_request_json()

    if isinstance(data, list):
        processed = [_process_one(item) for item in data]
    else:
        processed = _process_one(data)

    current_app.logger.info(
        f"Processed reddit item: "
        f"{processed if isinstance(processed, dict) else f'{len(processed)} docs'}"
    )

    return json.dumps(processed, ensure_ascii=False)
