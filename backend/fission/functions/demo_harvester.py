"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import json
import random
import uuid
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from flask import current_app


ENQUEUE_URL = "http://router.fission/enqueue/demo_raw"


def main() -> str:

    item = {
        "id": str(uuid.uuid4()),
        "content": (
            f"random={random.randint(0, 1000000)}, "
            f"created_at={datetime.now(timezone.utc).isoformat()}"
        )
    }

    payload = json.dumps(item).encode("utf-8")

    req = Request(
        ENQUEUE_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    with urlopen(req, timeout=5) as response:
        response_body = response.read().decode("utf-8", errors="replace")

    current_app.logger.info(
        f"Generated demo item and enqueued to demo_raw: {item}, "
        f"enqueue_response={response_body}"
    )

    return "OK"