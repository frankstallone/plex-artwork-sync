"""Batch raw Plex library pages and a single SQLite JSON snapshot for Blood."""
import ctypes as C
import json
import struct
from functools import cache, cached_property

from native import library
from plex_artwork_sync.models import DiffEntry, DiffResult, MediaItem
from plex_artwork_sync.plex import PlexClient
from plex_artwork_sync.state import Ledger


class RawInventory:
    """Reuse captured response bodies when Python really needs the full inventory."""

    def __init__(self, sections, pages):
        self.sections = sections
        self.pages = pages

    def framed(self):
        return b"".join(chunk for page in self.pages
                        for chunk in (struct.pack("<Q", len(page)), page))

    @cached_property
    def items(self):
        responses = iter((self.sections, *self.pages))
        replay = PlexClient("", "", requester=lambda *_: next(responses))
        return replay.inventory()

    def __iter__(self):
        return iter(self.items)

    def __len__(self):
        return len(self.items)


class RawPlex(PlexClient):
    def inventory(self):
        # Python still routes HTTP requests from the small directory listing.
        get = self._requester
        sections = get("GET", "/library/sections", None, None)
        pages = []
        for section in json.loads(sections).get("MediaContainer", {}).get("Directory", []):
            if section.get("type") in {"movie", "show"}:
                path = f"/library/sections/{section['key']}/all?includeGuids=1"
                pages.append(get("GET", path, None, None))
        return RawInventory(sections, pages)


def snapshot(db):
    # SQLite JSON1 does the serialization. Preserve nulls, string keys and integer types.
    return db.execute("""
        SELECT CAST(json_group_array(json_array(
            rating_key, media_type, title, year, tmdb_id, added_at, updated_at
        )) AS BLOB) FROM inventory
    """).fetchone()[0]


@cache
def kernel():
    func = library().plex_diff_v1
    func.argtypes = [C.c_char_p, C.c_size_t, C.c_char_p, C.c_size_t, C.c_void_p, C.c_size_t]
    func.restype = C.c_uint64
    return func


class UnsupportedPage(ValueError):
    pass


def compare(prior, pages):
    # Allow dense diffs without rerunning the parser for ordinary Plex records.
    size = max(4096, len(pages) // 2)
    for _ in range(2):
        output = C.create_string_buffer(size)
        n = kernel()(prior, len(prior), pages, len(pages), output, size)
        trap = library().blood_last_trap_code()
        if trap:
            raise RuntimeError(f"Blood JSON diff trapped ({trap})")
        if not n:
            raise UnsupportedPage("Blood could not decode the inventory")
        if n <= size:
            return output[:n]
        size = n
    raise RuntimeError("Unstable Blood JSON output length")


def decode(data):
    entries = []
    for flag, *row in json.loads(data):
        if flag not in (1, 2):
            raise RuntimeError("Invalid Blood JSON classification")
        entries.append(DiffEntry("new" if flag == 1 else "changed", MediaItem(*row)))
    return DiffResult(False, tuple(entries))


class CombinedLedger(Ledger):
    strict = False

    def diff(self, items):
        if not isinstance(items, RawInventory):
            return super().diff(items)
        if not self._has_baseline():
            # Validate the captured responses before any baseline operation.
            len(items)
            return DiffResult(needs_baseline=True)
        try:
            return decode(compare(snapshot(self.db), items.framed()))
        except UnsupportedPage:
            if self.strict:
                raise
            # Reproduce Python's conversions or original error for unusual wire data.
            return super().diff(items.items)


class StrictLedger(CombinedLedger):
    """Any rejection fails the measurement instead of measuring a Python retry."""
    strict = True
