"""Commands: python -m metro [live | charts | collect | collect --once | status | baseline]"""
import argparse
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

if not __package__:  # started with an editor's Run button instead of "python -m metro"
    import runpy
    sys.path[0] = str(Path(__file__).resolve().parent.parent)
    runpy.run_module("metro", run_name="__main__")
    sys.exit()

from . import baseline, charts, config, db, label


def status(conn):
    print("Latest fetch from each source:")
    # SQLite fills the other columns from the row that holds MAX(at).
    for r in conn.execute("SELECT source, MAX(at) AS at, ok, rows, error FROM polls GROUP BY source"):
        when = datetime.fromtimestamp(r["at"], config.TZ).strftime("%b %d %H:%M")
        print(f"  {r['source']:<10} {when}  {'ok, %d rows' % r['rows'] if r['ok'] else r['error']}")
    examples = label.examples(conn, int(time.time()))
    if not examples:
        print("No finished arrivals yet. Leave the collector running for about 15 minutes.")
        return
    print(f"\n{len(examples):,} arrivals measured. Share with a wait 5+ minutes longer than scheduled, by line:")
    for route in sorted({e["route"] for e in examples}):
        group = [e["late"] for e in examples if e["route"] == route]
        print(f"  {route:<10} {sum(group) / len(group):6.1%} of {len(group):,}")
    print("\nTrips by type:")
    for r in conn.execute("SELECT relationship, COUNT(*) AS n FROM trips GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {r['relationship']:<12} {r['n']:,}")


def main():
    parser = argparse.ArgumentParser(prog="python -m metro")
    parser.add_argument("command", nargs="?", default="live",
                        choices=["live", "charts", "collect", "status", "baseline"])
    parser.add_argument("--once", action="store_true", help="fetch one time, then stop")
    parser.add_argument("--server", action="store_true", help="live: run without opening a browser")
    args = parser.parse_args()

    if args.command == "live":
        from . import live
        live.run(config.db_path(), config.api_key(),
                 None if args.server else webbrowser.open)
        return

    if args.command == "collect":
        from .collect import Collector
        key = config.api_key()
        collector = Collector(db.connect(config.db_path()), key)
        if args.once:
            for source, result in collector.tick().items():
                print(f"{source:<10} {result}")
        else:
            print("Collecting every minute. Press Ctrl+C to stop.")
            try:
                collector.run_forever()
            except KeyboardInterrupt:
                print("\nStopped.")
        return

    conn = db.connect(config.db_path())
    if args.command == "status":
        status(conn)
        return
    if args.command == "charts":
        now = int(time.time())
        examples = label.examples(conn, now)
        if not examples:
            print("No finished arrivals yet. Let the collector run for about 15 minutes, then try again.")
            return
        page = config.ROOT / "charts.html"
        page.write_text(charts.build(examples, now), encoding="utf-8")
        print(f"Charts of {len(examples):,} arrivals saved to {page}")
        webbrowser.open(page.as_uri())
        return
    result = baseline.evaluate(label.examples(conn, int(time.time())))
    if not result["ready"]:
        print(f"{result['days']} of {result['needed']} days collected. Too early to score.")
        return
    print(f"Tested on {result['test']:,} arrivals from {result['test_from']} onward")
    print(f"Actually delayed:        {result['late_rate_test']:.1%}")
    print(f"Always guess the average: {result['brier_overall_rate']:.4f}")
    print(f"Baseline to beat:         {result['brier_baseline']:.4f}  (lower is better)")


if __name__ == "__main__":
    main()
