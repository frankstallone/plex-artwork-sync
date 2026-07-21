# plex-artwork-sync

Deterministic, creator-ranked [MediUX](https://mediux.pro/) artwork sync for Plex.

Not affiliated with Plex or MediUX. Artwork remains the work of its respective creators; this tool automates selecting it for a user's own Plex library.

The tool keeps a local SQLite inventory of Plex movies and shows. A normal sync compares Plex with the last successful snapshot and touches only new or changed items. It does not run in the background and does not install a scheduler.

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

```bash
python3 -m venv ~/.local/share/plex-artwork-sync/venv
~/.local/share/plex-artwork-sync/venv/bin/pip install -e ~/github/plex-artwork-sync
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

## Caveat

MediUX does not currently expose a stable public discovery API for this workflow. The adapter reads data embedded in MediUX's public movie and show pages. That boundary is isolated and tested, but a future MediUX page-schema change may require an adapter update.
