"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import pytest

import weather_city_sensitivity
import weather_deep_dive_analysis
import weather_topic_sensitivity


def test_sentiment_score_ignores_other_for_scored_average():
    score, scored_posts, total_posts = weather_city_sensitivity._sentiment_score(
        {"positive": 3, "neutral": 1, "negative": 1, "other": 5}
    )

    assert score == pytest.approx(0.4)
    assert scored_posts == 5
    assert total_posts == 10


def test_pearson_returns_none_for_too_few_or_constant_values():
    assert weather_city_sensitivity._pearson([1, 2], [1, 2]) is None
    assert weather_city_sensitivity._pearson([1, 1, 1], [1, 2, 3]) is None
    assert weather_city_sensitivity._pearson([1, 2, 3], [1, 2, 3]) == pytest.approx(1.0)


def test_topic_weather_bins_use_fixed_weather_ranges():
    bins = weather_topic_sensitivity._weather_bins(
        "rainfall_mm",
        [0, 1, 5, 12],
        [0.2, 0.1, -0.1, -0.5],
    )

    assert [row["label"] for row in bins] == ["0 mm", "0-2 mm", "2-10 mm", ">10 mm"]
    assert [row["days"] for row in bins] == [1, 1, 1, 1]


def test_city_sensitivity_main_joins_reddit_and_weather(app, monkeypatch):
    monkeypatch.setattr(
        weather_city_sensitivity,
        "_fetch_reddit_counts",
        lambda start, end, cities: {
            ("melbourne", "2026-05-16"): {"positive": 3, "neutral": 0, "negative": 0, "other": 0},
            ("melbourne", "2026-05-17"): {"positive": 1, "neutral": 1, "negative": 1, "other": 0},
            ("melbourne", "2026-05-18"): {"positive": 0, "neutral": 0, "negative": 3, "other": 0},
        },
    )
    monkeypatch.setattr(
        weather_city_sensitivity,
        "_fetch_weather",
        lambda start, end, cities: {
            ("melbourne", "2026-05-16"): {"max_temp_c": 20},
            ("melbourne", "2026-05-17"): {"max_temp_c": 25},
            ("melbourne", "2026-05-18"): {"max_temp_c": 30},
        },
    )

    with app.test_request_context(
        "/?start_date=2026-05-16&end_date=2026-05-18&min_posts=1&min_days=3&city=Melbourne"
    ):
        body, status = weather_city_sensitivity.main()

    assert status == 200
    assert body["ok"] is True
    assert body["query"]["city"] == ["melbourne"]
    assert body["matched"]["joined_city_days"] == 3
    assert len(body["items"]) == 1
    assert body["items"][0]["city"] == "melbourne"
    assert body["items"][0]["weather_metric"] == "max_temp_c"
    assert body["items"][0]["weather_sentiment_correlation"] < 0


def test_weather_analysis_returns_400_for_bad_query_params(app):
    with app.test_request_context("/?start_date=bad-date"):
        body, status = weather_city_sensitivity.main()

    assert status == 400
    assert body["ok"] is False
    assert "YYYY-MM-DD" in body["error"]


def test_deep_dive_extreme_delta_is_reported(app, monkeypatch):
    monkeypatch.setattr(
        weather_deep_dive_analysis,
        "_fetch_reddit_counts",
        lambda start, end, cities, topics: {
            ("melbourne", "2026-05-10", "weather"): {"positive": 3, "neutral": 0, "negative": 0, "other": 0},
            ("melbourne", "2026-05-11", "weather"): {"positive": 3, "neutral": 0, "negative": 0, "other": 0},
            ("melbourne", "2026-05-12", "weather"): {"positive": 0, "neutral": 0, "negative": 3, "other": 0},
            ("melbourne", "2026-05-13", "weather"): {"positive": 0, "neutral": 0, "negative": 3, "other": 0},
        },
    )
    monkeypatch.setattr(
        weather_deep_dive_analysis,
        "_fetch_weather",
        lambda start, end, cities: {
            ("melbourne", "2026-05-10"): {"max_temp_c": 20},
            ("melbourne", "2026-05-11"): {"max_temp_c": 21},
            ("melbourne", "2026-05-12"): {"max_temp_c": 33},
            ("melbourne", "2026-05-13"): {"max_temp_c": 34},
        },
    )

    with app.test_request_context(
        "/?start_date=2026-05-10&end_date=2026-05-13&min_posts=1&min_days=3&min_bucket_days=2"
    ):
        body, status = weather_deep_dive_analysis.main()

    assert status == 200
    assert body["matched"]["joined_daily_city_topic_rows"] == 4
    assert len(body["extreme_topic_items"]) == 1
    item = body["extreme_topic_items"][0]
    assert item["topic"] == "weather"
    assert item["normal_avg_sentiment"] == pytest.approx(1.0)
    assert item["extreme_avg_sentiment"] == pytest.approx(-1.0)
    assert item["delta_sentiment"] == pytest.approx(-2.0)
