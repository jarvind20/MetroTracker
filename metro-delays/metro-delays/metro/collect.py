"""Poll WMATA and the National Weather Service, and store what comes back."""
import time
from collections import Counter
from datetime import datetime

import requests
from google.transit import gtfs_realtime_pb2 as rt

from . import config, schedule

USER_AGENT = "metro-delays (student project)"
RELATIONSHIP = rt.TripDescriptor.ScheduleRelationship


def http_fetch(url, key=None):
    headers = {"User-Agent": USER_AGENT}
    if key:
        headers["api_key"] = key
    response = requests.get(url, headers=headers, timeout=60)
    response.raise_for_status()
    return response


def save_trip_updates(conn, payload, now):
    feed = rt.FeedMessage()
    feed.ParseFromString(payload)
    platforms = {r["stop_id"]: r for r in conn.execute("SELECT * FROM platforms")}
    saved = 0
    with conn:
        for entity in feed.entity:
            if not entity.HasField("trip_update"):
                continue
            update = entity.trip_update
            trip = update.trip
            relationship = RELATIONSHIP.Name(trip.schedule_relationship)
            start = trip.start_date
            service_date = f"{start[:4]}-{start[4:6]}-{start[6:]}" if len(start) == 8 else None

            trip_id = trip.trip_id
            if relationship == "DUPLICATED":  # reuses another trip's ID
                trip_id += "@" + trip.start_time

            planned = {}
            if relationship == "SCHEDULED":
                planned = {r["stop_id"]: r for r in conn.execute(
                    "SELECT * FROM schedule WHERE trip_id = ?", (trip_id,))}

            # Arrivals only: the first stop has just a departure, which often shows the
            # timetable time even when the train leaves late.
            stops = [(s.stop_id, s.arrival.time) for s in update.stop_time_update
                     if s.arrival.time and s.stop_id in platforms]
            if trip.HasField("direction_id"):
                usual = trip.direction_id
            else:
                votes = Counter(platforms[s]["direction"] for s, _ in stops)
                usual = votes.most_common(1)[0][0] if votes else None

            for stop_id, predicted in stops:
                plan = planned.get(stop_id)
                if service_date is None:
                    service_date = (
                        schedule.nearest_service_date(plan["arrival_offset"], predicted) if plan
                        else datetime.fromtimestamp(predicted, config.TZ).date().isoformat())
                conn.execute(
                    """INSERT INTO arrivals VALUES (?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT DO UPDATE SET
                         predicted = excluded.predicted, last_seen = excluded.last_seen""",
                    (service_date, trip_id, stop_id, plan["route_id"] if plan else trip.route_id,
                     platforms[stop_id]["station"], plan["direction"] if plan else usual,
                     schedule.day_start(service_date) + plan["arrival_offset"] if plan else None,
                     predicted, now, now))
                saved += 1

            seen_date = service_date or datetime.fromtimestamp(now, config.TZ).date().isoformat()
            conn.execute(
                """INSERT INTO trips VALUES (?,?,?,?,?,?)
                   ON CONFLICT DO UPDATE SET
                     relationship = excluded.relationship, last_seen = excluded.last_seen""",
                (seen_date, trip_id, trip.route_id, relationship, now, now))
    return saved


def save_incidents(conn, data, now):
    incidents = data.get("Incidents") or []
    with conn:
        conn.executemany(
            """INSERT INTO incidents VALUES (?,?,?,?,?,?,?)
               ON CONFLICT DO UPDATE SET last_seen = excluded.last_seen""",
            [(i["IncidentID"], i.get("DateUpdated") or "", i.get("IncidentType"),
              i.get("LinesAffected"), i.get("Description"), now, now) for i in incidents])
    return len(incidents)


def save_weather(conn, data):
    p = data["properties"]
    value = lambda name: (p.get(name) or {}).get("value")
    with conn:
        conn.execute("INSERT OR REPLACE INTO weather VALUES (?,?,?,?,?)",
                     (p["timestamp"], value("temperature"), value("windSpeed"),
                      value("precipitationLastHour"), p.get("textDescription")))
    return 1


class Collector:
    def __init__(self, conn, key, fetch=http_fetch):
        self.conn, self.key, self.fetch = conn, key, fetch
        self.due = {}

    def _run(self, source, every, now, job):
        """Run one job if due. A failure is logged and never stops the other jobs."""
        if now < self.due.get(source, 0):
            return None
        try:
            rows, error = job(), None
        except Exception as exc:
            rows, error = 0, f"{type(exc).__name__}: {exc}"[:300]
        # After a failure, try again soon rather than waiting a whole day.
        self.due[source] = now + (every if error is None else min(every, 300))
        with self.conn:
            self.conn.execute("INSERT INTO polls VALUES (?,?,?,?,?)",
                              (now, source, error is None, rows, error))
        return error or f"{rows} rows"

    def tick(self, now=None):
        now = int(now or time.time())
        wmata = lambda url: self.fetch(url, self.key)
        jobs = [
            ("schedule", config.SCHEDULE_SECONDS,
             lambda: schedule.load(self.conn, wmata(config.STATIC_URL).content, now)),
            ("trains", 0,
             lambda: save_trip_updates(self.conn, wmata(config.TRIP_UPDATES_URL).content, now)),
            ("incidents", 0,
             lambda: save_incidents(self.conn, wmata(config.INCIDENTS_URL).json(), now)),
            ("weather", config.WEATHER_SECONDS,
             lambda: save_weather(self.conn, self.fetch(config.WEATHER_URL).json())),
        ]
        results = {name: self._run(name, every, now, job) for name, every, job in jobs}
        return {name: r for name, r in results.items() if r is not None}

    def run_forever(self):
        while True:
            started = time.time()
            stamp = datetime.now(config.TZ).strftime("%b %d %H:%M:%S")
            print(stamp, self.tick(), flush=True)
            time.sleep(max(1, config.POLL_SECONDS - (time.time() - started)))
