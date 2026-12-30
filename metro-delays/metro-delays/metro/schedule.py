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


def services_on(day, calendar, exceptions):
    """The service IDs that run on a date: the weekly pattern, then one-off changes."""
    stamp, weekday = day.strftime("%Y%m%d"), day.strftime("%A").lower()
    active = {r["service_id"] for r in calendar
              if r[weekday] == "1" and r["start_date"] <= stamp <= r["end_date"]}
    for r in exceptions:
        if r["date"] == stamp:
            (active.add if r["exception_type"] == "1" else active.discard)(r["service_id"])
    return active


def load(conn, zip_bytes, now):
    archive = zipfile.ZipFile(io.BytesIO(zip_bytes))

    def rows(name):
        with archive.open(name) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, "utf-8-sig"))

    def optional(name):  # GTFS requires only one of the two calendar files
        return list(rows(name)) if name in archive.namelist() else []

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
    first = {}
    for trip_id, *_, offset in records:
        first[trip_id] = min(offset, first.get(trip_id, offset))
    records = [(*r, int(r[-1] == first[r[0]])) for r in records]

    calendar, exceptions = optional("calendar.txt"), optional("calendar_dates.txt")
    today = datetime.fromtimestamp(now, TZ).date()
    planned, dates = [], []
    for shift in (-1, 0, 1):
        day = today + timedelta(days=shift)
        active, start = services_on(day, calendar, exceptions), day_start(day.isoformat())
        dates.append((day.isoformat(),))
        # Trains depart their first stop rather than arrive, so it has no arrival to compare.
        planned += [(day.isoformat(), route, name, direction, start + offset)
                    for trip_id, _, route, name, direction, offset, origin in records
                    if not origin and trips[trip_id]["service_id"] in active]
    if not any(p[0] == today.isoformat() for p in planned):
        raise ValueError(f"timetable lists no trains for {today}")

    with conn:  # replaced in one step, so a failed load keeps the old timetable
        conn.execute("DELETE FROM schedule")
        conn.executemany("INSERT OR REPLACE INTO schedule VALUES (?,?,?,?,?,?,?)", records)
        conn.execute("DELETE FROM platforms")
        # Platforms can serve both directions during track work, so keep the usual one.
        conn.execute("""INSERT OR REPLACE INTO platforms
                        SELECT stop_id, station, direction FROM schedule
                        GROUP BY stop_id, station, direction ORDER BY COUNT(*)""")
        conn.executemany("DELETE FROM planned WHERE service_date = ?", dates)
        conn.executemany("INSERT INTO planned VALUES (?,?,?,?,?)", planned)
    return len(records)
