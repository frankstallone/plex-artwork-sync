# plex-artwork-sync

[![tests](https://github.com/frankstallone/plex-artwork-sync/actions/workflows/tests.yml/badge.svg)](https://github.com/frankstallone/plex-artwork-sync/actions/workflows/tests.yml)

Deterministic, creator-ranked [MediUX](https://mediux.pro/) artwork sync for Plex.

Not affiliated with Plex or MediUX. Artwork remains the work of its respective creators; this tool automates selecting it for a user's own Plex library.

The tool keeps a local SQLite inventory of Plex movies and shows. A normal sync compares Plex with the last successful snapshot and touches only new or changed items. It does not run in the background and does not install a scheduler.

> [!NOTE]
> This project is an early public alpha. The Plex boundary is stable and tested; MediUX discovery depends on data embedded in public pages and may need maintenance when their page schema changes.

## How a run works

1. Read movies and shows from Plex, including rating keys, TMDB IDs, and Plex update timestamps.
2. Compare that inventory with the last successful SQLite snapshot.
3. Search MediUX only for new, changed, or explicitly forced items.
4. Select artwork in configured creator order, using lower-ranked creators only to fill missing artwork types.
5. Upload the selected poster, backdrop, logo, or season artwork to the resolved Plex rating key.
6. Refresh Plex metadata and record the post-upload snapshot, per-item outcome, and creator attribution.

Running the command is always explicit. The project does not install cron, `launchd`, a daemon, or any other scheduler.

## Safety model

- The first `sync` establishes a baseline; it does not rewrite the whole library.
- `diff` is read-only.
- `sync --dry-run` searches MediUX but uploads nothing and advances no state.
- Only rating keys in the current diff may receive uploads.
- Unmatched and failed items remain visible for a later retry.
- `--force` requires an exact `--title` target.

## Requirements

- Python 3.11+
- A reachable Plex Media Server
- A Plex token, provided through `PLEX_TOKEN`, the config file, or the local macOS Plex preferences

There are no third-party Python dependencies.

## Install

Clone the repository, then install it into an isolated virtual environment:

```bash
git clone https://github.com/frankstallone/plex-artwork-sync.git ~/github/plex-artwork-sync
python3 -m venv ~/.local/share/plex-artwork-sync/venv
~/.local/share/plex-artwork-sync/venv/bin/pip install -e ~/github/plex-artwork-sync
mkdir -p ~/.local/bin
ln -s ~/.local/share/plex-artwork-sync/venv/bin/plex-artwork-sync ~/.local/bin/plex-artwork-sync
```

Copy [`config.example.toml`](config.example.toml) to `~/.config/plex-artwork-sync/config.toml` and adjust it if needed. On the Mac running Plex, the token is discovered from `~/Library/Preferences/com.plexapp.plexmediaserver.plist`; it does not need to be copied into the config.

## Commands

```bash
# Explicitly establish/reset the inventory snapshot without changing artwork
plex-artwork-sync baseline

# See exactly what changed since the last successful run
plex-artwork-sync diff

# Preview creator matches; no uploads or state changes
plex-artwork-sync sync --dry-run

# Apply ranked artwork to the current diff
plex-artwork-sync sync

# Revisit one exact Plex title even if it is unchanged
plex-artwork-sync sync --title "The Mandalorian" --force --dry-run
plex-artwork-sync sync --title "The Mandalorian" --force

# Inspect the run ledger
plex-artwork-sync runs
```

## State and logs

- SQLite ledger: `~/.local/state/plex-artwork-sync/state.sqlite`
- Plain-text log: `~/.local/state/plex-artwork-sync/plex-artwork-sync.log`
- Config: `~/.config/plex-artwork-sync/config.toml`

Successful uploads advance an item's inventory snapshot using Plex's post-upload metadata. Unmatched or failed items do not advance, so they remain retryable.

## Creator priority

The first creator with a required asset wins. Lower-ranked creators only fill missing artwork types.

Default order:

1. Pejamas
2. willtong93
3. cundallini
4. MiniZaki
5. Tiederian
6. EVERGREEN

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Repository-specific guidance for coding agents and contributors lives in [`AGENTS.md`](AGENTS.md).

## Caveat

MediUX does not currently expose a stable public discovery API for this workflow. The adapter reads data embedded in MediUX's public movie and show pages. That boundary is isolated and tested, but a future MediUX page-schema change may require an adapter update.

## Optional Blood inventory engine

Python remains the default on all platforms. The opt-in native candidate targets
Apple Silicon running macOS 15+ with Python 3.11+, SQLite JSON functions,
Clang 16+ and [Blood 0.0.22](https://github.com/anomalyco/blood/releases/tag/v0.0.22)
already on PATH. From the repository root, install into a new venv.

```sh
V="$(mktemp -d)/consumer"
python3 -m venv "$V"
"$V/bin/python" -m pip install .
"$V/bin/python" -m plex_artwork_sync.build_blood
"$V/bin/plex-artwork-sync" --help
"$V/bin/python" experiment/test_candidate.py -v
```

The portable wheel includes source. The local build tests, checks and compiles it
into the venv, keyed by source digest and verified against ABI 2. Rebuild on
upgrade. The tests use loopback HTTP and temporary state. For a configured
installation, put `--engine blood` before the command, as in
`plex-artwork-sync --engine blood diff`. Omit the switch or select
`--engine python` to roll back without converting state.

Blood reads raw library pages and the SQLite JSON snapshot. It returns only
changes unless full inventory is required for a baseline, exact-title targeting
or post-upload refresh. Python owns the section directory, HTTP, selection,
MediUX, logging and all writes. There is no automatic fallback. An unavailable
library, invalid native result, malformed data or exceeded limit fails the
command. Each framed page batch, snapshot and returned JSON has a 64 MiB limit.
The native scan accepts up to 200,000 records per side, signed 64-bit integers,
valid UTF-8 and the documented Plex field types. These bounds do not cap process
RSS. Python accepts some additional numeric coercions and oversized inputs.
The batch can fetch a subsequent section before rejecting a malformed earlier one.

See [installed CLI measurements and limitations](experiment/CANDIDATE.md).
