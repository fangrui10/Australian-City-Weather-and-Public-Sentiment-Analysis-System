"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import json

import pytest

import reddit_add


class FakeBulkResponse:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self._body


def test_build_es_doc_requires_id_and_filters_allowed_fields():
    doc_id, body = reddit_add._build_es_doc(
        {
            "id": "t3_1",
            "source": "reddit",
            "city": "melbourne",
            "ignored": "not indexed",
        }
    )

    assert doc_id == "t3_1"
    assert body == {"id": "t3_1", "source": "reddit", "city": "melbourne"}

    with pytest.raises(ValueError):
        reddit_add._build_es_doc({"title": "missing id"})


def test_main_returns_success_for_empty_payload_without_es_call(app, monkeypatch):
    called = False

    def fake_post(*args, **kwargs):
        nonlocal called
        called = True

    monkeypatch.setattr(reddit_add.requests, "post", fake_post)

    with app.test_request_context(json=[]):
        body, status = reddit_add.main()

    assert status == 200
    assert body["created"] == 0
    assert body["received"] == 0
    assert called is False


def test_main_skips_docs_without_id(app, monkeypatch):
    monkeypatch.setattr(reddit_add, "_read_config", lambda path: "secret")

    captured = {}

    def fake_post(*args, **kwargs):
        captured["payload"] = kwargs["data"].decode("utf-8")
        return FakeBulkResponse({"items": [{"create": {"status": 201}}]})

    monkeypatch.setattr(reddit_add.requests, "post", fake_post)

    with app.test_request_context(json=[{"id": "a", "title": "A"}, {"title": "No id"}]):
        body, status = reddit_add.main()

    assert status == 200
    assert body["received"] == 2
    assert body["created"] == 1
    assert body["skipped_no_id"] == 1
    assert '"_id": "a"' in captured["payload"]
    assert "No id" not in captured["payload"]


def test_main_counts_duplicates_from_bulk_response(app, monkeypatch):
    monkeypatch.setattr(reddit_add, "_read_config", lambda path: "secret")
    monkeypatch.setattr(
        reddit_add.requests,
        "post",
        lambda *args, **kwargs: FakeBulkResponse(
            {
                "items": [
                    {"create": {"status": 201}},
                    {"create": {"status": 409}},
                ]
            }
        ),
    )

    with app.test_request_context(json=[{"id": "a"}, {"id": "b"}]):
        body, status = reddit_add.main()

    assert status == 200
    assert body["created"] == 1
    assert body["duplicates"] == 1
    assert [item["status"] for item in body["results"]] == [201, 409]


def test_main_returns_500_when_es_bulk_fails(app, monkeypatch):
    monkeypatch.setattr(reddit_add, "_read_config", lambda path: "secret")

    def fail_post(*args, **kwargs):
        raise RuntimeError("ES unavailable")

    monkeypatch.setattr(reddit_add.requests, "post", fail_post)

    with app.test_request_context(json={"id": "a"}):
        body, status = reddit_add.main()

    assert status == 500
    assert body["ok"] is False
    assert "ES unavailable" in body["error"]
