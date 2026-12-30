"""Live tracker: how long is the wait at each station right now, compared with the timetable?

Runs a small web server that only this computer can reach. On a public server, Caddy sits
in front of it (see DEPLOY.md). If "collect" is already running in another
window, the tracker reads what it saves. If not, the tracker does the collecting itself.
"""
import json
import os
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from statistics import median

from . import charts, config, db, label
from .collect import Collector
from .label import SAME_TRAIN, coverage, scheduled_gap

HISTORY = 3 * 3600      # how far back to look for the previous train
AHEAD = 2 * 3600
STALE_SECONDS = 180     # warn when the newest train data is older than this
PORT = 8765
HISTORY_DAYS = 7


def destinations(conn):
    """The usual last stop for each line and direction, such as Red toward Glenmont."""
    counts = defaultdict(lambda: defaultdict(int))
    # SQLite takes station from the row holding MAX(arrival_offset): the trip's last stop.
    for route, direction, station, _ in conn.execute(
            "SELECT route_id, direction, station, MAX(arrival_offset) FROM schedule GROUP BY trip_id"):
        counts[route, direction][station] += 1
    return {key: max(c, key=c.get) for key, c in counts.items()}


def waits(conn, now, last_poll):
    """One row per station, line and direction, for the gap between trains we are in now."""
    today = datetime.fromtimestamp(now, config.TZ).date()
    dates = [(today + timedelta(days=d)).isoformat() for d in (-1, 0, 1)]
    planned = defaultdict(set)
    for r in conn.execute("SELECT * FROM planned WHERE service_date IN (?,?,?) AND at BETWEEN ? AND ?",
                          (*dates, now - HISTORY, now + AHEAD)):
        planned[r["route_id"], r["station"], r["direction"]].add(r["at"])

    trains = defaultdict(list)
    for r in conn.execute("SELECT * FROM arrivals WHERE predicted BETWEEN ? AND ? ORDER BY predicted",
                          (now - HISTORY, now + AHEAD)):
        # A train still to come must be in the newest fetch; one that has passed must have
        # been watched until it arrived.
        fresh = (r["last_seen"] >= last_poll if r["predicted"] > now
                 else r["last_seen"] >= r["predicted"] - config.SETTLE_SECONDS)
        if fresh:
            trains[r["route_id"], r["station"], r["direction"]].append(r["predicted"])

    spans, out = coverage(conn, now - 86400), []
    watching_since = spans[-1][0] if spans else now
    for key, times in trains.items():
        past = [t for t in times if t <= now]
        coming = [t for t in times if t > now and (not past or t - past[-1] >= SAME_TRAIN)]
        if not coming:
            continue
        # A train that passed before we started watching may not be the latest one.
        previous = past[-1] if past and past[-1] >= watching_since else None
        plan = scheduled_gap(sorted(planned.get(key, ())), previous or now, coming[0])
        gap = coming[0] - previous if previous else None
        out.append({
            "line": key[0], "station": key[1], "direction": key[2],
            "previous": previous, "next": coming[0], "gap": gap, "scheduled": plan,
            "extra": gap - plan if gap is not None and plan is not None else None,
        })
    return out


def snapshot(conn, now, toward):
    polled = lambda source: conn.execute(
        "SELECT MAX(at) FROM polls WHERE source = ? AND ok", (source,)).fetchone()[0]
    last_poll = polled("trains")
    if last_poll is None:
        return {"now": now, "updated": None, "stale": True, "lines": [], "waits": [], "alerts": []}

    rows = waits(conn, now, last_poll)
    for r in rows:
        r["toward"] = toward.get((r["line"], r["direction"]))
    lines = []
    for line in sorted({r["line"] for r in rows}):
        known = [r for r in rows if r["line"] == line and r["extra"] is not None]
        lines.append({
            "line": line, "measured": len(known),
            "platforms": sum(r["line"] == line for r in rows),
            "long": sum(r["extra"] >= config.LATE_SECONDS for r in known),
            "gap": median(r["gap"] for r in known) if known else None,
            "scheduled": median(r["scheduled"] for r in known) if known else None,
        })
    alerts = [dict(r) for r in conn.execute(
        "SELECT type, lines, description FROM incidents WHERE last_seen >= ? ORDER BY first_seen DESC",
        (polled("incidents") or now + 1,))]
    return {"now": now, "updated": last_poll, "stale": now - last_poll > STALE_SECONDS,
            "lines": lines, "waits": rows, "alerts": alerts}


def should_collect(last_poll, last_own, now):
    """Collect every minute, but stand back while another window is already doing it."""
    if last_poll is None:
        return True
    return now - last_poll >= (config.POLL_SECONDS if last_poll == last_own else 2 * config.POLL_SECONDS)


def keep_collecting(path, key):
    conn = db.connect(path)
    collector, own = Collector(conn, key), None
    while True:
        try:
            now = int(time.time())
            last = conn.execute("SELECT MAX(at) FROM polls WHERE source = 'trains'").fetchone()[0]
            if should_collect(last, own, now):
                collector.tick(now)
                own = now
        except Exception as exc:  # keep the tracker alive, for example if the file is busy
            print(f"Collecting failed, will retry: {exc}", flush=True)
        time.sleep(3)


class Tracker:
    """Works out the snapshot at most every 5 seconds, however many tabs are open."""
    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        self.body, self.made = None, 0
        self.toward, self.toward_at = {}, 0

    def json(self):
        with self.lock:
            now = int(time.time())
            if self.body is None or now - self.made >= 5:
                conn = db.connect(self.path)
                try:
                    if not self.toward or now - self.toward_at > 3600:
                        self.toward, self.toward_at = destinations(conn), now
                    self.body, self.made = json.dumps(snapshot(conn, now, self.toward)).encode(), now
                finally:
                    conn.close()
            return self.body


class History:
    """The charts page for the past week, rebuilt at most once an hour."""
    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        self.body, self.made = None, 0

    def html(self):
        with self.lock:
            now = int(time.time())
            if self.body is None or now - self.made >= 3600:
                conn = db.connect(self.path)
                try:
                    examples = label.examples(conn, now, now - HISTORY_DAYS * 86400)
                finally:
                    conn.close()
                if not examples:
                    return (b"<!DOCTYPE html><title>No history yet</title><p>Not enough data yet. "
                            b"Try again in about 30 minutes. <a href='/'>Back to live waits</a></p>")
                self.body = charts.build(examples, now, home=True).encode()
                self.made = now
            return self.body


def make_server(tracker, port):
    history = History(tracker.path)
    page = Path(__file__).with_name("live.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?")[0]
            try:
                if path == "/":
                    self.reply(200, "text/html; charset=utf-8", page)
                elif path == "/history":
                    self.reply(200, "text/html; charset=utf-8", history.html())
                # WMATA's terms do not allow offering its data as an API to others, so this
                # answers only our own page, which sends this header.
                elif path == "/api/live" and self.headers.get("X-Tracker"):
                    self.reply(200, "application/json", tracker.json())
                else:
                    self.reply(404, "text/plain", b"Not found")
            except ConnectionError:
                pass  # the browser tab closed
            except Exception as exc:
                print(f"Could not build the page data: {exc}", flush=True)
                self.reply(500, "text/plain", b"Could not read the data")

        def reply(self, code, kind, body):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    class Server(ThreadingHTTPServer):
        allow_reuse_address = os.name != "nt"  # on Windows, reuse lets two trackers share a port
        daemon_threads = True

    return Server(("127.0.0.1", port), Handler)


def run(path, key, open_browser=None):
    """With no browser to open, this is a server: use exactly one port or stop."""
    db.connect(path).close()
    for port in range(PORT, PORT + (10 if open_browser else 1)):
        try:
            server = make_server(Tracker(path), port)
            break
        except OSError:
            continue
    else:
        raise SystemExit(f"Could not start: port {port} is already in use.")
    threading.Thread(target=keep_collecting, args=(path, key), daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Live tracker: {url}\nKeep this window open. Press Ctrl+C to stop.", flush=True)
    if open_browser:
        open_browser(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
