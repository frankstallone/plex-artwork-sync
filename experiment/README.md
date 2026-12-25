# Blood inventory diff experiment

**Follow-up** — [Combining raw Plex metadata parsing and the diff](COMBINED.md) cut the large-library dry run from 258 ms to 113 ms. The original diff-only comparison follows below.

**Keep Python.** Blood classified 50,000 prepacked rows with 500 changes in 1.79 ms, 10.2× faster than the equivalent Python flag loop. Packing both inventories in Python took 32.95 ms by itself. The full dry run with 20 changes slowed by 14.67 ms (5.7%) at 50,000 rows and peak memory grew by 5.39 MiB. Every paired CLI scenario had a higher median with the native bridge. I would revisit this split only if input can arrive in a native representation without encoding Python objects twice per comparison.

## Results on the Mac mini

Times are median / p95 in milliseconds across 21 samples per implementation. The CLI runs use fresh processes and synthetic loopback HTTP.

| Workload | Python | Blood path |
|---|---:|---:|
| Classify 2,000 rows, 20 changes | 0.704 / 0.724 | 0.063 / 0.067 |
| Classify 50,000 rows, 500 changes | 18.22 / 18.58 | 1.79 / 1.88 |
| Same 50,000 including conversion to and from native data | 17.92 / 18.31 | 35.84 / 37.57 |
| Same 50,000 through Ledger.diff including SQLite | 56.62 / 67.52 | 68.67 / 70.30 |
| CLI startup through help | 60.93 / 62.26 | 63.32 / 63.94 |
| CLI diff, 2,000 unchanged | 76.02 / 78.06 | 79.97 / 83.33 |
| CLI dry run, 2,000 rows, 20 changes | 82.87 / 84.63 | 86.83 / 87.80 |
| Same with 5 ms added per GET | 260.28 / 264.89 | 263.52 / 269.99 |
| CLI diff, 50,000 unchanged | 248.86 / 253.13 | 263.50 / 266.07 |
| CLI dry run, 50,000 rows, 20 changes | 255.17 / 257.92 | 269.84 / 274.77 |

At 50,000 rows and 500 changes the prepacked comparison processed 27.91 million rows/s in Blood versus 2.74 million in Python. With conversion, throughput fell to 1.40 million versus 2.79 million rows/s. Decoding flags took 0.96 ms. A zero-row native call cost 1.72 µs and first library load took 0.39 ms. The significant cost was making the buffers. For the large CLI dry run, throughput was 185,292 versus 195,944 rows/s and median peak RSS was 125.31 versus 119.92 MiB. The added latency case reduced the relative difference to 1.2%. Network timing varied across runs, so a few milliseconds of difference under simulated latency should be treated cautiously.

[Paired raw timings](results/paired.csv) and the [full summary](results/summary.md) include unchanged, sparse and fully changed cases. As a negative control, temporarily hiding the local library made the native fixture CLI diff exit 1 while Python still worked. After restoration the native CLI reported the same four entries in order. There is no silent fallback.

## What ran

The starting point was clean `main` at `fa8ff46c1895fea26288d1c58942cafeb5e1b292`, equal to `origin/main`. This worktree is on `experiment/blood-inventory`. The normal package, CLI script, schema and existing tests are unchanged. The comparison ran on an Apple M4 Pro Mac mini with 64 GiB, macOS 27.2.1 arm64, the installed CLI's CPython 3.14.11, Apple Clang 21.0.0 and release-mode Blood 0.0.22 (#609f4152, store #97d9c993). The package pins that toolchain.

Before implementing the native library, I measured the Python checkout with a separate copy of the fixture harness. [Raw baseline](results/before.csv) and [profiles of 2,000](results/profile-2000.txt) and [50,000 items](results/profile-50000.txt) are included. With 50,000 items and 20 changes, a profiled dry run spent 222 ms in Plex inventory retrieval, JSON parsing and model creation, 67 ms in diff including SQL, and 10 ms in MediUX lookups including ranking. These are cumulative profiler times, with profiler overhead. Reading SQLite rows alone took 35.1 ms median at 50,000 rows and 1% changes. Even on loopback, creator selection applied to only a few items. Diff had measurable CPU cost across the whole inventory and a single clean batch boundary.

[Blood](kernel/diff.blood) indexes prior keys in a seeded map and compares each current record's exact field bytes against the corresponding prior slice. A byte per current item indicates unchanged, new or changed. Order and repeated keys survive. Missing current keys produce no output. The [Python bridge](native.py) packs type, title, nullable year, TMDB ID, added and updated timestamps, excluding seen time. Lengths keep field boundaries unambiguous. It checks the native status and trap code before decoding flags into the original objects. It assumes the project's typed SQLite rows and MediaItem fields. The framing uses 32-bit byte lengths and signed 64-bit stored numbers. Out-of-range incoming integers cannot equal stored integers and have a distinct marker.

Only the experiment substitutes a Ledger subclass, before importing the CLI. Python handles baseline detection, SQL, title filtering, selection, network parsing, retries, uploads and post-upload snapshots. The library has no database or network access. It needs a platform-specific build and an extra in-memory representation of both inventories. No production runtime dependency was added.

## Measurement details

- Each timed case has one discarded warm-up and 21 samples. Paired trials reverse order on alternate repetitions. The tables use nearest-rank p95 (20th of 21), median wall time, current rows per median second and median child peak RSS in MiB on macOS. RSS is for the CLI process only. The server and fixture generator run outside it.
- The 2,000 and 50,000 row scenarios are synthetic sizing assumptions. Three quarters are movies. The remainder are shows. The fixtures include Unicode titles, absent years, two GUID providers and mixed creator sets. Changes split equally between new keys and updated timestamps. The kernel runs 0%, 1% and 100% deltas. The CLI runs unchanged diff or 20 dry-run lookups, keeping request count constant across library sizes.
- `flags` times indexing plus classification to a byte vector on already materialized input. Python uses the existing change predicate and a dictionary. Blood starts with prepacked bytes and includes the in-process ctypes call and output allocation. Both rebuild their index each call. `pack` and `decode` isolate conversion. `core` starts from identical SQLite Row objects and MediaItems and ends with DiffResult, including Python conversion on the native side. The Python core mirrors the original loop. `ledger` runs the real diff methods including in-memory SQLite reads. SQL materialization was separately timed in the baseline. Stage medians need not sum.
- `load` times the first dynamic load and symbol binding per fresh interpreter after imports. `empty_call` is the mean per call in each batch of 1,000 zero-row invocations. `--help` measures fresh CLI process startup through exit, including harness imports and RSS reporting. The library loads lazily on diff. There is no native helper process.
- Each CLI sample invokes the installed console script with worktree source on PYTHONPATH, a temporary HOME, synthetic token, temporary configuration and disposable on-disk SQLite file. The [child harness](sandbox/sitecustomize.py) verifies the module location and limits socket connections to the local fixture port. HTTP consists of three Plex GETs plus one MediUX GET per candidate. The latency case sleeps 5 ms per request, with scheduler delays on top. Dry runs retain audit rows and logs in the temporary directory but preserve the inventory. No real services, credentials, artwork, state, configuration or live upload paths were tested. The simulated delay measures sensitivity to extra wait time. Actual service latency remains unknown.

## Reproduce on this Mac

Run from the experimental worktree root. The installed console entry point is used unchanged. On a different Mac, point `FIXTURE_CLI` at a matching virtual environment's console script and use its interpreter. The following commands keep fresh results separate from the evidence committed here.

```sh
set -e
export PATH="$HOME/.blood/bin:$PATH"
PY="$HOME/.local/share/plex-artwork-sync/venv/bin/python"
export FIXTURE_CLI="$HOME/.local/bin/plex-artwork-sync"
export PYTHONPATH=src
OUT="$(mktemp -d)"
"$PY" -m unittest discover -s tests -v
"$PY" experiment/measure.py "$OUT/before.csv" --baseline
(
  cd experiment/kernel
  blood --version
  blood test
  blood check
  blood lint
  mkdir -p build
  blood build inventory --emit cdylib --emit-header build/inventory.h -o build/libinventory.dylib
)
"$PY" experiment/verify.py
"$PY" experiment/test_experiment.py -v
"$PY" -m compileall -q src tests experiment
"$PY" experiment/measure.py "$OUT/paired.csv"
"$PY" experiment/summarize.py "$OUT/before.csv" "$OUT/paired.csv"
```

The existing suite has 10 tests. It passed unchanged and with the native Ledger substituted. Two Blood tests cover flag order, record equality and invalid framing. Six experiment tests cover 300 seeded differential inventories, adversarial keys and values, malformed native input, first-run behavior, partial failure and retry, creator priority and fallback, refreshed snapshots, exact targeting, CLI output and the absence of uploads or snapshot changes during preview. Upload effects were observed only through an in-memory fake. No live baseline or sync was run.
