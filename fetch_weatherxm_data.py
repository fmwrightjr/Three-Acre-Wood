"""
fetch_weatherxm_data.py

Logs into your WeatherXM account, downloads recent readings for your
station, and saves them to a CSV file on your computer.

HOW TO USE (Mac):
1. Open Terminal.
2. Navigate to the folder where you saved this file, e.g.:
     cd ~/Downloads
3. Install the one library this script needs (only needed once):
     pip3 install requests
4. Run it:
     python3 fetch_weatherxm_data.py
5. It will ask for your WeatherXM email and password (the same ones you
   use in the phone app). Typing your password won't show any characters
   on screen — that's normal, just type it and press Enter.

Each time you run it, it fetches the last 7 days of readings and adds
any new rows to weatherxm_data.csv in the same folder. Hours you already
have are refreshed rather than duplicated, because the current hour's
reading keeps changing until the hour is over.
"""

import requests
import csv
import json
import os
import getpass
from datetime import date, datetime, timedelta, timezone

BASE_URL = "https://api.weatherxm.com/api/v1"
DEVICE_ID = "39a1f050-1e04-11ed-960f-d7d4cf200cc9"  # Uneven Fawn Anemometer (Stanardsville)
CSV_FILE = "weatherxm_data.csv"
DAYS_TO_FETCH = 7  # WeatherXM only keeps ~7 days of history available

# A second, public station we just display current conditions for (no
# login needed — this uses WeatherXM's public "cell" lookup, not the
# owner-only history endpoint).
UK_DEVICE_ID = "cbb1fe80-96aa-11ed-9972-4f669f2d96bd"  # Acrobatic Navy Ozone, Huntingdon UK
UK_CELL_INDEX = "8719432c6ffffff"
UK_STATION_FILE = "uk_station.json"

# Records when we last reached WeatherXM, so the page can tell whether the
# station is offline or this script simply hasn't run for a while.
CHECK_FILE = "station_check.json"


def login():
    # When run automatically (e.g. by GitHub Actions), credentials come
    # from environment variables instead of being typed in.
    email = os.environ.get("WEATHERXM_EMAIL")
    password = os.environ.get("WEATHERXM_PASSWORD")

    if not email or not password:
        print("Log in to WeatherXM (same email/password as the phone app).")
        email = input("Email: ").strip()
        password = getpass.getpass("Password: ")

    response = requests.post(
        f"{BASE_URL}/auth/login",
        json={"username": email, "password": password},
        timeout=30,
    )
    if response.status_code != 200:
        print(f"\nLogin failed ({response.status_code}): {response.text}")
        raise SystemExit(1)
    return response.json()["token"]


def fetch_day(token: str, day: date):
    """Fetch one day of readings. Returns None if the request failed."""
    url = f"{BASE_URL}/me/devices/{DEVICE_ID}/history"
    headers = {"Authorization": f"Bearer {token}"}
    params = {"fromDate": day.isoformat(), "toDate": day.isoformat()}

    response = requests.get(url, headers=headers, params=params, timeout=30)

    if response.status_code != 200:
        print(f"  -> Request failed for {day}: {response.status_code} {response.text[:200]}")
        return None

    data = response.json()
    # The API returns a day-level record with a nested "hourly" list of
    # actual readings inside it — unpack that so each hour becomes a row.
    day_records = data if isinstance(data, list) else [data]
    readings = []
    for day_record in day_records:
        if isinstance(day_record, dict) and "hourly" in day_record:
            readings.extend(day_record["hourly"])
        elif isinstance(day_record, dict):
            readings.append(day_record)
    return readings


def fetch_uk_station():
    """Fetch current conditions for the public UK station (no login needed)."""
    url = f"{BASE_URL}/cells/{UK_CELL_INDEX}/devices"
    response = requests.get(url, timeout=30)

    if response.status_code != 200:
        print(f"  -> UK station fetch failed: {response.status_code} {response.text[:200]}")
        return None

    data = response.json()
    devices = data if isinstance(data, list) else data.get("devices", [])
    for d in devices:
        if isinstance(d, dict) and d.get("id") == UK_DEVICE_ID:
            return d

    print("  -> UK station not found in cell response.")
    return None


def load_existing_rows():
    if not os.path.exists(CSV_FILE):
        return [], []
    with open(CSV_FILE, newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        fieldnames = reader.fieldnames or []
    return rows, fieldnames


def main():
    token = login()
    print("\nLogged in successfully. Fetching data...\n")

    existing_rows, existing_fields = load_existing_rows()
    rows_by_time = {row["timestamp"]: row for row in existing_rows if row.get("timestamp")}
    count_before = len(rows_by_time)
    all_keys = set(existing_fields)
    reached_weatherxm = False

    for i in range(DAYS_TO_FETCH):
        day = date.today() - timedelta(days=i)
        print(f"Fetching {day} ...")
        readings = fetch_day(token, day)
        if readings is None:
            continue
        if i == 0:
            reached_weatherxm = True

        for r in readings:
            if not isinstance(r, dict):
                continue
            ts = r.get("timestamp") or r.get("date") or r.get("time")
            if ts:
                r["timestamp"] = ts
                rows_by_time[ts] = {**rows_by_time.get(ts, {}), **r}
                all_keys.update(r.keys())

    if reached_weatherxm:
        with open(CHECK_FILE, "w") as f:
            json.dump({"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, f)

    if not rows_by_time:
        print("\nNo data returned. Double check the device ID and that your")
        print("account has access to this station's history.")
        return

    fieldnames = sorted(all_keys, key=lambda k: (k != "timestamp", k))

    with open(CSV_FILE, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows_by_time.values())

    print(f"\nDone. Added {len(rows_by_time) - count_before} new rows. Total rows in {CSV_FILE}: {len(rows_by_time)}.")

    print("\nFetching UK comparison station (Acrobatic Navy Ozone)...")
    uk_data = fetch_uk_station()
    if uk_data:
        with open(UK_STATION_FILE, "w") as f:
            json.dump(uk_data, f, indent=2)
        print(f"Saved UK station data to {UK_STATION_FILE}.")
    else:
        print("Could not fetch UK station data this run — leaving previous file as-is.")


if __name__ == "__main__":
    main()
