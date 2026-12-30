"""Settings, read from environment variables or a .env file in the project folder."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("America/New_York")

WMATA = "https://api.wmata.com"
TRIP_UPDATES_URL = f"{WMATA}/gtfs/rail-gtfsrt-tripupdates.pb"
STATIC_URL = f"{WMATA}/gtfs/rail-gtfs-static.zip"
INCIDENTS_URL = f"{WMATA}/Incidents.svc/json/Incidents"
# Reagan National Airport, the closest official weather station to downtown DC.
WEATHER_URL = "https://api.weather.gov/stations/KDCA/observations/latest"

POLL_SECONDS = 60
WEATHER_SECONDS = 15 * 60
SCHEDULE_SECONDS = 24 * 60 * 60

LATE_SECONDS = 5 * 60          # "delayed" means waiting 5+ minutes longer than scheduled
SETTLE_SECONDS = 3 * 60        # see label.py
MAX_POLL_GAP = 5 * 60          # a longer break in collecting splits the data


def load_env(path=ROOT / ".env"):
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def api_key():
    load_env()
    key = os.environ.get("WMATA_API_KEY", "")
    if not key or key == "your-key-here":
        raise SystemExit("No WMATA key found. Copy .env.example to .env and add your key.")
    return key


def db_path():
    load_env()
    return os.environ.get("METRO_DB") or str(ROOT / "metro_data.db")
