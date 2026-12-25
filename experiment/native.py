"""Experimental Ledger implementation, loaded only by the test/benchmark harness."""
import ctypes as C
import sqlite3
from collections.abc import Iterable
from functools import cache
from pathlib import Path
from struct import Struct, error as PackError

from plex_artwork_sync.models import DiffEntry, DiffResult, MediaItem
from plex_artwork_sync.state import Ledger

LIBRARY = Path(__file__).resolve().parent / "kernel/build/libinventory.dylib"
# key length, field length, media type length, year present, four signed ints.
HEADER = Struct("<IIIBqqqq")
FIXED = HEADER.size - 8


@cache
def library():
    lib = C.CDLL(str(LIBRARY))
    lib.inventory_diff_v1.argtypes = [
        C.c_char_p, C.c_size_t, C.c_char_p, C.c_size_t, C.c_void_p, C.c_size_t,
    ]
    lib.inventory_diff_v1.restype = C.c_uint8
    lib.blood_last_trap_code.argtypes = []
    lib.blood_last_trap_code.restype = C.c_int32
    return lib


def frame(key, kind, title, year, tmdb, added, updated):
    # ascii(str) is injective even for lone surrogates, and valid UTF-8 for Blood.
    key = ascii(key).encode("ascii")
    kind = kind.encode("utf8", "surrogatepass")
    title = title.encode("utf8", "surrogatepass")
    length = FIXED + len(kind) + len(title)
    try:
        header = HEADER.pack(len(key), length, len(kind), year is not None,
                             year or 0, tmdb, added, updated)
    except PackError:
        # Current JSON integers may exceed SQLite's signed 64-bit range.
        # No stored snapshot can equal them. Reserve year flag 2 for this case.
        header = HEADER.pack(len(key), length, len(kind), 2, 0, 0, 0, 0)
    return header + kind + title + key


def pack(rows: Iterable[sqlite3.Row], items: list[MediaItem]) -> tuple[bytes, bytes]:
    prior = b"".join(frame(*row[:7]) for row in rows)
    current = b"".join(frame(r.rating_key, r.media_type, r.title, r.year,
                             r.tmdb_id, r.added_at, r.updated_at) for r in items)
    return prior, current


def classify(prior: bytes, current: bytes, count: int):
    lib = library()
    flags = C.create_string_buffer(count)
    ok = lib.inventory_diff_v1(prior, len(prior), current, len(current), flags, count)
    trap = lib.blood_last_trap_code()
    if trap or ok != 1:
        raise RuntimeError(f"Blood rejected inventory (trap {trap})")
    return flags.raw


def decode(items: list[MediaItem], flags: bytes) -> DiffResult:
    entries = []
    for item, flag in zip(items, flags, strict=True):
        if flag == 1:
            entries.append(DiffEntry("new", item))
        elif flag == 2:
            entries.append(DiffEntry("changed", item))
        elif flag:
            raise RuntimeError("Invalid inventory classification")
    return DiffResult(False, tuple(entries))


class BloodLedger(Ledger):
    def diff(self, items: Iterable[MediaItem]) -> DiffResult:
        if not self._has_baseline():
            return DiffResult(needs_baseline=True)
        current = list(items)
        rows = self.db.execute(
            "SELECT rating_key, media_type, title, year, tmdb_id, added_at, updated_at, "
            "seen_at FROM inventory"
        )
        prior_bytes, current_bytes = pack(rows, current)
        return decode(current, classify(prior_bytes, current_bytes, len(current)))
