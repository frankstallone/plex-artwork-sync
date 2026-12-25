# Combining Plex metadata parsing and inventory diff in Blood

**Keep the combined experiment for large libraries. Keep Python as the default.** On the same synthetic 50,000-item library, a dry run with 20 changes took 112.55 ms versus 257.99 ms in Python. That is 2.29× the throughput, 56.4% less elapsed time and 40.8% lower peak RSS (71.08 versus 120.00 MiB). The original diff-only Blood version took 274.15 ms. For 2,000 items the median gain was only 1.86 ms and p95 was slightly worse. Simulated latency makes differences of a few milliseconds hard to distinguish from scheduling variation.

The larger gain came from changing several things together. The combined path avoids full Python JSON decoding and MediaItem construction, exporting the whole snapshot as Python rows, and packing two inventories row by row. This experiment measures the overall change. It cannot attribute the win to the parser alone.

## Three-way comparison

Each entry is median / p95 in milliseconds. The CLI runs include process startup. The in-memory pipeline runs start from the fixture's raw HTTP response bytes and include SQLite reads. The diff-only version is labeled `blood` in the data.

| Workload | Python | Diff-only Blood | Combined Blood |
|---|---:|---:|---:|
| CLI startup through help | 61.49 / 62.76 | 63.68 / 68.89 | 63.75 / 66.60 |
| CLI diff, 2,000 unchanged | 76.59 / 78.96 | 80.63 / 84.89 | 74.42 / 80.16 |
| CLI dry run, 2,000 with 20 changes | 83.03 / 84.06 | 86.62 / 93.44 | 81.17 / 84.32 |
| Same with 5 ms per GET | 255.79 / 266.57 | 247.47 / 270.47 | 252.28 / 265.68 |
| CLI diff, 50,000 unchanged | 250.64 / 262.63 | 266.21 / 279.92 | 104.82 / 107.49 |
| CLI dry run, 50,000 with 20 changes | 257.99 / 267.95 | 274.15 / 286.44 | 112.55 / 118.49 |
| Pipeline, 50,000 with 500 changes | 180.71 / 187.30 | 181.80 / 204.35 | 24.07 / 24.42 |
| Pipeline, all 50,000 new or changed | 184.55 / 203.95 | 191.43 / 214.70 | 86.42 / 103.42 |

With 500 changes among 50,000 rows the combined pipeline processed 2.08 million rows/s versus 277,000 for Python. SQLite export took 7.98 ms, framing 0.17 ms, native parsing and comparison 15.41 ms, and Python result decoding 0.48 ms. When every item changed, decoding took 56.26 ms. Returning only changes is a material part of the result.

## Implementation and limits

[Blood](kernel/plex.blood) consumes the original JSON bytes of each Plex library metadata response, framed with an eight-byte length per HTTP body. It uses the standard library streaming JSON reader, builds a seeded map of prior rating keys, skips records without a TMDB ID, and returns only ordered new and changed rows. A repeated key can produce several results. It compares the same six fields as Ledger.diff, retaining the first TMDB GUID and distinguishing missing years from the string "0".

[Python](combined.py) handles HTTP routing (including the small directory listing), configuration, MediUX, selection, retry policy and all state changes. It sends a single SQLite JSON1 aggregate as the prior snapshot. Both per-row Python packing loops from the first experiment are gone. SQLite still serializes the snapshot, Python concatenates the raw response bytes, and Python decodes the returned changes. Dense changes require more output and more Python objects.

The implementation caches the source pages for any operation that actually needs the full inventory. Baseline creation, exact-title scanning and post-upload refresh use the existing Python parser on those bytes without repeating HTTP requests. These paths are outside the timed fast path. Because the experiment batches pages, it can issue a later library GET before detecting an invalid earlier response. No live service behavior was tested.

CombinedLedger can replay unusual wire values (such as integers outside signed 64-bit range) in Python when Blood rejects a batch. The timed runs and CLI integration tests use StrictLedger, so a rejection fails the run. The shared library also reports traps separately. The native implementation requires SQLite JSON functions and Blood 0.0.22. There is no change to the installed tool or to production code.

## Method

The worktree was restored from the original local experiment commit `d11e87e` on `experiment/blood-inventory`, based on `fa8ff46`. The original raw data is unchanged. The new run measures all three implementations again on the same M4 Pro Mac mini with the CLI's Python 3.14.11. It reuses the original fixture generator, HTTP server, synthetic token, temporary HOME, disposable databases and installed console script. Only help, diff and dry-run are allowed by the CLI fixture. The server is restricted to loopback.

Each group has one warm-up and 21 recorded samples. Order rotates and reverses. CLI timings include fresh process startup, sandbox setup, HTTP, logging, SQLite and process exit. All three runs must agree on output, status and ordered requests. The 5 ms delay is injected on each of 23 GETs. Actual waiting depends on the OS scheduler. Peak RSS is the median of per-process high-water marks on macOS. p95 is the 20th sorted value out of 21.

The pipeline timings start from identical in-memory Plex response bytes and an in-memory SQLite ledger. They include routing, parsing, diff and construction of the same DiffResult. The tests compare the full ordered result with Python. Additional stages time SQLite snapshot export, request routing and page framing, the combined native parser and diff (including ctypes and output buffer), and Python result decoding. The narrower stages are separate measurements and their medians need not sum to the pipeline median. See the [raw trials](results/combined.csv) and [complete tables](results/combined.md). For result decoding the throughput column counts only returned changes. For the other stages it counts inventory rows.

## Reproduce

From the experimental worktree root on the Mac mini, with the installed command and compiler available, run the following. The output directory is disposable.

```sh
set -e
export PATH="$HOME/.blood/bin:$PATH"
PY="$HOME/.local/share/plex-artwork-sync/venv/bin/python"
export FIXTURE_CLI="$HOME/.local/bin/plex-artwork-sync"
export PYTHONPATH=src
OUT="$(mktemp -d)"
(
  cd experiment/kernel
  blood --version
  blood test
  blood check
  blood lint
  mkdir -p build
  blood build inventory --emit cdylib --emit-header build/inventory.h -o build/libinventory.dylib
)
# For current checkouts use a disposable consumer venv for PY and FIXTURE_CLI.
"$PY" -m plex_artwork_sync.build_blood
"$PY" -m unittest discover -s tests -v
"$PY" experiment/verify.py
"$PY" experiment/test_experiment.py -v
"$PY" experiment/test_combined.py -v
"$PY" -m compileall -q src tests experiment
"$PY" experiment/measure_combined.py "$OUT/combined.csv"
"$PY" experiment/summarize.py "$OUT/combined.csv"
```

Ten original tests passed with Python and with the original Blood adapter. Six experiment tests passed, including CLI checks across all three paths and 300 generated inventories for the first adapter. Four new tests exercise 300 additional generated wire inventories, Unicode and duplicate keys, GUID selection and number handling, rejection and replay, partial failure, creator priority, retries and snapshot refresh with in-memory fakes. Four native tests passed, including output sizing and malformed input handling. The timings cover synthetic diff and dry-run workloads. There were no live Plex or MediUX requests, real ledger writes, uploads or changes to the installed CLI.
