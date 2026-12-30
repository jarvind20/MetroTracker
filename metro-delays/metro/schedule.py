"""Load WMATA's published rail timetable (a GTFS zip) into the schedule table."""
import csv
import io
import zipfile
from datetime import date, datetime, time, timedelta

from .config import TZ


def parse_offset(text):
    """'25:10:00' -> seconds. GTFS hours pass 24 for trips that run after midnight."""
    h, m, s = text.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def day_start(service_date):
    """GTFS counts from noon minus 12 hours, which stays right on clock-change days."""
    noon = datetime.combine(date.fromisoformat(service_date), time(12), TZ)
    return int(noon.timestamp()) - 12 * 3600


def nearest_service_date(offset, predicted):
    """Pick the service day that puts the scheduled time closest to the prediction."""
    today = datetime.fromtimestamp(predicted, TZ).date()
    days = [(today + timedelta(days=d)).isoformat() for d in (-1, 0, 1)]
    return min(days, key=lambda d: abs(day_start(d) + offset - predicted))


def load(conn, zip_bytes):
    archive = zipfile.ZipFile(io.BytesIO(zip_bytes))

    def rows(name):
        with archive.open(name) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, "utf-8-sig"))

    stops = {r["stop_id"]: r for r in rows("stops.txt")}

    def station(stop_id):
        stop = stops.get(stop_id, {})
        parent = stops.get(stop.get("parent_station") or "", stop)
        return parent.get("stop_name") or stop_id

    trips = {r["trip_id"]: r for r in rows("trips.txt")}
    records = []
    for r in rows("stop_times.txt"):
        clock = r["arrival_time"] or r["departure_time"]
        trip = trips.get(r["trip_id"])
        if not clock.strip() or trip is None:
            continue
        direction = trip.get("direction_id") or None
        records.append((r["trip_id"], r["stop_id"], trip["route_id"], station(r["stop_id"]),
                        int(direction) if direction else None, parse_offset(clock)))
    if not records:
        raise ValueError("timetable has no usable stop times")
    with conn:  # replaced in one step, so a failed load keeps the old timetable
        conn.execute("DELETE FROM schedule")
        conn.executemany("INSERT OR REPLACE INTO schedule VALUES (?,?,?,?,?,?)", records)
    return len(records)
