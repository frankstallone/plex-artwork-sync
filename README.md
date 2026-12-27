# Plex Artwork Sync

[![tests](https://github.com/frankstallone/plex-artwork-sync/actions/workflows/tests.yml/badge.svg)](https://github.com/frankstallone/plex-artwork-sync/actions/workflows/tests.yml)

Check the artwork currently selected in Plex, sync new or changed movies and shows
from [MediUX](https://mediux.pro/), or draft a movie poster with Higgsfield.
Each command runs on demand. Only `sync` can upload artwork to Plex.

## Install

Use Python 3.11+ and a reachable Plex server. From a checkout of this repository,
install the portable sync CLI in a virtual environment.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
plex-artwork-sync --help
```

Copy [config.example.toml](config.example.toml) to
`~/.config/plex-artwork-sync/config.toml` and set the server URL and creator
order. Prefer `PLEX_TOKEN` or automatic token discovery on the Plex server Mac.
Use `--config PATH` before the command or set `PLEX_ARTWORK_SYNC_CONFIG` to
choose another file. A missing explicit file stops the command.

### Optional Blood inventory engine

Audits and poster drafts require the native build and Pillow. On Apple silicon
with macOS 15+, Clang 16+, SQLite JSON functions and
[Blood 0.0.24](https://github.com/anomalyco/blood/releases/tag/v0.0.24) on PATH,
run these commands in the same environment. After an upgrade, reinstall the
package and rebuild both the inventory library and the poster executable.

```sh
python -m pip install '.[posters]'
python -m plex_artwork_sync.build_blood
plex-artwork-sync --engine blood diff
```

Portable installs default to Python. The configured Mac mini launcher defaults
to Blood. Override either with `--engine python` or `--engine blood` before a
sync or inventory command. Both use the same ledger. Native errors stop the
command without switching engines. See [limits and benchmarks](experiment/CANDIDATE.md).

## Check selected artwork

```sh
plex-artwork-sync artwork-audit --output ./art-review
plex-artwork-sync artwork-audit --section "TV Shows" --poster-below 500 --backdrop-below 1280
plex-artwork-sync poster-audit --section Movies --below 500
```

`artwork-audit` checks Movies and TV Shows by default, including seasons and
excluding episodes. Repeat `--section` for exact library names. Posters below
500 px wide (expected 2:3) and backdrops below 1280 px (16:9) rank narrowest
first within each artwork type. Width is the cutoff. Check the composition visually.

The audit reads selected image headers directly. A missing selection and an
unreadable source are separate results. Inherited show art counts for each
season and shares one measurement. Neither audit calls MediUX or Higgsfield,
opens the sync ledger or changes Plex.

Use a fresh output directory. Open `index.html` for ranked local previews and
`audit.json` for every measurement. `--limit` controls previews per artwork type
(default 24). Omit `--output` for terminal results only.

## Sync MediUX artwork

```sh
plex-artwork-sync diff
plex-artwork-sync sync --dry-run
plex-artwork-sync sync
plex-artwork-sync sync --title "Example" --force --dry-run
plex-artwork-sync runs
```

The first ordinary sync saves a baseline without uploading. Use `baseline` to
refresh it explicitly. Later syncs use Plex keys, metadata and timestamps to find
changes on items with TMDB IDs. Earlier creators in the config win. Later creators
fill missing artwork types. A preview searches MediUX and records a run without
uploads or snapshot changes. Successful uploads refresh the snapshot. Failed
and unmatched items remain eligible. `--force` requires an exact title and may
match multiple editions, even without a baseline.

### Preserve an approved poster

Add the movie's quoted Plex rating key to the existing `[plex]` table in every
config used for that server. Find `rating_key` in the draft plan or
`plan.rating_key` in the receipt. Verify the edition before editing.

```toml
[plex]
protected_poster_keys = ["12345"]
```

A protected poster survives timestamp changes and `--force`. Backdrops and
logos remain eligible. Approval is manual. Recheck keys after re-adding media.
An omitted list protects nothing. Other tools can still change the poster.

## Draft a movie poster

Install and authenticate the official Higgsfield CLI on PATH. These examples
check the live model schema and print plans without spending credits.

```sh
plex-artwork-sync poster-draft --title "Example" --year 1988 --mode reimagine --model seedream_v5_pro
plex-artwork-sync poster-draft --title "Example" --year 1988 --mode restore --model nano_banana_3
```

Seedream 5.0 Pro is the default. Nano Banana 3 always uses high thinking.
Both default to 2k at 2:3. Use `--brief` for art direction. Restore references
the selected poster. Reimagine uses text alone. Review titles and credits manually.

Paid submission requires `--execute`, `--max-credits` and a fresh `--output`
directory. A restore quote can upload the reference even if the estimate exceeds
the cap. The cap checks the quote only. Check job history after a timeout before
retrying. Drafts are never applied automatically.

## Privacy and development

Keep tokens, reports, artwork, signed result URLs, logs and SQLite state private.
See [operating details](docs/operations.md) and [contributor guidance](AGENTS.md).
Run portable tests with `PYTHONPATH=src python3 -m unittest discover -s tests -v`.

This independent alpha relies on MediUX public page data that can change.
Artwork belongs to its creators.
