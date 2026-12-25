# Operating details

## Local files and protection

The standard config path is `~/.config/plex-artwork-sync/config.toml`. The CLI
reads the token from `PLEX_TOKEN`, then `plex.token`, then the local macOS Plex
preferences. Do not commit credentials. The default creator order is in
[config.example.toml](../config.example.toml).

The ledger and text log are `state.sqlite` and `plex-artwork-sync.log` in
`~/.local/state/plex-artwork-sync/`. Use `--state PATH` before the command to
choose another ledger. A dry run still logs activity. There is no scheduler.

When a creator offers a protected poster, the preview prints `protected poster`
and its Plex key. A poster-only match records `protected` and remains in the
diff. A successful independent upload still advances the snapshot and records
creator attribution. The final upload guard also blocks protected season keys,
failing that item. To permit replacement, remove the key and preview again.

## Reading an audit

The full audit uses up to four workers and spaces Plex requests at least 40 ms
apart. Header reads start at 4 KiB and grow up to 8 MiB per source. The response
can be a Plex CDN rendition. The audit never requests a resized image. A header
can be readable even when the rest of the image is damaged.

Missing means Plex provided no selected path. Unreadable includes unsafe paths,
network failures and unsupported images. Inherited means a season selects the
parent show's image. Individual selections retain their own ranks, with ties
in Plex enumeration order. A repeated filename indicates the same preview.

Local previews are JPEG copies of low-resolution selections. They require a
second fetch and a decodable source up to 24 MiB and 40 megapixels. If this
fails or dimensions change, the measurement remains in the list without a
preview. The private output contains titles and rating keys. Keep it outside
the checkout. The movie-only `poster-audit` groups missing and unreadable
posters together as unavailable.

## Draft receipts

Select one exact movie title and year. Ambiguous editions stop the command.
A plan calls only Higgsfield's `model get`. Nano Banana 3 accepts only
`--thinking-level high`, which is automatic. Seedream accepts no thinking flag.

Execution requires a new directory under an existing parent and a nonnegative
decimal credit cap with up to six fractional digits. Restore saves the original
JPEG, PNG or WebP first (24 MiB and 40 megapixels maximum). The worker writes
`result.json` before a single submission. A `submitting` receipt means the
outcome may be uncertain. Check provider history first. The full result URL
appears on stdout. The receipt omits URL queries and fragments. Keep the
original for comparison.

## Native build and tests

The wheel includes Blood source. Building tests, checks and compiles it into
the venv, keyed by source digest with inventory ABI 2. Blood parses metadata,
compares snapshots, ranks audit measurements and plans and submits drafts.
Python handles HTTP, image decoding, sync orchestration, MediUX and state.

Inventory pages as a batch, the snapshot and returned JSON each have a 64 MiB
limit. The native scan accepts 200,000 records per side, signed 64-bit integers
and valid UTF-8. These limits do not cap process memory. Python accepts some
additional numeric coercions and larger inputs. A batch can fetch another
section before rejecting a malformed earlier page.

After the [native installation](../README.md#optional-blood-inventory-engine),
run the installed CLI tests using the activated virtual environment.

```sh
python experiment/test_candidate.py -v
python experiment/test_posters.py -v
python experiment/test_artwork.py -v
```

These use synthetic loopback services and temporary ledgers. Set
`V="$VIRTUAL_ENV"` for the [benchmark commands](../experiment/CANDIDATE.md).
