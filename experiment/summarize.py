"""Print Markdown tables from measure.py files. macOS reports peak RSS in bytes."""
import csv
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path


def summarize(path):
    samples = defaultdict(list)
    with path.open() as stream:
        for row in csv.DictReader(stream):
            key = tuple(row[k] for k in ("stage", "size", "changes", "delay_ms", "engine"))
            samples[key].append((float(row["ms"]), int(row["rss_bytes"] or 0)))
    print(f"## {path.name}\n")
    print("| Stage | Rows | Delta | Delay ms | Engine | n | Median ms | p95 ms | Rows/s | Peak MiB |")
    print("|---|---:|---:|---:|---|---:|---:|---:|---:|---:|")
    for key, values in samples.items():
        times, peaks = zip(*values)
        median = statistics.median(times)
        p95 = sorted(times)[math.ceil(0.95 * len(values)) - 1]
        rows = int(key[2] if key[0] == "decode" and key[4] == "combined" else key[1])
        rate = f"{rows * 1000 / median:,.0f}" if rows else "–"
        rss = f"{statistics.median(peaks) / 2**20:.2f}" if max(peaks) else "–"
        print("|", " | ".join(key), f"| {len(values)} | {median:.6f} | {p95:.6f} | {rate} | {rss} |")
    print()


if __name__ == "__main__":
    for filename in sys.argv[1:]:
        summarize(Path(filename))
