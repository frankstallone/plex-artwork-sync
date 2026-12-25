# Installed Blood candidate

Keep Python as the default. The 1,734-movie synthetic dry run improved from
83.16 to 80.84 ms median, but p95 went from 85.55 to 88.54 ms. Median peak
RSS moved from 34.64 to 33.92 MiB. With a simulated 5 ms delay per GET, the
medians were 249.72 and 248.04 ms. Process startup and network waits leave
little room for a material win at that scale.

The 50,000-item stress dry run took 270.08 / 295.77 ms (median / p95) in
Python and 114.22 / 124.89 ms with Blood. Peak RSS fell from 120.20 to
66.94 MiB. This workload is useful for capacity testing. It does not describe
a typical home library.

[Full results](results/candidate.md) and [raw trials](results/candidate.csv)
come from the console script installed in a fresh, non-editable venv on an
M4 Pro Mac mini with macOS 27.2.1, CPython 3.14.11 and Blood 0.0.22. Follow
the [installation steps](../README.md#optional-blood-inventory-engine), then run

```sh
"$V/bin/python" experiment/consumer_cli.py /tmp/consumer-results.csv
"$V/bin/python" experiment/summarize.py /tmp/consumer-results.csv
```

Both paths use the same installed wheel and the public engine flag. A test
bootstrap limits sockets to loopback, sets fake MediUX endpoints and captures
peak RSS. It does not substitute parser, ledger or CLI classes. Each case
discards one warm-up, alternates engine order and measures 21 fresh processes
per engine. p95 is the 20th sorted sample. Each trial asserts identical
reports and request sequences. The one-section fixture contains movies only.
The mixed 2,000 and 50,000 fixtures use the earlier movie/show generators.
Each dry run has 20 changes. Diff runs have none.

Tests cover a Python-created snapshot, dry-run ledger effects, baseline and
refresh, partial failure, retries, title selection, creator attribution, season
resolution, ABI and size errors, malformed responses and 300 generated
inventories. The library has no network or SQL access itself. The native
toolchain is pre-alpha. CI is configured for a clean macOS ARM consumer and
the portable Python matrix. Hosted runners have not been exercised locally.
No real inventory, credentials or machine state are included.
