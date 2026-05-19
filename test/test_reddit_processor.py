"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import json
import requests

import reddit_processor


class FakeResponse:
    def __init__(self, body=None, status_error=None):
        self._body = body or {}
        self._status_error = status_error
        self.text = json.dumps(self._body)

    def json(self):
        return self._body

    def raise_for_status(self):
        if self._status_error:
            raise self._status_error


def test_safe_parse_json_accepts_wrapped_llm_content():
    parsed = reddit_processor._safe_parse_json(
        "Sure, here is the result:\n{\"topic\": \"weather\", \"sentiment\": \"positive\"}"
    )

    assert parsed == {"topic": "weather", "sentiment": "positive"}


def test_coerce_tags_normalizes_empty_strings_and_lists():
    assert reddit_processor._coerce_tags(None) == []
    assert reddit_processor._coerce_tags(" Weather ") == ["Weather"]
    assert reddit_processor._coerce_tags(["A", "", None, 3]) == ["A", "3"]


def test_llm_call_once_sanitizes_invalid_topic_and_sentiment(monkeypatch):
    def fake_post(*args, **kwargs):
        return FakeResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"topic": "not-a-topic", "sentiment": "very happy"}
                            )
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(reddit_processor.requests, "post", fake_post)

    result = reddit_processor._llm_call_once("https://llm.example", "token", "Title", "Body")

    assert result == {"topic": "other", "sentiment": "other"}


def test_classify_returns_fallback_after_retries(monkeypatch):
    monkeypatch.setattr(reddit_processor, "_read_config", lambda path: "value")
    monkeypatch.setattr(reddit_processor, "_llm_call_once", lambda *args: (_ for _ in ()).throw(RuntimeError("down")))
    monkeypatch.setattr(reddit_processor.time, "sleep", lambda seconds: None)

    assert reddit_processor._classify("Title", "Body") == reddit_processor.LLM_FALLBACK


def test_filter_existing_ids_drops_missing_batch_duplicates_and_es_hits(monkeypatch):
    items = [
        {"id": "new", "title": "New"},
        {"id": "existing", "title": "Existing"},
        {"id": "new", "title": "Duplicate in batch"},
        {"title": "Missing id"},
        "not a dict",
    ]

    monkeypatch.setattr(reddit_processor, "_read_config", lambda path: "secret")
    monkeypatch.setattr(
        reddit_processor.requests,
        "post",
        lambda *args, **kwargs: FakeResponse(
            {"docs": [{"_id": "new", "found": False}, {"_id": "existing", "found": True}]}
        ),
    )

    result = reddit_processor._filter_existing_ids(items)

    assert result == [{"id": "new", "title": "New"}]


def test_filter_existing_ids_fail_open_keeps_valid_items(monkeypatch):
    items = [{"id": "a"}, {"id": "b"}]

    def fail_post(*args, **kwargs):
        raise requests.RequestException("ES down")

    monkeypatch.setattr(reddit_processor, "_read_config", lambda path: "secret")
    monkeypatch.setattr(reddit_processor.requests, "post", fail_post)
    monkeypatch.setattr(reddit_processor, "ES_DEDUP_FAIL_OPEN", True)

    assert reddit_processor._filter_existing_ids(items) == items


def test_process_one_truncates_body_and_maps_fields(monkeypatch):
    monkeypatch.setattr(
        reddit_processor,
        "_classify",
        lambda title, body: {"topic": "weather", "sentiment": "negative"},
    )

    processed = reddit_processor._process_one(
        {
            "id": "t3_1",
            "subreddit": "melbourne",
            "title": "Storm warning",
            "body": "x" * (reddit_processor.BODY_MAX_LENGTH + 10),
            "link_flair_text": "Weather",
            "created_at": "2025-03-01T00:00:00Z",
            "ingested_at": "2025-03-02T00:00:00Z",
        }
    )

    assert processed["id"] == "t3_1"
    assert processed["city"] == "melbourne"
    assert processed["topic"] == "weather"
    assert processed["sentiment"] == "negative"
    assert processed["tags"] == ["Weather"]
    assert len(processed["body"]) == reddit_processor.BODY_MAX_LENGTH
