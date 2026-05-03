import json
import uuid
from datetime import datetime, timezone
from flask import request, current_app


def _read_request_json():
    """
    尽量兼容 Fission MQTrigger 传入的不同 body 形式：
    - application/json
    - text/plain 但内容是 JSON 字符串
    - JSON string 再套一层
    """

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
    """
    Demo processor.

    输入：
      Redis list demo_raw 里的原始数据

    输出：
      处理后的 {id, content}

    返回值会被 Fission MQTrigger 写入 resptopic，也就是 demo_processed。
    """

    data = _read_request_json()

    if isinstance(data, list):
        processed = [_process_one(item) for item in data]
    else:
        processed = _process_one(data)

    current_app.logger.info(f"Processed demo data: {processed}")

    return json.dumps(processed)