import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from flask import current_app, request


ES_URL = "https://elasticsearch-es-http.elastic.svc.cluster.local:9200"
REDDIT_INDEX = "reddit_data"
WEATHER_INDEX = "city_weather"

ES_USERNAME_PATH = "/configs/default/shared-data/ES_USERNAME"
ES_PASSWORD_PATH = "/configs/default/shared-data/ES_PASSWORD"
ES_TIMEOUT = 60
ES_VERIFY_SSL = False

DEFAULT_START_DATE = "2025-03-01"
DEFAULT_WEATHER_METRIC = "max_temp_c"
DEFAULT_MIN_POSTS = 5
MAX_COMPOSITE_PAGES = 200
COMPOSITE_PAGE_SIZE = 1000
MAX_DAILY_ROWS_RETURNED = 1500

VALID_WEATHER_METRICS = {
    "min_temp_c",
    "max_temp_c",
    "rainfall_mm",
    "evaporation_mm",
    "sunshine_hours",
    "gust_speed_kmh",
    "temp_9am_c",
    "rh_9am_pct",
    "cloud_9am_oktas",
    "wind_speed_9am_kmh",
    "pressure_9am_hpa",
    "temp_3pm_c",
    "rh_3pm_pct",
    "cloud_3pm_oktas",
    "wind_speed_3pm_kmh",
    "pressure_3pm_hpa",
}

SENTIMENT_WEIGHTS = {
    "positive": 1.0,
    "neutral": 0.0,
    "negative": -1.0,
}


def _read_config(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read().strip()


def _auth() -> Tuple[str, str]:
    return _read_config(ES_USERNAME_PATH), _read_config(ES_PASSWORD_PATH)


def _parse_csv_param(name: str) -> List[str]:
    raw = request.args.get(name, "").strip()
    if not raw:
        return []
    return [part.strip().lower() for part in raw.split(",") if part.strip()]


def _parse_int_param(name: str, default: int, min_value: int, max_value: int) -> int:
    raw = request.args.get(name, str(default))
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"'{name}' must be an integer")
    if value < min_value or value > max_value:
        raise ValueError(f"'{name}' must be in [{min_value}, {max_value}]")
    return value


def _date_param(name: str, default: str) -> str:
    value = request.args.get(name, default).strip()
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"'{name}' must use YYYY-MM-DD format")
    return value


def _default_end_date() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _es_post(path: str, body: Dict[str, Any]) -> Dict[str, Any]:
    resp = requests.post(
        f"{ES_URL.rstrip('/')}/{path.lstrip('/')}",
        json=body,
        auth=_auth(),
        verify=ES_VERIFY_SSL,
        timeout=ES_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()


def _build_reddit_filters(
    start_date: str,
    end_date: str,
    cities: List[str],
    topics: List[str],
) -> List[Dict[str, Any]]:
    filters: List[Dict[str, Any]] = [
        {
            "range": {
                "created_at": {
                    "gte": f"{start_date}T00:00:00Z",
                    "lte": f"{end_date}T23:59:59Z",
                }
            }
        }
    ]
    if cities:
        filters.append({"terms": {"city": cities}})
    if topics:
        filters.append({"terms": {"topic": topics}})
    return filters


def _fetch_reddit_daily_sentiments(
    start_date: str,
    end_date: str,
    cities: List[str],
    topics: List[str],
) -> Dict[Tuple[str, str, str], Dict[str, int]]:
    rows: Dict[Tuple[str, str, str], Dict[str, int]] = defaultdict(
        lambda: {"positive": 0, "neutral": 0, "negative": 0, "other": 0}
    )
    after_key: Optional[Dict[str, Any]] = None

    for _ in range(MAX_COMPOSITE_PAGES):
        composite: Dict[str, Any] = {
            "size": COMPOSITE_PAGE_SIZE,
            "sources": [
                {"city": {"terms": {"field": "city"}}},
                {
                    "date": {
                        "date_histogram": {
                            "field": "created_at",
                            "calendar_interval": "1d",
                            "format": "yyyy-MM-dd",
                        }
                    }
                },
                {"topic": {"terms": {"field": "topic"}}},
                {"sentiment": {"terms": {"field": "sentiment"}}},
            ],
        }
        if after_key:
            composite["after"] = after_key

        body = {
            "size": 0,
            "query": {"bool": {"filter": _build_reddit_filters(start_date, end_date, cities, topics)}},
            "aggs": {"daily": {"composite": composite}},
        }
        result = _es_post(f"{REDDIT_INDEX}/_search", body)
        daily = result.get("aggregations", {}).get("daily", {})
        buckets = daily.get("buckets", [])

        for bucket in buckets:
            key = bucket.get("key", {})
            city = str(key.get("city", "")).lower()
            date = str(key.get("date", ""))[:10]
            topic = str(key.get("topic", "other")).lower()
            sentiment = str(key.get("sentiment", "other")).lower()
            if sentiment not in SENTIMENT_WEIGHTS:
                sentiment = "other"
            rows[(city, date, topic)][sentiment] += int(bucket.get("doc_count", 0))

        after_key = daily.get("after_key")
        if not after_key or not buckets:
            break

    return rows


def _fetch_weather(
    start_date: str,
    end_date: str,
    cities: List[str],
    weather_metric: str,
) -> Dict[Tuple[str, str], Dict[str, Any]]:
    filters: List[Dict[str, Any]] = [
        {"range": {"date": {"gte": start_date, "lte": end_date}}},
    ]
    if cities:
        filters.append({"terms": {"city": cities}})

    body = {
        "size": 10000,
        "_source": [
            "city",
            "date",
            weather_metric,
            "max_temp_c",
            "min_temp_c",
            "rainfall_mm",
            "sunshine_hours",
            "cloud_3pm_oktas",
        ],
        "query": {"bool": {"filter": filters}},
        "sort": [{"date": {"order": "asc"}}, {"city": {"order": "asc"}}],
    }
    result = _es_post(f"{WEATHER_INDEX}/_search", body)

    weather: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for hit in result.get("hits", {}).get("hits", []):
        src = hit.get("_source", {})
        city = str(src.get("city", "")).lower()
        date = str(src.get("date", ""))[:10]
        if city and date:
            weather[(city, date)] = src
    return weather


def _sentiment_scores(counts: Dict[str, int]) -> Dict[str, Any]:
    positive = counts.get("positive", 0)
    neutral = counts.get("neutral", 0)
    negative = counts.get("negative", 0)
    other = counts.get("other", 0)
    scored_total = positive + neutral + negative
    total = scored_total + other

    if scored_total == 0:
        score = None
        positive_rate = None
        negative_rate = None
    else:
        score = (positive - negative) / scored_total
        positive_rate = positive / scored_total
        negative_rate = negative / scored_total

    return {
        "posts": total,
        "scored_posts": scored_total,
        "positive": positive,
        "neutral": neutral,
        "negative": negative,
        "other": other,
        "sentiment_score": score,
        "positive_rate": positive_rate,
        "negative_rate": negative_rate,
    }


def _pearson(xs: Iterable[float], ys: Iterable[float]) -> Optional[float]:
    pairs = [(float(x), float(y)) for x, y in zip(xs, ys) if x is not None and y is not None]
    n = len(pairs)
    if n < 3:
        return None
    mean_x = sum(x for x, _ in pairs) / n
    mean_y = sum(y for _, y in pairs) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in pairs)
    den_x = math.sqrt(sum((x - mean_x) ** 2 for x, _ in pairs))
    den_y = math.sqrt(sum((y - mean_y) ** 2 for _, y in pairs))
    if den_x == 0 or den_y == 0:
        return None
    return num / (den_x * den_y)


def _average(values: List[float]) -> Optional[float]:
    values = [v for v in values if v is not None]
    if not values:
        return None
    return sum(values) / len(values)


def _weather_bucket(metric: str, value: Optional[float]) -> str:
    if value is None:
        return "unknown"
    if metric in {"max_temp_c", "temp_3pm_c"}:
        if value < 18:
            return "cool"
        if value < 25:
            return "mild"
        if value < 32:
            return "warm"
        return "hot"
    if metric in {"min_temp_c", "temp_9am_c"}:
        if value < 8:
            return "cold"
        if value < 15:
            return "cool"
        if value < 22:
            return "mild"
        return "warm"
    if metric == "rainfall_mm":
        if value == 0:
            return "no_rain"
        if value <= 2:
            return "light_rain"
        if value <= 10:
            return "moderate_rain"
        return "heavy_rain"
    if metric == "sunshine_hours":
        if value < 3:
            return "low_sunshine"
        if value < 7:
            return "medium_sunshine"
        return "high_sunshine"
    if "cloud" in metric:
        if value <= 2:
            return "clear"
        if value <= 6:
            return "partly_cloudy"
        return "cloudy"
    return "low" if value < 0 else "measured"


def _summarise(rows: List[Dict[str, Any]], weather_metric: str) -> Dict[str, Any]:
    by_topic: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    by_bucket: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for row in rows:
        by_topic[row["topic"]].append(row)
        by_bucket[row["weather_bucket"]].append(row)

    topic_summary = []
    for topic, topic_rows in sorted(by_topic.items()):
        metric_values = [r[weather_metric] for r in topic_rows]
        scores = [r["sentiment_score"] for r in topic_rows]
        topic_summary.append(
            {
                "topic": topic,
                "days": len(topic_rows),
                "posts": sum(r["posts"] for r in topic_rows),
                "avg_weather_metric": _average(metric_values),
                "avg_sentiment_score": _average(scores),
                "weather_sentiment_correlation": _pearson(metric_values, scores),
            }
        )

    bucket_summary = []
    for bucket, bucket_rows in sorted(by_bucket.items()):
        bucket_summary.append(
            {
                "weather_bucket": bucket,
                "days": len(bucket_rows),
                "posts": sum(r["posts"] for r in bucket_rows),
                "avg_sentiment_score": _average([r["sentiment_score"] for r in bucket_rows]),
                "positive_rate": _average([r["positive_rate"] for r in bucket_rows]),
                "negative_rate": _average([r["negative_rate"] for r in bucket_rows]),
            }
        )

    return {
        "overall": {
            "daily_rows": len(rows),
            "posts": sum(r["posts"] for r in rows),
            "avg_sentiment_score": _average([r["sentiment_score"] for r in rows]),
            "weather_sentiment_correlation": _pearson(
                [r[weather_metric] for r in rows],
                [r["sentiment_score"] for r in rows],
            ),
        },
        "by_topic": topic_summary,
        "by_weather_bucket": bucket_summary,
    }


def main() -> Tuple[Dict[str, Any], int]:
    try:
        start_date = _date_param("start_date", DEFAULT_START_DATE)
        end_date = _date_param("end_date", _default_end_date())
        if start_date > end_date:
            return {"ok": False, "error": "start_date must be <= end_date"}, 400

        cities = _parse_csv_param("city")
        topics = _parse_csv_param("topic")
        weather_metric = request.args.get("weather_metric", DEFAULT_WEATHER_METRIC).strip()
        if weather_metric not in VALID_WEATHER_METRICS:
            return {
                "ok": False,
                "error": f"invalid weather_metric: {weather_metric}",
                "allowed_weather_metrics": sorted(VALID_WEATHER_METRICS),
            }, 400

        min_posts = _parse_int_param("min_posts", DEFAULT_MIN_POSTS, 1, 10000)
        include_daily = request.args.get("include_daily", "true").lower() != "false"

        reddit = _fetch_reddit_daily_sentiments(start_date, end_date, cities, topics)
        weather = _fetch_weather(start_date, end_date, cities, weather_metric)

        daily_rows: List[Dict[str, Any]] = []
        for (city, date, topic), counts in reddit.items():
            weather_doc = weather.get((city, date))
            if not weather_doc:
                continue
            metric_value = weather_doc.get(weather_metric)
            scores = _sentiment_scores(counts)
            if scores["scored_posts"] < min_posts or scores["sentiment_score"] is None:
                continue
            row = {
                "city": city,
                "date": date,
                "topic": topic,
                weather_metric: metric_value,
                "weather_bucket": _weather_bucket(weather_metric, metric_value),
                "max_temp_c": weather_doc.get("max_temp_c"),
                "min_temp_c": weather_doc.get("min_temp_c"),
                "rainfall_mm": weather_doc.get("rainfall_mm"),
                "sunshine_hours": weather_doc.get("sunshine_hours"),
                "cloud_3pm_oktas": weather_doc.get("cloud_3pm_oktas"),
                **scores,
            }
            daily_rows.append(row)

        daily_rows.sort(key=lambda r: (r["date"], r["city"], r["topic"]))
        summary = _summarise(daily_rows, weather_metric)

        payload: Dict[str, Any] = {
            "ok": True,
            "query": {
                "start_date": start_date,
                "end_date": end_date,
                "city": cities or "all",
                "topic": topics or "all",
                "weather_metric": weather_metric,
                "min_posts": min_posts,
            },
            "matched": {
                "reddit_daily_topic_groups": len(reddit),
                "weather_city_days": len(weather),
                "joined_daily_topic_rows": len(daily_rows),
            },
            "interpretation": {
                "sentiment_score": "(positive - negative) / (positive + neutral + negative)",
                "correlation": "Pearson correlation between the selected weather metric and daily sentiment_score. Positive means higher weather metric tends to align with more positive sentiment; negative means the opposite.",
            },
            "summary": summary,
        }
        if include_daily:
            payload["daily"] = daily_rows[:MAX_DAILY_ROWS_RETURNED]
            payload["daily_truncated"] = len(daily_rows) > MAX_DAILY_ROWS_RETURNED

        current_app.logger.info(
            "weather_sentiment_analysis done: rows=%s metric=%s cities=%s topics=%s",
            len(daily_rows),
            weather_metric,
            cities or "all",
            topics or "all",
        )
        return payload, 200

    except ValueError as exc:
        return {"ok": False, "error": str(exc)}, 400
    except Exception as exc:
        current_app.logger.exception("weather_sentiment_analysis failed")
        return {"ok": False, "error": repr(exc)}, 500
