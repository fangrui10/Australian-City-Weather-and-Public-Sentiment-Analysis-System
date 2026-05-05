import os
import requests


YYYYMM = "202604"   

OUTPUT_BASE_DIR = "bom_csv"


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


def download_city_csv(city: str, product_id: str, yyyymm: str, output_dir: str):
    url = BOM_DWO_CSV_URL.format(
        yyyymm=yyyymm,
        product_id=product_id,
    )

    filename = f"{city}_{product_id}_{yyyymm}.csv"
    filepath = os.path.join(output_dir, filename)

    print(f"Downloading {city}: {url}")

    try:
        resp = requests.get(
            url,
            timeout=30,
            headers={
                "User-Agent": "COMP90024-weather-csv-checker/1.0"
            },
        )

        resp.raise_for_status()

        with open(filepath, "w", encoding="utf-8", newline="") as f:
            f.write(resp.text)

        print(f"Saved: {filepath}")

    except requests.exceptions.HTTPError as e:
        print(f"HTTP error for {city}: {e}")

    except requests.exceptions.RequestException as e:
        print(f"Request failed for {city}: {e}")


def download_all_cities_one_month():
    if len(YYYYMM) != 6 or not YYYYMM.isdigit():
        raise ValueError("YYYYMM should look like 202605")

    output_dir = os.path.join(OUTPUT_BASE_DIR, YYYYMM)
    os.makedirs(output_dir, exist_ok=True)

    for city, product_id in CITIES.items():
        download_city_csv(
            city=city,
            product_id=product_id,
            yyyymm=YYYYMM,
            output_dir=output_dir,
        )


def main():
    download_all_cities_one_month()


if __name__ == "__main__":
    main()