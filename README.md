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
- `sync --dry-run` searches MediUX and records a preview without uploads or snapshot changes.
- Only rating keys in the current diff may receive uploads.
- Unmatched and failed items remain visible for a later retry.
- `--force` requires an exact `--title` target.

### Preserve an approved poster

Changing a poster in Plex can change `updatedAt`, making that item eligible for
MediUX again. Add its **Plex rating key** to the existing `[plex]` table in
the config used by every sync on that server. Use the `rating_key` in the
draft plan or `plan.rating_key` in its receipt. Verify the edition and server.
The sample keys below are placeholders.

```toml
[plex]
protected_poster_keys = ["12345", "67890"]
```

Use this branch's CLI for both preview and sync. Earlier installations ignore
the option. A missing explicit `--config` or `PLEX_ARTWORK_SYNC_CONFIG` path
stops the run. An absent default file or omitted key list means no protection.
Preview a title using a disposable ledger, substituting the actual title and
config path. The preview still searches MediUX and writes the regular log.

```sh
plex-artwork-sync --config "$HOME/.config/plex-artwork-sync/config.toml" \
  --state "$(mktemp -d)/preview.sqlite" sync --title "Example" --force --dry-run
```

- Both inventory engines skip matching poster assets before download, even
  with `--force`. Look for `protected poster` and the key when a poster matches.
  A final check blocks writes to protected poster endpoints, including resolved
  season keys. A protected season encountered during upload fails that item.
- Backdrops and logos remain eligible. Successful uploads of those assets still
  advance the snapshot and retain creator attribution. A protected-only match
  records `protected` and stays in the diff for possible future artwork.
- This only guards uploads from this CLI. It cannot identify custom art on its
  own or prevent changes by Plex or other tools. Recheck the key after removing
  and re-adding a movie. To allow replacement, remove the key, then preview
  again. A forced title may match several editions.

## Requirements

- Python 3.11+
- A reachable Plex Media Server
- A Plex token, provided through `PLEX_TOKEN`, the config file, or the local macOS Plex preferences

The base sync has no third-party Python dependencies. Poster tools use the optional Pillow extra.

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

# Preview creator matches; no uploads or snapshot changes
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

## Blood poster audit and creative drafts

These independent commands require the native build even when the inventory
engine is Python. They never open the sync ledger, edit Plex, or automatically
apply a result. The same macOS arm64 and Blood requirements above apply.
Use a fresh environment and a trusted, authenticated official Higgsfield CLI
on PATH for drafts. The audit only needs Plex.

```sh
V="$(mktemp -d)/consumer"
python3 -m venv "$V"
"$V/bin/python" -m pip install '.[posters]'
"$V/bin/python" -m plex_artwork_sync.build_blood
"$V/bin/python" experiment/test_posters.py -v
higgsfield account status
higgsfield model get seedream_v5_pro --json
higgsfield model get nano_banana_3 --json
```

For an authorized Plex library, replace the sample movie title and year with
an exact match. If multiple editions share both, the command refuses to guess.
These examples only audit or plan.

```sh
CLI="$V/bin/plex-artwork-sync"
"$CLI" poster-audit --section Movies --below 500
"$CLI" poster-draft --title "Example" --year 1988 --mode reimagine \
  --model nano_banana_3 --thinking-level high --brief "Late-eighties theatrical illustration"
"$CLI" poster-draft --title "Example" --year 1951 --mode reimagine \
  --model seedream_v5_pro --brief "Hand-painted period lithography"
"$CLI" poster-draft --title "Example" --year 2014 --mode restore
"$CLI" poster-draft --title "Example" --year 2014 --mode restore --model nano_banana_3
```

- Audit measures the selected thumbnail response, which may be a CDN rendition.
  Up to four readers inspect at most 512 KiB of headers per poster. Unreadable
  images count as unavailable. Width alone cannot establish artistic quality.
- Both modes accept only Seedream 5.0 Pro (`seedream_v5_pro`, default)
  and Nano Banana 3 (`nano_banana_3`). Nano always uses high thinking,
  even without `--thinking-level high`. Other levels are rejected, and Seedream
  accepts no thinking flag. Blood checks the live schema before each job.
- Reimagine uses the title, year and brief. Restore uses the selected poster
  as a reference for a new generation. Both use 2:3 and default to 2k. They
  request deliberate, legible title lettering and omission of unreadable
  credits. Inspect the result manually for invented names and text.
- A plan calls only `model get` on Higgsfield. Explicit submission additionally
  requires all of `--execute`, `--output` (a new directory under an existing
  parent) and `--max-credits` (nonnegative decimal, at most six fractional
  digits). Only execute when authorized to send the prompt and, for restore, the selected
  image. The provider's estimate may upload that reference
  even when the cap blocks generation. The cap checks the quoted price, not a
  provider-side guarantee of final billing.
- The native worker saves the original JPEG, PNG or WebP for reference jobs
  (24 MiB and 40 megapixels maximum), requests a quote and submits at most
  once. It writes a durable `result.json` receipt before submission, then
  records the returned HTTPS result location. URL queries and fragments are
  omitted from disk. The full URL is returned on stdout. A timeout or a
  `submitting` receipt means the outcome may be uncertain. Inspect account
  history before considering another job. Never delete the original for review.
  Compare both posters at full size, especially typography, faces and credits.
  There is no apply command. Mark any approved key in the sync config as
  described in [Preserve an approved poster](#preserve-an-approved-poster).

Blood owns selection, audit thresholds and ordering, prompt construction,
schema and price checks, CLI argument construction, the provider process and
the original and receipt files. The `ImageProvider` service can be swapped at
build time. Higgsfield is the only live layer included. Python handles existing
configuration, argument parsing, bounded authenticated GET requests, image
codec validation with Pillow and the stdin/stdout bridge. It does not pass
Plex credentials to the native worker. The worker uses a fresh header and raw
payload over stdin, with no shell interpolation. Login stays with Higgsfield.
