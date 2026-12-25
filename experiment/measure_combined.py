"""Three-way rerun on identical Plex response bytes and SQLite snapshots."""
import argparse
import csv
import time
from contextlib import closing
from pathlib import Path

from combined import RawPlex, StrictLedger, compare, decode, snapshot
from fixtures import inventory, routes
from measure import cli_samples
from native import BloodLedger
from plex_artwork_sync.plex import PlexClient
from plex_artwork_sync.state import Ledger


def samples(writer, size, changes, count):
    before, current = inventory(size, changes)
    responses = routes(current)

    def get(method, path, *_):
        assert method == "GET"
        return responses[path.partition("?")[0]]

    plex = PlexClient("", "", requester=get)
    raw = RawPlex("", "", requester=get)
    with closing(StrictLedger(Path(":memory:"))) as ledger:
        ledger.baseline(before)
        prior = snapshot(ledger.db)
        pages = raw.inventory().framed()
        result = compare(prior, pages)
        jobs = [
            ("pipeline", "python", lambda: Ledger.diff(ledger, plex.inventory())),
            ("pipeline", "blood", lambda: BloodLedger.diff(ledger, plex.inventory())),
            ("pipeline", "combined", lambda: ledger.diff(raw.inventory())),
            ("export", "combined", lambda: snapshot(ledger.db)),
            ("frame", "combined", lambda: raw.inventory().framed()),
            ("parse_diff", "combined", lambda: compare(prior, pages)),
            ("decode", "combined", lambda: decode(result)),
        ]
        expected = Ledger.diff(ledger, plex.inventory())
        assert len(expected.items) == changes
        for i in range(count + 1):
            order = jobs[::(-1 if i % 2 else 1)]
            offset = i % len(jobs)
            for stage, engine, job in order[offset:] + order[:offset]:
                start = time.perf_counter_ns()
                value = job()
                ms = (time.perf_counter_ns() - start) / 1e6
                if stage in {"pipeline", "decode"}:
                    assert value == expected, (stage, engine, size, changes)
                del value
                if i:
                    writer.writerow([stage, size, changes, 0, engine, i, ms, ""])
    print("pipeline", size, changes, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output")
    parser.add_argument("--count", type=int, default=21)
    args = parser.parse_args()
    with open(args.output, "w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow("stage size changes delay_ms engine trial ms rss_bytes".split())
        for size in (2000, 50000):
            for changes in (0, size // 100, size):
                samples(writer, size, changes, args.count)
        cli_samples(writer, ["python", "blood", "combined"], args.count, False, args.output)
