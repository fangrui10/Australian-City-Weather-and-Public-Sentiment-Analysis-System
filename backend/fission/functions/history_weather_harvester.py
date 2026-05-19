"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import json
import logging

from weather_harvester_comm import CITIES, fetch_dwo_month, bulk_upsert_weather_docs


def month_range(start_yyyymm: str, end_yyyymm: str):
    start_year = int(start_yyyymm[:4])
    start_month = int(start_yyyymm[4:])

    end_year = int(end_yyyymm[:4])
    end_month = int(end_yyyymm[4:])

    year = start_year
    month = start_month

    while (year, month) <= (end_year, end_month):
        yield f"{year:04d}{month:02d}"

        month += 1
        if month == 13:
            month = 1
            year += 1


def backfill_weather_history(start_yyyymm: str, end_yyyymm: str):
    all_docs = []

    for city, product_id in CITIES.items():
        for yyyymm in month_range(start_yyyymm, end_yyyymm):
            try:
                docs = fetch_dwo_month(city, product_id, yyyymm)
                all_docs.extend(docs)
                logging.info("Fetched %s %s: %d docs", city, yyyymm, len(docs))

            except Exception as e:
                logging.exception("Failed to fetch %s %s: %s", city, yyyymm, e)

    result = bulk_upsert_weather_docs(all_docs)

    return {
        "mode": "backfill",
        "start_yyyymm": start_yyyymm,
        "end_yyyymm": end_yyyymm,
        "docs": len(all_docs),
        "es": result,
    }


def main():
    logging.basicConfig(level=logging.INFO)

    result = backfill_weather_history(
        start_yyyymm="202503",
        end_yyyymm="202605",
    )

    return json.dumps(result)