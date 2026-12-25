"""Run from the checkout root with PYTHONPATH=src."""
import argparse
import csv
import subprocess
import sys
import time
from pathlib import Path

from fixtures import HERE, SRC, fixture, inventory
from plex_artwork_sync.models import DiffEntry, DiffResult
from plex_artwork_sync.state import Ledger


def cli_samples(writer, engines, count, profile, output):
    for size, changes, delay, args in (
        (0, 0, 0, ["--help"]),
        (2000, 0, 0, ["diff"]),
        (2000, 20, 0, ["sync", "--dry-run"]),
        (2000, 20, 5, ["sync", "--dry-run"]),
        (50000, 0, 0, ["diff"]),
        (50000, 20, 0, ["sync", "--dry-run"]),
    ):
        with fixture(size, changes, delay_ms=delay) as (invoke, requests, state):
            if profile and changes and not delay:
                result, _, _ = invoke(*args, profile=True)
                assert result.returncode == 0, result
                (Path(output).parent / f"profile-{size}.txt").write_text(state.with_name("profile").read_text())
            for i in range(count + 1):
                outputs = []
                order = engines[::(-1 if i % 2 else 1)]
                if len(engines) > 2:
                    offset = i % len(engines)
                    order = order[offset:] + order[:offset]
                for engine in order:
                    result, ms, rss = invoke(*args, engine=engine)
                    assert result.returncode == 0, result
                    outputs.append((result.stdout, result.stderr, tuple(requests)))
                    assert len(requests) == (3 + changes if size else 0), requests
                    if changes:
                        assert f"Dry run: {changes} matched, 0 unmatched" in result.stdout, result
                    elif size:
                        assert result.stdout.startswith("No Plex movie"), result
                    if i:
                        writer.writerow([args[0], size, changes, delay, engine, i, ms, rss])
                assert all(o == outputs[0] for o in outputs)
            print("CLI", size, changes, delay, flush=True)


def python_samples(writer, count):
    for size in (2000, 50000):
        for changes in (0, size // 100, size):
            prior, current = inventory(size, changes)
            db = Ledger(Path(":memory:"))
            db.baseline(prior)
            rows = list(db.db.execute("SELECT * FROM inventory"))
            for i in range(count + 1):
                for name, job in (("ledger", lambda: db.diff(current)),
                                  ("sql", lambda: list(db.db.execute("SELECT * FROM inventory"))),
                                  ("python_core", lambda: python_core(rows, current))):
                    start = time.perf_counter_ns()
                    result = job()
                    ms = (time.perf_counter_ns() - start) / 1e6
                    if name != "sql":
                        assert len(result.items) == changes
                    del result
                    if i:
                        writer.writerow([name, size, changes, 0, "python", i, ms, ""])
            db.close()


def python_core(rows, current):
    # Mirror the original Ledger.diff after baseline detection and SQL materialization.
    prior = {row["rating_key"]: row for row in rows}
    entries = []
    for item in current:
        row = prior.get(item.rating_key)
        if row is None:
            entries.append(DiffEntry("new", item))
        elif Ledger._changed(row, item):
            entries.append(DiffEntry("changed", item))
    return DiffResult(needs_baseline=False, items=tuple(entries))


def python_flags(rows, current):
    # Same input and output semantics as classify. Index creation is timed on both sides.
    prior = {row["rating_key"]: row for row in rows}
    flags = bytearray(len(current))
    for i, item in enumerate(current):
        row = prior.get(item.rating_key)
        if row is None:
            flags[i] = 1
        elif Ledger._changed(row, item):
            flags[i] = 2
    return bytes(flags)


def paired_samples(writer, count):
    from native import BloodLedger, classify, decode, pack

    # Time the first dynamic load and symbol binding in a fresh interpreter.
    code = (
        "import time, native; start = time.perf_counter_ns(); native.library(); "
        "print((time.perf_counter_ns() - start) / 1e6)"
    )
    for i in range(count + 1):
        ms = float(subprocess.check_output(
            [sys.executable, "-c", code], cwd=HERE, env={"PYTHONPATH": str(SRC)}
        ))
        if i:
            writer.writerow(["load", 0, 0, 0, "blood", i, ms, ""])
    for size in (2000, 50000):
        for changes in (0, size // 100, size):
            prior, current = inventory(size, changes)
            db = BloodLedger(Path(":memory:"))
            db.baseline(prior)
            rows = list(db.db.execute("SELECT * FROM inventory"))
            packed = pack(rows, current)
            flags = python_flags(rows, current)
            expected = Ledger.diff(db, current)
            assert len(expected.items) == changes
            assert classify(*packed, size) == flags
            assert decode(current, flags) == expected == db.diff(current)
            jobs = [
                ("flags", "python", lambda: python_flags(rows, current)),
                ("flags", "blood", lambda: classify(*packed, size)),
                ("pack", "blood", lambda: pack(rows, current)),
                ("decode", "blood", lambda: decode(current, flags)),
                ("core", "python", lambda: python_core(rows, current)),
                ("core", "blood", lambda: decode(current, classify(*pack(rows, current), size))),
                ("ledger", "python", lambda: Ledger.diff(db, current)),
                ("ledger", "blood", lambda: db.diff(current)),
            ]
            for i in range(count + 1):
                for stage, engine, job in jobs[::(-1 if i % 2 else 1)]:
                    start = time.perf_counter_ns()
                    value = job()
                    ms = (time.perf_counter_ns() - start) / 1e6
                    del value
                    if i:
                        writer.writerow([stage, size, changes, 0, engine, i, ms, ""])
            db.close()
            print("kernel", size, changes, flush=True)
    for i in range(1, count + 1):
        start = time.perf_counter_ns()
        for _ in range(1000):
            classify(b"", b"", 0)
        writer.writerow(["empty_call", 0, 0, 0, "blood", i,
                         (time.perf_counter_ns() - start) / 1e9, ""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output")
    parser.add_argument("--count", type=int, default=21)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    with open(args.output, "w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow("stage size changes delay_ms engine trial ms rss_bytes".split())
        if args.baseline:
            python_samples(writer, args.count)
        else:
            paired_samples(writer, args.count)
        cli_samples(writer, ["python"] if args.baseline else ["python", "blood"],
                    args.count, args.baseline, args.output)
