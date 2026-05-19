"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import json

import pytest

import enqueue


class FakeRedis:
    def __init__(self):
        self.calls = []

    def lpush(self, topic, payload):
        self.calls.append((topic, payload))


def test_enqueue_pushes_json_payload_to_header_topic(app, monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(enqueue.redis, "StrictRedis", lambda **kwargs: fake_redis)

    payload = {"id": "t3_1", "title": "Hello"}
    with app.test_request_context(
        json=payload,
        headers={"X-Fission-Params-Topic": "reddit_raw"},
    ):
        result = enqueue.main()

    assert result == "OK"
    assert fake_redis.calls == [
        ("reddit_raw", json.dumps(payload).encode("utf-8")),
    ]


def test_enqueue_surfaces_redis_errors(app, monkeypatch):
    class FailingRedis:
        def lpush(self, topic, payload):
            raise enqueue.redis.RedisError("redis down")

    monkeypatch.setattr(enqueue.redis, "StrictRedis", lambda **kwargs: FailingRedis())

    with app.test_request_context(
        json={"id": "t3_1"},
        headers={"X-Fission-Params-Topic": "reddit_raw"},
    ):
        with pytest.raises(enqueue.redis.RedisError):
            enqueue.main()
