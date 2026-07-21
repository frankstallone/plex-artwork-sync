# AGENTS.md

## Project

`plex-artwork-sync` is a deterministic CLI that applies creator-ranked MediUX artwork to Plex movies and shows. It compares the current Plex inventory with a local SQLite snapshot and limits normal writes to new or changed rating keys.

## Commands

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 -m compileall -q src tests
plex-artwork-sync diff
plex-artwork-sync sync --dry-run
```

Run the full test suite before committing. Use a live Plex write only when the user explicitly asks for one; otherwise validate integrations with `diff`, `--dry-run`, fixtures, or fake boundary clients.

## Architecture

- `src/plex_artwork_sync/cli.py`: command parsing, reporting, and log setup
- `src/plex_artwork_sync/config.py`: TOML, environment, and local macOS token discovery
- `src/plex_artwork_sync/plex.py`: Plex HTTP boundary and uploads
- `src/plex_artwork_sync/mediux.py`: MediUX public-page adapter and creator ranking
- `src/plex_artwork_sync/state.py`: SQLite inventory snapshots and run ledger
- `src/plex_artwork_sync/sync.py`: selection and orchestration policy
- `tests/`: public-contract tests using fake Plex/MediUX boundaries

Keep network parsing at the boundary and selection policy independent of HTTP details. Prefer standard-library code; justify any new runtime dependency.

## Behavioral contracts

- First sync establishes a baseline and performs no artwork uploads.
- `diff` and `sync --dry-run` never upload artwork or advance inventory state.
- Normal sync uploads only for rating keys in the current diff.
- `--force` requires an exact `--title` target.
- Preferred creators are ordered; lower-ranked sets only fill missing artwork types.
- Successful items advance their post-upload Plex snapshot.
- Failed and unmatched items remain retryable.
- Every sync attempt is recorded in the run ledger and plain-text log.
- No scheduler, daemon, or `launchd` service is installed by this project.

## Safety and secrets

- Never commit Plex tokens, user config, SQLite state, logs, downloaded artwork, or media paths.
- Prefer `PLEX_TOKEN` or local macOS Plex preference discovery over storing tokens in TOML.
- Treat Plex upload endpoints as destructive external writes. Resolve the exact rating key and artwork type first.
- Preserve creator attribution in logs and documentation.
- Do not broaden a targeted title run into a library-wide run.

## Testing

Use red-green TDD for behavior changes. Test through these public seams:

- CLI argument and reporting contract
- inventory/diff/run-ledger contract
- Plex HTTP boundary
- MediUX page-schema boundary
- sync orchestration boundary

Tests must not require a live Plex server or MediUX connection.

## Git

- Use Conventional Commits.
- Keep `main` releasable.
- Never push credentials or runtime state.
- Update the README when commands, safety behavior, configuration, or state semantics change.
