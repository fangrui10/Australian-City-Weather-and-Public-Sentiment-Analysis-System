"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import current_app, request


SENTIMENT_CANDIDATES = ["positive", "negative", "neutral", "other"]
TOPIC_CANDIDATES = [
    "weather", "transport", "outdoor", "health", "housing",
    "work", "food", "social", "news", "other",
]

DEFAULT_SOURCE = "reddit"
DEFAULT_CITY = "unknown"
BODY_MAX_LENGTH = 1000

LLM_BASE_URL_PATH = "/configs/default/shared-data/LLM_BASE_URL"
LLM_API_KEY_PATH = "/configs/default/shared-data/LLM_API_KEY"

LLM_MODEL = "qwen3.5-9b4bit"
LLM_TIMEOUT = (5, 30)
LLM_TEMPERATURE = 0.0
LLM_MAX_TOKENS = 128
LLM_VERIFY_SSL = False

LLM_CONCURRENCY = 32
LLM_MAX_ATTEMPTS = 3
LLM_RETRY_BACKOFF_SEC = 1.0
LLM_FALLBACK = {"topic": "other", "sentiment": "other"}

ES_URL = "https://elasticsearch-es-http.elastic.svc.cluster.local:9200"
ES_INDEX = "reddit_data"
ES_USERNAME_PATH = "/configs/default/shared-data/ES_USERNAME"
ES_PASSWORD_PATH = "/configs/default/shared-data/ES_PASSWORD"
ES_REQUEST_TIMEOUT_SECONDS = 10.0
ES_VERIFY_SSL = False
ES_DEDUP_ENABLED = True
ES_DEDUP_FAIL_OPEN = True

SYSTEM_PROMPT = """You are a Reddit post classifier. Classify the post by topic and sentiment.

Topics: weather, transport, outdoor, health, housing, work, food, social, news, other

Topic definitions:
- weather: weather, temperature, rain, wind, storms, bushfire/cyclone conditions
- transport: commuting, traffic, trains, buses, driving, parking, fuel prices, road closures
- outdoor: outdoor activities, sports, parks, beaches, camping, hiking, wildlife sightings
- health: physical health, sleep, mental health, illness, doctors, hospitals, medical services
- housing: renting, buying, houses/apartments, utilities, repairs, renovations, neighbours
- work: jobs, careers, salary, study, university, exams, assignments, work-related visas
- food: restaurants, cafes, takeaway, recipes, groceries, food shopping
- social: friends, dating, family, community, meetups, events
- news: politics, crime, public incidents, government, local/national news reports
- other: cannot tell or does not fit any category above

Rules:
- Return EXACTLY ONE topic — the single best match for the post's main subject.
- Do NOT pick a topic just because the post mentions it in passing.
- If two topics seem to fit equally, pick the one whose definition matches the CORE of the post.
- If nothing clearly fits, use "other".
- Sentiment must be exactly one of: positive, neutral, negative, other.
- Judge the author's tone, not the event itself (watch for sarcasm).
- Return strict JSON only.

Output format:
{"topic": "...", "sentiment": "..."}
"""


def _read_config(path: str) -> str:
    with open(path, "r") as f:
        return f.read().strip()


def _safe_parse_json(text: str) -> dict:
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    return {}


def _read_request_json():
    data = request.get_json(silent=True)
    if data is None:
        raw = request.get_data(as_text=True)
        data = json.loads(raw) if raw else {}
    if isinstance(data, str):
        data = json.loads(data)
    return data


def _coerce_tags(value):
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value if v not in (None, "")]
    text = str(value).strip()
    return [text] if text else []


def _llm_call_once(base_url: str, api_key: str, title: str, body: str) -> dict:
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Title: {title}\n\nBody: {body}"},
        ],
        "temperature": LLM_TEMPERATURE,
        "max_tokens": LLM_MAX_TOKENS,
        "response_format": {"type": "json_object"},
    }
    resp = requests.post(
        f"{base_url.rstrip('/')}/v1/chat/completions",
        json=payload,
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=LLM_TIMEOUT,
        verify=LLM_VERIFY_SSL,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    raw = _safe_parse_json(content)

    raw_topic = raw.get("topic") or raw.get("topics")
    if isinstance(raw_topic, list):
        raw_topic = raw_topic[0] if raw_topic else ""
    topic = str(raw_topic or "").strip().lower()
    if topic not in TOPIC_CANDIDATES:
        topic = "other"

    sentiment = str(raw.get("sentiment", "")).strip().lower()
    if sentiment not in SENTIMENT_CANDIDATES:
        sentiment = "other"

    return {"topic": topic, "sentiment": sentiment}


def _classify(title: str, body: str) -> dict:
    base_url = _read_config(LLM_BASE_URL_PATH)
    api_key = _read_config(LLM_API_KEY_PATH)

    last_exc = None
    for attempt in range(1, LLM_MAX_ATTEMPTS + 1):
        try:
            return _llm_call_once(base_url, api_key, title, body)
        except Exception as exc:
            last_exc = exc
            if attempt < LLM_MAX_ATTEMPTS:
                time.sleep(LLM_RETRY_BACKOFF_SEC * attempt)

    try:
        current_app.logger.warning(
            f"LLM classify failed after {LLM_MAX_ATTEMPTS} attempts, "
            f"falling back to {LLM_FALLBACK}: {last_exc!r}"
        )
    except Exception:
        pass
    return dict(LLM_FALLBACK)


def _filter_existing_ids(items: list) -> list:
    valid_items = []
    seen_ids_in_batch = set()
    skipped_no_id = 0
    skipped_dup_in_batch = 0

    for it in items:
        if not isinstance(it, dict):
            skipped_no_id += 1
            continue
        item_id = str(it.get("id") or "").strip()
        if not item_id:
            skipped_no_id += 1
            continue
        if item_id in seen_ids_in_batch:
            skipped_dup_in_batch += 1
            continue
        seen_ids_in_batch.add(item_id)
        valid_items.append((item_id, it))

    if not valid_items:
        try:
            current_app.logger.info(
                f"ES dedup: all {len(items)} items dropped before _mget "
                f"(no_id={skipped_no_id}, dup_in_batch={skipped_dup_in_batch})"
            )
        except Exception:
            pass
        return []

    if not ES_DEDUP_ENABLED:
        return [it for _, it in valid_items]

    ids = [iid for iid, _ in valid_items]
    try:
        auth = (_read_config(ES_USERNAME_PATH), _read_config(ES_PASSWORD_PATH))
        resp = requests.post(
            f"{ES_URL}/{ES_INDEX}/_mget",
            params={"_source": "false"},
            json={"ids": ids},
            auth=auth,
            verify=ES_VERIFY_SSL,
            timeout=ES_REQUEST_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        existing = {
            d["_id"] for d in resp.json().get("docs", []) if d.get("found")
        }
    except Exception as exc:
        body_excerpt = ""
        resp_obj = getattr(exc, "response", None)
        if resp_obj is not None:
            try:
                body_excerpt = (resp_obj.text or "")[:500]
            except Exception:
                pass
        try:
            current_app.logger.warning(
                f"ES dedup _mget failed (fail_open={ES_DEDUP_FAIL_OPEN}): "
                f"{exc!r} body={body_excerpt!r}"
            )
        except Exception:
            pass
        if ES_DEDUP_FAIL_OPEN:
            return [it for _, it in valid_items]
        return []

    new_items = [it for iid, it in valid_items if iid not in existing]
    try:
        current_app.logger.info(
            f"ES dedup: received={len(items)} valid={len(valid_items)} "
            f"existing_in_es={len(existing)} new={len(new_items)} "
            f"(no_id={skipped_no_id}, dup_in_batch={skipped_dup_in_batch})"
        )
    except Exception:
        pass
    return new_items


def _process_one(item: dict) -> dict:
    title = str(item.get("title", ""))
    body = str(item.get("body", ""))[:BODY_MAX_LENGTH]
    cls = _classify(title, body)

    return {
        "id": str(item.get("id", "")),
        "source": str(item.get("source", DEFAULT_SOURCE)),
        "city": str(item.get("subreddit") or item.get("city") or DEFAULT_CITY),
        "title": title,
        "body": body,
        "tags": _coerce_tags(item.get("link_flair_text")),
        "sentiment": cls["sentiment"],
        "topic": cls["topic"],
        "ingested_at": item.get("ingested_at") or item.get("collected_at"),
        "created_at": item.get("created_at") or item.get("created_utc"),
    }


def main() -> str:
    data = _read_request_json()

    items = data if isinstance(data, list) else [data]
    items = _filter_existing_ids(items)

    if not items:
        try:
            current_app.logger.info(
                "Reddit processor: nothing to do after ES dedup, returning []"
            )
        except Exception:
            pass
        return json.dumps([], ensure_ascii=False)

    with ThreadPoolExecutor(
        max_workers=min(LLM_CONCURRENCY, max(len(items), 1))
    ) as ex:
        processed = list(ex.map(_process_one, items))

    current_app.logger.info(
        f"Processed reddit items: {len(processed)} docs"
    )
    return json.dumps(processed, ensure_ascii=False)
