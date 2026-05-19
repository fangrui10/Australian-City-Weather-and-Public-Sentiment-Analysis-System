"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import csv
import io
import re
import json
import time
import random
import logging
from datetime import datetime

import requests


BOM_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
    ),
    "Accept": "text/csv,text/plain,*/*;q=0.8",
    "Accept-Language": "en-AU,en;q=0.9",
}


CITIES = {
    "sydney": "IDCJDW2124",
    "melbourne": "IDCJDW3033",
    "brisbane": "IDCJDW4019",
    "adelaide": "IDCJDW5081",
    "perth": "IDCJDW6111",
    "hobart": "IDCJDW7021",
    "darwin": "IDCJDW8014",
    "canberra": "IDCJDW2801",
}

BOM_DWO_CSV_URL = (
    "https://www.bom.gov.au/climate/dwo/{yyyymm}/text/{product_id}.{yyyymm}.csv"
)

ES_URL = "https://elasticsearch-es-http.elastic.svc.cluster.local:9200"
INDEX_NAME = "city_weather"

ES_USERNAME_PATH = "/configs/default/shared-data/ES_USERNAME"
ES_PASSWORD_PATH = "/configs/default/shared-data/ES_PASSWORD"

ES_TIMEOUT = 60
ES_VERIFY_SSL = False


def _read_config(path: str) -> str:
    with open(path, "r") as f:
        return f.read().strip()


def to_float(value):
    if value is None:
        return None

    s = str(value).strip().replace("\xa0", "")

    if s == "":
        return None

    if s.lower() in {"trace", "tr", "t"}:
        return 0.0

    s = re.sub(r"[^0-9.\-]", "", s)

    if s == "":
        return None

    try:
        return float(s)
    except ValueError:
        return None


def to_int(value):
    if value is not None and str(value).strip().lower().rstrip(".") == "calm":
        return 0
    v = to_float(value)
    if v is None:
        return None
    return int(v)


def to_str(value):
    if value is None:
        return None
    s = str(value).strip().replace("\xa0", "")
    return s if s else None

def parse_dwo_csv(csv_text: str, city: str, product_id: str):
    reader = csv.reader(io.StringIO(csv_text))
    docs = []

    for row in reader:
        if not row:
            continue

        row = [cell.strip() for cell in row]

        if len(row) < 22:
            continue

        date_raw = row[1]

        if not re.match(r"^\d{4}-\d{2}-\d{1,2}$", date_raw):
            continue

        try:
            date_str = datetime.strptime(date_raw, "%Y-%m-%d").strftime("%Y-%m-%d")
        except ValueError:
            continue

        doc = {
            "city": city,
            "product_id": product_id,
            "date": date_str,
            "min_temp_c": to_float(row[2]) if len(row) > 2 else None,
            "max_temp_c": to_float(row[3]) if len(row) > 3 else None,
            "rainfall_mm": to_float(row[4]) if len(row) > 4 else None,
            "evaporation_mm": to_float(row[5]) if len(row) > 5 else None,
            "sunshine_hours": to_float(row[6]) if len(row) > 6 else None,
            "gust_dir": to_str(row[7]) if len(row) > 7 else None,
            "gust_speed_kmh": to_int(row[8]) if len(row) > 8 else None,
            "gust_time": to_str(row[9]) if len(row) > 9 else None,
            "temp_9am_c": to_float(row[10]) if len(row) > 10 else None,
            "rh_9am_pct": to_int(row[11]) if len(row) > 11 else None,
            "cloud_9am_oktas": to_int(row[12]) if len(row) > 12 else None,
            "wind_dir_9am": to_str(row[13]) if len(row) > 13 else None,
            "wind_speed_9am_kmh": to_int(row[14]) if len(row) > 14 else None,
            "pressure_9am_hpa": to_float(row[15]) if len(row) > 15 else None,
            "temp_3pm_c": to_float(row[16]) if len(row) > 16 else None,
            "rh_3pm_pct": to_int(row[17]) if len(row) > 17 else None,
            "cloud_3pm_oktas": to_int(row[18]) if len(row) > 18 else None,
            "wind_dir_3pm": to_str(row[19]) if len(row) > 19 else None,
            "wind_speed_3pm_kmh": to_int(row[20]) if len(row) > 20 else None,
            "pressure_3pm_hpa": to_float(row[21]) if len(row) > 21 else None,
            "source": "BOM_DWO",
            "ingested_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        }

        docs.append(doc)

    return docs


def fetch_dwo_month(city: str, product_id: str, yyyymm: str):
    url = BOM_DWO_CSV_URL.format(yyyymm=yyyymm, product_id=product_id)
    headers = {
        **BOM_BROWSER_HEADERS,
        "Referer": (
            f"https://www.bom.gov.au/climate/dwo/{yyyymm}/html/"
            f"{product_id}.{yyyymm}.shtml"
        ),
    }

    last_err = None
    for attempt in range(3):
        time.sleep((1.5 + random.random()) * (attempt * 4 + 1))
        try:
            resp = requests.get(url, timeout=30, headers=headers)
            if resp.status_code == 200:
                return parse_dwo_csv(resp.text, city, product_id)
            if resp.status_code in (403, 429):
                logging.warning(
                    "BOM rate-limited %s (status=%s) attempt=%d, will retry",
                    url, resp.status_code, attempt,
                )
                last_err = requests.HTTPError(
                    f"{resp.status_code} for {url}", response=resp
                )
                continue
            resp.raise_for_status()
        except requests.RequestException as e:
            last_err = e
            continue

    raise last_err


def bulk_upsert_weather_docs(docs):
    if not docs:
        return {"upserted": 0}

    auth = (
        _read_config(ES_USERNAME_PATH),
        _read_config(ES_PASSWORD_PATH),
    )

    lines = []
    for doc in docs:
        doc_id = f"{doc['city']}-{doc['date']}"
        lines.append(json.dumps({"update": {"_index": INDEX_NAME, "_id": doc_id}}))
        lines.append(json.dumps({"doc": doc, "doc_as_upsert": True}))

    body = "\n".join(lines) + "\n"

    resp = requests.post(
        f"{ES_URL}/_bulk",
        data=body,
        headers={"Content-Type": "application/x-ndjson"},
        auth=auth,
        verify=ES_VERIFY_SSL,
        timeout=ES_TIMEOUT,
    )

    resp.raise_for_status()
    result = resp.json()

    if result.get("errors"):
        logging.error("Elasticsearch bulk error: %s", result)
        raise RuntimeError("Elasticsearch bulk upsert failed")

    return {"upserted": len(docs)}
