"""Turn stored arrivals into labelled examples: how late was each train at each stop?

WMATA does not publish actual arrival times here, so the last prediction before a
train reaches a stop stands in for one. That only works if we were still watching
when it arrived. If the collector stopped 20 minutes earlier, the "last" prediction
is a guess, so rows whose last sighting is more than SETTLE_SECONDS before the
predicted arrival are dropped.
"""
from datetime import datetime

from .config import LATE_SECONDS, SETTLE_SECONDS, TZ


def examples(conn, now):
    rows = conn.execute(
        """SELECT * FROM arrivals
           WHERE predicted <= ? AND last_seen >= predicted - ?
           ORDER BY scheduled, trip_id, stop_id""", (now, SETTLE_SECONDS))
    out = []
    for r in rows:
        local = datetime.fromtimestamp(r["scheduled"], TZ)
        delay = r["predicted"] - r["scheduled"]
        out.append({
            "service_date": r["service_date"], "trip_id": r["trip_id"],
            "route": r["route_id"], "station": r["station"], "direction": r["direction"],
            "scheduled": r["scheduled"], "hour": local.hour, "weekend": local.weekday() >= 5,
            "delay_seconds": delay, "late": delay >= LATE_SECONDS,
        })
    return out
