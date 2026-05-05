import json
import random

from flask import request, current_app


SENTIMENT_CANDIDATES = [
    "positive",
    "negative",
    "neutral",
    "mixed",
    "unknown",
]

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

DEFAULT_SOURCE = "reddit"
DEFAULT_CITY = "unknown"


TOPIC_PICK_COUNT = 2


def _read_request_json():


    data = request.get_json(silent=True)

    if data is None:
        raw = request.get_data(as_text=True)
        data = json.loads(raw) if raw else {}

    if isinstance(data, str):
        data = json.loads(data)

    return data


def _process_one(item: dict) -> dict:

    sentiment = random.choice(SENTIMENT_CANDIDATES)
    topics = random.sample(
        TOPIC_CANDIDATES,
        k=min(TOPIC_PICK_COUNT, len(TOPIC_CANDIDATES)),
    )

    tags = item.get("weather_keywords") or []
    if not isinstance(tags, list):
        tags = [str(tags)]

    return {
        "id": str(item.get("id", "")),
        "source": str(item.get("source", DEFAULT_SOURCE)),
        "city": str(item.get("city_hint", DEFAULT_CITY)),
        "title": str(item.get("title", "")),
        "body": str(item.get("body", "")),
        "tags": [str(t) for t in tags],
        "sentiment": sentiment,
        "topics": topics,
        "create_time": item.get("created_at"),
    }


def main() -> str:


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
