"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import json
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from weather_harvester_comm import CITIES, fetch_dwo_month, bulk_upsert_weather_docs


def update_yesterday_weather():
    melbourne_tz = ZoneInfo("Australia/Melbourne")

    today = datetime.now(melbourne_tz).date()
    yesterday = today - timedelta(days=1)

    yyyymm = yesterday.strftime("%Y%m")
    target_date = yesterday.strftime("%Y-%m-%d")

    all_docs = []

    for city, product_id in CITIES.items():
        try:
            docs = fetch_dwo_month(city, product_id, yyyymm)
            docs = [d for d in docs if d["date"] == target_date]

            if not docs:
                logging.warning("No row found for %s on %s", city, target_date)

            all_docs.extend(docs)

        except Exception as e:
            logging.exception("Failed to update %s on %s: %s", city, target_date, e)

    result = bulk_upsert_weather_docs(all_docs)

    return {
        "mode": "daily_update",
        "target_date": target_date,
        "docs": len(all_docs),
        "es": result,
    }


def main():
    logging.basicConfig(level=logging.INFO)

    result = update_yesterday_weather()

    return json.dumps(result)