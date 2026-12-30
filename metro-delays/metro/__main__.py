"""Commands: python -m metro [collect | collect --once | status | baseline]"""
import argparse
import time
from datetime import datetime

from . import baseline, config, db, label


def status(conn):
    print("Latest fetch from each source:")
    # SQLite fills the other columns from the row that holds MAX(at).
    for r in conn.execute("SELECT source, MAX(at) AS at, ok, rows, error FROM polls GROUP BY source"):
        when = datetime.fromtimestamp(r["at"], config.TZ).strftime("%b %d %H:%M")
        print(f"  {r['source']:<10} {when}  {'ok, %d rows' % r['rows'] if r['ok'] else r['error']}")
    examples = label.examples(conn, int(time.time()))
    if not examples:
        print("No finished arrivals yet. Leave the collector running for about 30 minutes.")
        return
    print(f"\n{len(examples):,} arrivals measured. Share running 5+ minutes late, by line:")
    for route in sorted({e["route"] for e in examples}):
        group = [e["late"] for e in examples if e["route"] == route]
        print(f"  {route:<10} {sum(group) / len(group):6.1%} of {len(group):,}")
    print("\nTrips by type:")
    for r in conn.execute("SELECT relationship, COUNT(*) AS n FROM trips GROUP BY 1 ORDER BY 2 DESC"):
        print(f"  {r['relationship']:<12} {r['n']:,}")


def main():
    parser = argparse.ArgumentParser(prog="python -m metro")
    parser.add_argument("command", choices=["collect", "status", "baseline"])
    parser.add_argument("--once", action="store_true", help="fetch one time, then stop")
    args = parser.parse_args()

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
    result = baseline.evaluate(label.examples(conn, int(time.time())))
    if not result["ready"]:
        print(f"{result['days']} of {result['needed']} days collected. Too early to score.")
        return
    print(f"Tested on {result['test']:,} arrivals from {result['test_from']} onward")
    print(f"Actually late:           {result['late_rate_test']:.1%}")
    print(f"Always guess the average: {result['brier_overall_rate']:.4f}")
    print(f"Baseline to beat:         {result['brier_baseline']:.4f}  (lower is better)")


if __name__ == "__main__":
    main()
