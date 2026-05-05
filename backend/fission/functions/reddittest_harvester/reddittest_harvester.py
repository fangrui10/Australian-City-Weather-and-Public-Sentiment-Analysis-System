import json
import os
import random
from urllib.request import Request, urlopen

from flask import current_app



DATA_FILE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "reddit_test.json"
)

ENQUEUE_URL = "http://router.fission/enqueue/reddittest_raw"

ENQUEUE_TIMEOUT = 5


_DATASET_CACHE = None


def _load_dataset() -> list:
    global _DATASET_CACHE

    if _DATASET_CACHE is None:
        with open(DATA_FILE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        if not isinstance(data, list):
            raise ValueError(
                f"{DATA_FILE_PATH} must be a list, actual is {type(data).__name__}"
            )

        _DATASET_CACHE = data

    return _DATASET_CACHE


def main() -> str:

    dataset = _load_dataset()

    if not dataset:
        current_app.logger.warning("reddit_test.json is empty, no data will be sent")
        return "EMPTY"

    item = random.choice(dataset)

    payload = json.dumps(item, ensure_ascii=False).encode("utf-8")

    req = Request(
        ENQUEUE_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urlopen(req, timeout=ENQUEUE_TIMEOUT) as response:
        response_body = response.read().decode("utf-8", errors="replace")

    current_app.logger.info(
        f"Harvested reddit item id={item.get('id')} "
        f"and enqueued to reddittest_raw, enqueue_response={response_body}"
    )

    return "OK"
