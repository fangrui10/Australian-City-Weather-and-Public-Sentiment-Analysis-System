"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import math
from collections import defaultdict
from datetime import datetime, timezone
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
DEFAULT_MIN_POSTS = 5
COMPOSITE_PAGE_SIZE = 1000
MAX_COMPOSITE_PAGES = 200

WEATHER_FACTORS = {
    "Maximum temperature": "max_temp_c",
    "Rainfall": "rainfall_mm",
    "Wind speed": "wind_speed_3pm_kmh",
    "Humidity": "rh_3pm_pct",
}

WEATHER_UNITS = {
    "max_temp_c": "C",
    "rainfall_mm": "mm",
    "wind_speed_3pm_kmh": "km/h",
    "rh_3pm_pct": "%",
}

EXTREME_RULES = {
    "max_temp_c": {
        "normal_label": "18-25 C",
        "extreme_label": ">=32 C",
        "normal": lambda value: 18 <= value < 25,
        "extreme": lambda value: value >= 32,
    },
    "rainfall_mm": {
        "normal_label": "0 mm",
        "extreme_label": ">10 mm",
        "normal": lambda value: value == 0,
        "extreme": lambda value: value > 10,
    },
    "wind_speed_3pm_kmh": {
        "normal_label": "0-10 km/h",
        "extreme_label": ">=20 km/h",
        "normal": lambda value: 0 <= value < 10,
        "extreme": lambda value: value >= 20,
    },
    "rh_3pm_pct": {
        "normal_label": "40-60%",
        "extreme_label": ">=80%",
        "normal": lambda value: 40 <= value < 60,
        "extreme": lambda value: value >= 80,
    },
}

SENTIMENTS = {"positive", "neutral", "negative", "other"}


def _read_config(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read().strip()


def _auth() -> Tuple[str, str]:
    return _read_config(ES_USERNAME_PATH), _read_config(ES_PASSWORD_PATH)


def _date_param(name: str, default: str) -> str:
    value = request.args.get(name, default).strip()
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"{name} must use YYYY-MM-DD format")
    return value


def _default_end_date() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _parse_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(request.args.get(name, str(default)))
    except ValueError:
        raise ValueError(f"{name} must be an integer")
    if value < lo or value > hi:
        raise ValueError(f"{name} must be in [{lo}, {hi}]")
    return value


def _csv_param(name: str) -> List[str]:
    raw = request.args.get(name, "").strip()
    if not raw:
        return []
    return [part.strip().lower() for part in raw.split(",") if part.strip()]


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


def _reddit_filters(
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


def _fetch_reddit_counts(
    start_date: str,
    end_date: str,
    cities: List[str],
    topics: List[str],
) -> Dict[Tuple[str, str, str], Dict[str, int]]:
    counts = defaultdict(lambda: {"positive": 0, "neutral": 0, "negative": 0, "other": 0})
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
            "query": {"bool": {"filter": _reddit_filters(start_date, end_date, cities, topics)}},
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
            if sentiment not in SENTIMENTS:
                sentiment = "other"
            counts[(city, date, topic)][sentiment] += int(bucket.get("doc_count", 0))

        after_key = daily.get("after_key")
        if not buckets or not after_key:
            break

    return counts


def _fetch_weather(
    start_date: str,
    end_date: str,
    cities: List[str],
) -> Dict[Tuple[str, str], Dict[str, Any]]:
    filters: List[Dict[str, Any]] = [{"range": {"date": {"gte": start_date, "lte": end_date}}}]
    if cities:
        filters.append({"terms": {"city": cities}})

    body = {
        "size": 10000,
        "_source": ["city", "date"] + list(WEATHER_FACTORS.values()),
        "query": {"bool": {"filter": filters}},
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


def _sentiment_score(counts: Dict[str, int]) -> Tuple[Optional[float], int, int]:
    positive = counts.get("positive", 0)
    neutral = counts.get("neutral", 0)
    negative = counts.get("negative", 0)
    scored_posts = positive + neutral + negative
    total_posts = scored_posts + counts.get("other", 0)
    if scored_posts == 0:
        return None, scored_posts, total_posts
    return (positive - negative) / scored_posts, scored_posts, total_posts


def _pearson(xs: Iterable[float], ys: Iterable[float]) -> Optional[float]:
    pairs = [
        (float(x), float(y))
        for x, y in zip(xs, ys)
        if x is not None and y is not None
    ]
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
    if not values:
        return None
    return sum(values) / len(values)


def main():
    try:
        start_date = _date_param("start_date", DEFAULT_START_DATE)
        end_date = _date_param("end_date", _default_end_date())
        if start_date > end_date:
            return {"ok": False, "error": "start_date must be <= end_date"}, 400

        min_posts = _parse_int("min_posts", DEFAULT_MIN_POSTS, 1, 10000)
        min_days = _parse_int("min_days", 20, 3, 10000)
        min_bucket_days = _parse_int("min_bucket_days", 5, 1, 10000)
        cities = _csv_param("city")
        topics = _csv_param("topic")

        reddit_counts = _fetch_reddit_counts(start_date, end_date, cities, topics)
        weather = _fetch_weather(start_date, end_date, cities)

        by_city_topic_factor = defaultdict(lambda: {"weather": [], "sentiment": [], "posts": 0, "days": 0})
        by_extreme_topic = defaultdict(
            lambda: {
                "normal_sentiments": [],
                "extreme_sentiments": [],
                "normal_posts": 0,
                "extreme_posts": 0,
            }
        )
        joined_rows = 0

        for (city, date, topic), counts in reddit_counts.items():
            weather_doc = weather.get((city, date))
            if not weather_doc:
                continue
            score, scored_posts, total_posts = _sentiment_score(counts)
            if score is None or scored_posts < min_posts:
                continue
            joined_rows += 1

            for factor_label, metric in WEATHER_FACTORS.items():
                metric_value = weather_doc.get(metric)
                if metric_value is None:
                    continue

                city_topic_key = (factor_label, metric, city, topic)
                by_city_topic_factor[city_topic_key]["weather"].append(metric_value)
                by_city_topic_factor[city_topic_key]["sentiment"].append(score)
                by_city_topic_factor[city_topic_key]["posts"] += total_posts
                by_city_topic_factor[city_topic_key]["days"] += 1

                rule = EXTREME_RULES.get(metric)
                if not rule:
                    continue
                extreme_key = (factor_label, metric, topic)
                value = float(metric_value)
                if rule["normal"](value):
                    by_extreme_topic[extreme_key]["normal_sentiments"].append(score)
                    by_extreme_topic[extreme_key]["normal_posts"] += total_posts
                elif rule["extreme"](value):
                    by_extreme_topic[extreme_key]["extreme_sentiments"].append(score)
                    by_extreme_topic[extreme_key]["extreme_posts"] += total_posts

        city_topic_items = []
        for (factor_label, metric, city, topic), values in by_city_topic_factor.items():
            if values["days"] < min_days:
                continue
            corr = _pearson(values["weather"], values["sentiment"])
            city_topic_items.append(
                {
                    "weather_factor": factor_label,
                    "weather_metric": metric,
                    "weather_unit": WEATHER_UNITS.get(metric, ""),
                    "city": city,
                    "topic": topic,
                    "weather_sentiment_correlation": corr,
                    "impact": abs(corr) if corr is not None else None,
                    "posts": values["posts"],
                    "days": values["days"],
                }
            )

        extreme_topic_items = []
        for (factor_label, metric, topic), values in by_extreme_topic.items():
            normal = values["normal_sentiments"]
            extreme = values["extreme_sentiments"]
            if len(normal) < min_bucket_days or len(extreme) < min_bucket_days:
                continue
            normal_avg = _average(normal)
            extreme_avg = _average(extreme)
            delta = extreme_avg - normal_avg
            rule = EXTREME_RULES[metric]
            extreme_topic_items.append(
                {
                    "weather_factor": factor_label,
                    "weather_metric": metric,
                    "weather_unit": WEATHER_UNITS.get(metric, ""),
                    "topic": topic,
                    "normal_label": rule["normal_label"],
                    "extreme_label": rule["extreme_label"],
                    "normal_avg_sentiment": normal_avg,
                    "extreme_avg_sentiment": extreme_avg,
                    "delta_sentiment": delta,
                    "impact": abs(delta),
                    "normal_days": len(normal),
                    "extreme_days": len(extreme),
                    "normal_posts": values["normal_posts"],
                    "extreme_posts": values["extreme_posts"],
                }
            )

        city_topic_items.sort(
            key=lambda row: (
                row["weather_factor"],
                row["city"],
                -(row["impact"] if row["impact"] is not None else -1),
                row["topic"],
            )
        )
        extreme_topic_items.sort(
            key=lambda row: (
                row["weather_factor"],
                -(row["impact"] if row["impact"] is not None else -1),
                row["topic"],
            )
        )

        current_app.logger.info(
            "weather_deep_dive_analysis done: city_topic=%s extreme_topic=%s joined_rows=%s",
            len(city_topic_items),
            len(extreme_topic_items),
            joined_rows,
        )
        return {
            "ok": True,
            "query": {
                "start_date": start_date,
                "end_date": end_date,
                "min_posts": min_posts,
                "min_days": min_days,
                "min_bucket_days": min_bucket_days,
                "city": cities or "all",
                "topic": topics or "all",
            },
            "weather_factors": [
                {"label": label, "metric": metric}
                for label, metric in WEATHER_FACTORS.items()
            ],
            "matched": {
                "reddit_daily_city_topic_groups": len(reddit_counts),
                "weather_city_days": len(weather),
                "joined_daily_city_topic_rows": joined_rows,
            },
            "city_topic_items": city_topic_items,
            "extreme_topic_items": extreme_topic_items,
        }, 200

    except ValueError as exc:
        return {"ok": False, "error": str(exc)}, 400
    except Exception as exc:
        current_app.logger.exception("weather_deep_dive_analysis failed")
        return {"ok": False, "error": repr(exc)}, 500
