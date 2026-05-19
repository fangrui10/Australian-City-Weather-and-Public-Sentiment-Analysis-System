"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
from datetime import datetime

import history_weather_harvester
import realtime_weather_harvester
import weather_harvester_comm


def test_numeric_converters_handle_bom_special_values():
    assert weather_harvester_comm.to_float("Trace") == 0.0
    assert weather_harvester_comm.to_float(" 12.5 mm") == 12.5
    assert weather_harvester_comm.to_float("") is None
    assert weather_harvester_comm.to_float("not available") is None
    assert weather_harvester_comm.to_int("Calm") == 0
    assert weather_harvester_comm.to_int("18 km/h") == 18
    assert weather_harvester_comm.to_str("  SW ") == "SW"


def test_parse_dwo_csv_extracts_weather_docs_and_skips_invalid_rows(monkeypatch):
    class FixedDateTime(datetime):
        @classmethod
        def utcnow(cls):
            return cls(2026, 5, 19, 1, 2, 3)

    monkeypatch.setattr(weather_harvester_comm, "datetime", FixedDateTime)
    valid_row = [
        "Station",
        "2026-05-18",
        "10.1",
        "22.4",
        "Trace",
        "",
        "7.5",
        "N",
        "35",
        "14:20",
        "15.0",
        "60",
        "3",
        "NW",
        "Calm",
        "1012.4",
        "21.0",
        "55",
        "2",
        "SW",
        "18",
        "1010.1",
    ]
    csv_text = "\n".join(
        [
            "too,short",
            ",".join(valid_row),
            ",".join(["Station", "invalid-date"] + [""] * 20),
        ]
    )

    docs = weather_harvester_comm.parse_dwo_csv(csv_text, "melbourne", "IDCJDW3033")

    assert len(docs) == 1
    assert docs[0]["city"] == "melbourne"
    assert docs[0]["date"] == "2026-05-18"
    assert docs[0]["rainfall_mm"] == 0.0
    assert docs[0]["wind_speed_9am_kmh"] == 0
    assert docs[0]["wind_speed_3pm_kmh"] == 18
    assert docs[0]["ingested_at"] == "2026-05-19T01:02:03Z"


def test_bulk_upsert_weather_docs_returns_zero_for_empty_input(monkeypatch):
    called = False

    def fake_post(*args, **kwargs):
        nonlocal called
        called = True

    monkeypatch.setattr(weather_harvester_comm.requests, "post", fake_post)

    assert weather_harvester_comm.bulk_upsert_weather_docs([]) == {"upserted": 0}
    assert called is False


def test_month_range_crosses_year_boundary():
    assert list(history_weather_harvester.month_range("202511", "202602")) == [
        "202511",
        "202512",
        "202601",
        "202602",
    ]


def test_backfill_weather_history_continues_after_city_month_failure(monkeypatch):
    monkeypatch.setattr(history_weather_harvester, "CITIES", {"melbourne": "MEL", "sydney": "SYD"})

    def fake_fetch(city, product_id, yyyymm):
        if city == "melbourne" and yyyymm == "202503":
            raise RuntimeError("BOM down")
        return [{"city": city, "date": f"{yyyymm[:4]}-{yyyymm[4:]}-01"}]

    monkeypatch.setattr(history_weather_harvester, "fetch_dwo_month", fake_fetch)
    monkeypatch.setattr(
        history_weather_harvester,
        "bulk_upsert_weather_docs",
        lambda docs: {"upserted": len(docs)},
    )

    result = history_weather_harvester.backfill_weather_history("202503", "202504")

    assert result["mode"] == "backfill"
    assert result["docs"] == 3
    assert result["es"] == {"upserted": 3}


def test_update_yesterday_weather_keeps_only_target_date(monkeypatch):
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 5, 19, tzinfo=tz)

    monkeypatch.setattr(realtime_weather_harvester, "datetime", FixedDateTime)
    monkeypatch.setattr(realtime_weather_harvester, "CITIES", {"melbourne": "MEL"})
    monkeypatch.setattr(
        realtime_weather_harvester,
        "fetch_dwo_month",
        lambda city, product_id, yyyymm: [
            {"city": city, "date": "2026-05-17"},
            {"city": city, "date": "2026-05-18"},
        ],
    )
    monkeypatch.setattr(
        realtime_weather_harvester,
        "bulk_upsert_weather_docs",
        lambda docs: {"upserted": len(docs), "docs": docs},
    )

    result = realtime_weather_harvester.update_yesterday_weather()

    assert result["mode"] == "daily_update"
    assert result["target_date"] == "2026-05-18"
    assert result["docs"] == 1
    assert result["es"]["docs"] == [{"city": "melbourne", "date": "2026-05-18"}]
