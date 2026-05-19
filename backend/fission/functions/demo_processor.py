"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import json
import uuid
from datetime import datetime, timezone
from flask import request, current_app


def _read_request_json():


    data = request.get_json(silent=True)

    if data is None:
        raw = request.get_data(as_text=True)
        data = json.loads(raw) if raw else {}

    if isinstance(data, str):
        data = json.loads(data)

    return data


def _process_one(item: dict) -> dict:
    raw_id = item.get("id", str(uuid.uuid4()))
    raw_content = item.get("content", "")

    return {
        "id": str(raw_id),
        "content": (
            f"processed: {raw_content}; "
            f"processed_at={datetime.now(timezone.utc).isoformat()}"
        )
    }


def main() -> str:


    data = _read_request_json()

    if isinstance(data, list):
        processed = [_process_one(item) for item in data]
    else:
        processed = _process_one(data)

    current_app.logger.info(f"Processed demo data: {processed}")

    return json.dumps(processed)