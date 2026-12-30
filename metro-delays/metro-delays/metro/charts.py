"""Build charts.html, a single page of charts from the collected data."""
import json
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import median

from .config import TZ

MIN_ARRIVALS = 20                       # hide rates based on fewer arrivals than this
HOURS = [*range(4, 24), *range(0, 4)]   # Metro's day runs from early morning past midnight
FIRST_BIN, LAST_BIN = -3, 10            # delay chart, in minutes


def hour_name(h):
    return f"{h % 12 or 12} {'am' if h < 12 else 'pm'}"


def rates(examples, key):
    groups = defaultdict(list)
    for e in examples:
        groups[key(e)].append(e["late"])
    return {k: (100 * sum(v) / len(v), len(v)) for k, v in groups.items()}


def bar(label, stat, tip=None):
    rate, n = stat or (None, 0)
    shown = rate is not None and n >= MIN_ARRIVALS
    return {"label": label, "tip": tip or label, "value": rate if shown else None, "n": n}


def bin_name(b):
    if b == FIRST_BIN:
        return "More than 2 min shorter"
    if b == LAST_BIN:
        return "10+ min longer"
    return f"{-b - 1} to {-b} min shorter" if b < 0 else f"{b} to {b + 1} min longer"


def summarize(examples):
    delays = [e["extra_wait"] for e in examples]
    by_hour = rates(examples, lambda e: e["hour"])
    by_day = rates(examples, lambda e: e["service_date"])
    stations = [bar(k, v) for k, v in rates(examples, lambda e: e["station"]).items()]
    stations = sorted((s for s in stations if s["value"]), key=lambda s: (-s["value"], s["label"]))

    bins = defaultdict(int)
    for d in delays:
        bins[min(LAST_BIN, max(FIRST_BIN, d // 60))] += 1
    labels = {FIRST_BIN: "<\u22122", LAST_BIN: "10+"}
    return {
        "arrivals": len(examples),
        "late": 100 * sum(e["late"] for e in examples) / len(examples),
        "median": median(delays) / 60,
        "days": len(by_day),
        "hours": [bar(hour_name(h), by_hour.get(h)) for h in HOURS],
        "daily": [bar(f"{date.fromisoformat(d):%b} {int(d[-2:])}", by_day[d]) for d in sorted(by_day)],
        "stations": stations[:10],
        "delays": [{"label": labels.get(b, str(b).replace("-", "\u2212")), "tip": bin_name(b),
                    "value": bins[b], "late": b >= 5} for b in range(FIRST_BIN, LAST_BIN + 1)],
    }


def build(examples, now, note="", home=False):
    lines = sorted({e["route"] for e in examples})
    views = {"All lines": summarize(examples)}
    for line in lines:
        views[line.title()] = summarize([e for e in examples if e["route"] == line])
    by_line = rates(examples, lambda e: e["route"])
    line_bars = [bar(x.title(), by_line[x]) for x in lines]
    data = {
        "views": views,
        "lines": sorted(line_bars, key=lambda b: -(b["value"] if b["value"] is not None else -1)),
        "min": MIN_ARRIVALS, "note": note, "home": home,
        "updated": datetime.fromtimestamp(now, TZ).strftime("%b %d, %Y at %I:%M %p"),
    }
    template = Path(__file__).with_name("charts_template.html").read_text(encoding="utf-8")
    return template.replace("__DATA__", json.dumps(data).replace("<", "\\u003c"))
