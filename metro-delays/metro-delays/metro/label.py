"""Turn stored arrivals into labelled examples: how much longer than scheduled was the wait?

For each train we take the gap since the previous train on the same line, station and
direction, minus the gap the timetable called for around then.

We do not compare a train with its own timetable slot. WMATA often leaves a train attached
to an old slot, which makes regular service look an hour late.

WMATA gives estimates rather than sensor readings, so the last estimate before a train
arrives stands in for the arrival. Rows we stopped watching more than SETTLE_SECONDS
before the train was due are dropped.
"""
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime
from statistics import median

from .config import LATE_SECONDS, MAX_POLL_GAP, SETTLE_SECONDS, TZ

WINDOW = 40 * 60        # look this far either side for the scheduled spacing
SAME_TRAIN = 60         # two records this close together are one train
NO_SERVICE = 45 * 60    # a scheduled gap this long means the line was closed


def coverage(conn, since=0):
    """Stretches of time with no long break between successful fetches."""
    spans = []
    for (at,) in conn.execute("SELECT at FROM polls WHERE source = 'trains' AND ok AND rows "
                              "AND at >= ? ORDER BY at", (since,)):
        if spans and at - spans[-1][1] <= MAX_POLL_GAP:
            spans[-1][1] = at
        else:
            spans.append([at, at])
    return spans


def scheduled_gap(times, previous, arrived):
    """Typical timetable spacing around an arrival, or None if we cannot say."""
    near = times[bisect_left(times, min(previous, arrived - WINDOW)):
                 bisect_left(times, arrived + WINDOW)]
    gaps = [b - a for a, b in zip(near, near[1:]) if b - a >= SAME_TRAIN]
    if not gaps or max(gaps) >= NO_SERVICE:
        return None
    return median(gaps)


def examples(conn, now, since=0):
    """All measured waits, or only those from trains arriving after a given time."""
    planned = defaultdict(set)
    for r in conn.execute("SELECT route_id, station, direction, at FROM planned WHERE at >= ?",
                          (since - WINDOW,)):
        planned[r["route_id"], r["station"], r["direction"]].add(r["at"])

    actual = defaultdict(list)
    for r in conn.execute("SELECT * FROM arrivals WHERE predicted BETWEEN ? AND ? AND last_seen >= predicted - ? "
                          "ORDER BY predicted", (since, now, SETTLE_SECONDS)):
        actual[r["route_id"], r["station"], r["direction"]].append(r)

    spans, out = coverage(conn, since), []
    for key, rows in actual.items():
        times, previous = sorted(planned.get(key, ())), None
        for r in rows:
            arrived = r["predicted"]
            if previous is not None and arrived - previous < SAME_TRAIN:
                continue
            start, previous = previous, arrived
            # Both trains must fall inside one unbroken stretch, or we may have missed one between.
            if start is None or not any(a <= start and arrived <= b for a, b in spans):
                continue
            gap = scheduled_gap(times, start, arrived)
            if gap is None:
                continue
            local = datetime.fromtimestamp(arrived, TZ)
            extra = arrived - start - gap
            out.append({
                "service_date": r["service_date"], "trip_id": r["trip_id"],
                "route": key[0], "station": key[1], "direction": key[2],
                "arrived": arrived, "hour": local.hour, "weekend": local.weekday() >= 5,
                "wait": arrived - start, "scheduled_wait": gap,
                "extra_wait": extra, "late": extra >= LATE_SECONDS,
            })
    return sorted(out, key=lambda e: (e["arrived"], e["trip_id"], e["station"]))
