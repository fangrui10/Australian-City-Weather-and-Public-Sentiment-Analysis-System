"""Sample N docs from Elasticsearch (reddit_data) and re-classify them with the LLM.
"""
import json
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests
import urllib3

ES_URL = "https://127.0.0.1:9200"
ES_INDEX = "reddit_data"
ES_USER = "elastic"
ES_PASSWORD = "elastic"
ES_VERIFY_SSL = False
ES_TIMEOUT = 30

SAMPLE_SIZE = 100
RANDOM_SEED = 42

LLM_CONCURRENCY = 64


LLM_BASE_URL = "https://u825342-8rk1-97e924a9.bjb2.seetacloud.com:8443"
LLM_MODEL = "qwen3.5-9b4bit"
LLM_API_KEY = "ccc_team55"
LLM_TIMEOUT = (5, 60)
LLM_TEMPERATURE = 0.0
LLM_MAX_TOKENS = 128
LLM_VERIFY_SSL = False

SENTIMENT_CANDIDATES = ["positive", "negative", "neutral", "other"]
TOPIC_CANDIDATES = [
    "weather", "transport", "outdoor", "health", "housing",
    "work", "food", "social", "news", "other",
]
BODY_MAX_LENGTH = 1000


# SYSTEM_PROMPT = """You are a Reddit post classifier. Classify the post by topic and sentiment.
#
# Topics: weather, transport, outdoor, health, housing, work, food, social, news, other
#
# Topic definitions:
# - weather: weather, temperature, rain, wind, storms, bushfire/cyclone conditions
# - transport: commuting, traffic, trains, buses, driving, parking, fuel prices, road closures
# - outdoor: outdoor activities, sports, parks, beaches, camping, hiking, wildlife sightings
# - health: physical health, sleep, mental health, illness, doctors, hospitals, medical services
# - housing: renting, buying, houses/apartments, utilities, repairs, renovations, neighbours
# - work: jobs, careers, salary, study, university, exams, assignments, work-related visas
# - food: restaurants, cafes, takeaway, recipes, groceries, food shopping
# - social: friends, dating, family, community, meetups, events
# - news: politics, crime, public incidents, government, local/national news reports
# - other: cannot tell or does not fit any category above
#
# Rules:
# - Return 1 or 2 topics only.
# - The first topic must be the main topic.
# - Add a second topic only if it is also central to the post.
# - Do not add a topic just because it is briefly mentioned.
# - If nothing clearly fits, use ["other"].
# - Sentiment must be exactly one of: positive, neutral, negative, other.
# - Judge the author's tone, not the event itself.
# - Return strict JSON only.
#
# Output format:
# {"topics": ["..."], "sentiment": "..."}
# """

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

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "data"
OUTPUT_JSONL = OUTPUT_DIR / "llm_classification_results.jsonl"
OUTPUT_SUMMARY = OUTPUT_DIR / "llm_classification_summary.json"


urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def fetch_random_samples(n: int) -> list:
    query = {
        "size": n,
        "query": {
            "function_score": {
                "query": {"match_all": {}},
                "random_score": {"seed": RANDOM_SEED, "field": "_seq_no"},
                "boost_mode": "replace",
            }
        },
    }
    resp = requests.post(
        f"{ES_URL.rstrip('/')}/{ES_INDEX}/_search",
        json=query,
        auth=(ES_USER, ES_PASSWORD),
        verify=ES_VERIFY_SSL,
        timeout=ES_TIMEOUT,
    )
    resp.raise_for_status()
    return [hit["_source"] for hit in resp.json()["hits"]["hits"]]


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


def classify(title: str, body: str) -> dict:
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
        f"{LLM_BASE_URL.rstrip('/')}/v1/chat/completions",
        json=payload,
        headers={"Authorization": f"Bearer {LLM_API_KEY}"},
        timeout=LLM_TIMEOUT,
        verify=LLM_VERIFY_SSL,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]


    raw = _safe_parse_json(content)

    raw_topic = raw.get("topic")
    if raw_topic is None:
        raw_topic = raw.get("topics")
    if isinstance(raw_topic, list):
        raw_topic = raw_topic[0] if raw_topic else ""
    topic = str(raw_topic or "").strip().lower()
    if topic not in TOPIC_CANDIDATES:
        topic = "other"

    sentiment = str(raw.get("sentiment", "")).strip().lower()
    if sentiment not in SENTIMENT_CANDIDATES:
        sentiment = "other"

    return {"topic": topic, "sentiment": sentiment, "raw_content": content}


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print(f"[1/3] fetching {SAMPLE_SIZE} random docs from {ES_URL}/{ES_INDEX} ...")
    samples = fetch_random_samples(SAMPLE_SIZE)
    print(f"      got {len(samples)} docs")

    print(
        f"[2/3] classifying via {LLM_BASE_URL} model={LLM_MODEL} "
        f"(concurrency={LLM_CONCURRENCY}) ..."
    )
    topic_counter = Counter()
    sentiment_counter = Counter()
    fail_count = 0
    total_elapsed = 0.0
    print_lock = threading.Lock()
    progress = {"done": 0}
    records = [None] * len(samples)

    def _worker(idx_doc):
        idx, doc = idx_doc
        title = str(doc.get("title", ""))
        body = str(doc.get("body", ""))[:BODY_MAX_LENGTH]
        t0 = time.time()
        err = None
        try:
            cls = classify(title, body)
        except Exception as e:
            cls = {"topic": "", "sentiment": "", "raw_content": ""}
            err = repr(e)
        elapsed = time.time() - t0

        record = {
            "id": doc.get("id"),
            "city": doc.get("city"),
            "tags": doc.get("tags", []),
            "title": title,
            "body": body,
            "es_sentiment": doc.get("sentiment"),
            "es_topics": doc.get("topics"),
            "llm_sentiment": cls["sentiment"],
            "llm_topic": cls["topic"],
            "llm_raw_content": cls["raw_content"],
            "llm_error": err,
            "llm_elapsed_sec": round(elapsed, 3),
        }
        return idx, record, cls, err, elapsed

    wall_t0 = time.time()
    with ThreadPoolExecutor(max_workers=LLM_CONCURRENCY) as executor:
        futures = [executor.submit(_worker, (i, doc)) for i, doc in enumerate(samples)]
        for fut in as_completed(futures):
            idx, record, cls, err, elapsed = fut.result()
            records[idx] = record
            total_elapsed += elapsed

            if cls["topic"]:
                topic_counter[cls["topic"]] += 1
            if cls["sentiment"]:
                sentiment_counter[cls["sentiment"]] += 1
            if err:
                fail_count += 1

            with print_lock:
                progress["done"] += 1
                done = progress["done"]
                print(
                    f"  [{done:>3}/{len(samples)}] id={str(record['id']):<14} "
                    f"topic={cls['topic']!s:<10} sent={cls['sentiment']!s:<8} "
                    f"({elapsed:.2f}s){' ERR=' + err if err else ''}"
                )
    wall_elapsed = time.time() - wall_t0

    with OUTPUT_JSONL.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    summary = {
        "es_url": ES_URL,
        "es_index": ES_INDEX,
        "llm_model": LLM_MODEL,
        "concurrency": LLM_CONCURRENCY,
        "sample_size": len(samples),
        "fail_count": fail_count,
        "wall_elapsed_sec": round(wall_elapsed, 2),
        "sum_elapsed_sec": round(total_elapsed, 2),
        "avg_elapsed_sec": round(total_elapsed / max(len(samples), 1), 3),
        "throughput_per_sec": round(len(samples) / max(wall_elapsed, 1e-6), 2),
        "topic_distribution": dict(topic_counter.most_common()),
        "sentiment_distribution": dict(sentiment_counter.most_common()),
    }
    OUTPUT_SUMMARY.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"[3/3] done")
    print(f"      results : {OUTPUT_JSONL}")
    print(f"      summary : {OUTPUT_SUMMARY}")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
