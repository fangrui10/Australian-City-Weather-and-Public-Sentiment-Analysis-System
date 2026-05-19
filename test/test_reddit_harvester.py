"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
from datetime import datetime, timezone

import pytest

import reddit_harvester


def test_normalize_submission_builds_expected_schema(monkeypatch):
    monkeypatch.setattr(
        reddit_harvester,
        "_iso_utc_now",
        lambda: "2026-05-19T00:00:00+00:00",
    )

    doc = reddit_harvester._normalize_submission(
        "melbourne",
        {
            "id": "abc123",
            "created_utc": 1740787200,
            "title": "Rain in Melbourne",
            "selftext": "Bring an umbrella.",
            "permalink": "/r/melbourne/comments/abc123/rain/",
            "author": "tester",
            "score": 7,
            "num_comments": 3,
            "link_flair_text": "Weather",
        },
    )

    assert doc["id"] == "t3_abc123"
    assert doc["source"] == "reddit"
    assert doc["subreddit"] == "melbourne"
    assert doc["text"] == "Rain in Melbourne\n\nBring an umbrella."
    assert doc["created_at"] == "2025-03-01T00:00:00+00:00"
    assert doc["ingested_at"] == "2026-05-19T00:00:00+00:00"
    assert doc["permalink"].startswith("https://www.reddit.com/r/melbourne/")
    assert doc["score"] == 7
    assert doc["num_comments"] == 3


def test_iter_subreddit_batches_filters_automoderator_and_duplicates(monkeypatch):
    pages = [
        [
            {"id": "one", "created_utc": 100, "author": "user", "title": "A"},
            {"id": "two", "created_utc": 101, "author": "AutoModerator", "title": "B"},
            {"id": "one", "created_utc": 102, "author": "user", "title": "Duplicate"},
        ],
        [],
    ]

    def fake_fetch_page(session, subreddit, after_epoch, end_epoch):
        return pages.pop(0)

    monkeypatch.setattr(reddit_harvester, "_fetch_page", fake_fetch_page)
    monkeypatch.setattr(reddit_harvester, "SLEEP_SECONDS", 0)

    batches = list(
        reddit_harvester._iter_subreddit_batches(
            session=object(),
            subreddit="sydney",
            start_epoch=99,
            end_epoch=200,
        )
    )

    assert len(batches) == 1
    assert [doc["platform_id"] for doc in batches[0]] == ["one"]


def test_resolve_start_epoch_uses_overlap_when_checkpoint_exists(monkeypatch):
    latest = int(datetime(2025, 3, 10, tzinfo=timezone.utc).timestamp())
    monkeypatch.setattr(reddit_harvester, "_latest_indexed_epoch", lambda auth, subreddit: latest)

    start, checkpoint = reddit_harvester._resolve_start_epoch(("u", "p"), "perth")

    assert checkpoint == latest
    assert start == latest - reddit_harvester.INCREMENTAL_OVERLAP_SECONDS


def test_resolve_start_epoch_falls_back_to_start_date_on_lookup_failure(monkeypatch):
    def raise_lookup_error(auth, subreddit):
        raise RuntimeError("ES unavailable")

    monkeypatch.setattr(reddit_harvester, "_latest_indexed_epoch", raise_lookup_error)

    start, checkpoint = reddit_harvester._resolve_start_epoch(("u", "p"), "hobart")

    assert checkpoint is None
    assert start == int(
        datetime.strptime(reddit_harvester.START_DATE, "%Y-%m-%d")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )
