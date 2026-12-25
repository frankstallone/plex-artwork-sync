"""Opt-in native inventory scan. No automatic retry or engine substitution."""
from __future__ import annotations

import ctypes as C
import hashlib
import json
import platform
import struct
import sys
from collections.abc import Iterable
from functools import cache
from pathlib import Path

from .models import DiffEntry, DiffResult, InventoryScan, MediaItem
from .plex import PlexClient
from .state import Ledger

MAX_BYTES = 64 * 1024 * 1024
SOURCES = Path(__file__).with_name("kernel")
BUILD_HELP = "Run python -m plex_artwork_sync.build_blood in a macOS arm64 venv or use --engine python"


def library_path() -> Path:
    if (sys.platform != "darwin" or platform.machine() != "arm64"
            or int(platform.mac_ver()[0].split(".")[0]) < 15 or sys.prefix == sys.base_prefix):
        raise RuntimeError(BUILD_HELP)
    digest = hashlib.sha256()
    for path in sorted(SOURCES.glob("?*.blood")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return Path(sys.prefix) / "lib" / "plex-artwork-sync" / f"{digest.hexdigest()}.dylib"


def open_library(path: Path) -> C.CDLL:
    try:
        lib = C.CDLL(str(path))
        lib.plex_inventory_abi.argtypes = []
        lib.plex_inventory_abi.restype = C.c_uint64
        if lib.plex_inventory_abi() != 2:
            raise RuntimeError(f"Incompatible Blood ABI. {BUILD_HELP}")
        lib.plex_diff_v2.argtypes = [
            C.c_char_p, C.c_size_t, C.c_char_p, C.c_size_t, C.c_uint8, C.c_void_p, C.c_size_t
        ]
        lib.plex_diff_v2.restype = C.c_uint64
        lib.blood_last_trap_code.argtypes = []
        lib.blood_last_trap_code.restype = C.c_int32
        return lib
    except (AttributeError, OSError) as exc:
        raise RuntimeError(f"Missing or incompatible Blood library. {BUILD_HELP}") from exc


@cache
def load_library() -> C.CDLL:
    return open_library(library_path())


def frame_pages(pages: Iterable[bytes]) -> bytes:
    parts = []
    total = 0
    for page in pages:
        total += 8 + len(page)
        if total > MAX_BYTES:
            raise RuntimeError("Plex inventory exceeds Blood limit. Use --engine python")
        parts.extend((struct.pack("<Q", len(page)), page))
    return b"".join(parts)


def compare(prior: bytes, pages: bytes, full: bool = False) -> bytes:
    lib = load_library()
    size = max(4096, len(pages) // 2)
    for _ in range(2):
        output = C.create_string_buffer(size)
        n = lib.plex_diff_v2(prior, len(prior), pages, len(pages), full, output, size)
        if lib.blood_last_trap_code():
            raise RuntimeError("Blood inventory trap. Use --engine python")
        if n == 0 or n > MAX_BYTES:
            raise ValueError("Blood rejected Plex data, snapshot or size. Use --engine python")
        if n <= size:
            return output[:n]
        size = n
    raise RuntimeError("Inconsistent Blood result size")


def decode(data: bytes, *, baseline: bool, full: bool) -> InventoryScan:
    rows = json.loads(data)
    if not isinstance(rows, list):
        raise ValueError("Invalid Blood result")
    entries, inventory = [], []
    for row in rows:
        if (not isinstance(row, list) or len(row) != 8 or type(row[0]) is not int
                or row[0] not in (0, 1, 2) or (not full and row[0] == 0)
                or (baseline and row[0] != 1)
                or not all(isinstance(s, str) for s in row[1:4])
                or (row[4] is not None and type(row[4]) is not int)
                or not all(type(n) is int for n in row[5:])):
            raise ValueError("Invalid Blood inventory row")
        item = MediaItem(*row[1:])
        if full:
            inventory.append(item)
        if row[0] and not baseline:
            entries.append(DiffEntry("new" if row[0] == 1 else "changed", item))
    return InventoryScan(DiffResult(baseline, tuple(entries)), tuple(inventory))


class BloodPlex(PlexClient):
    response_limit = MAX_BYTES

    def _scan(self, prior: bytes | None, full: bool) -> InventoryScan:
        full = full or prior is None
        pages = frame_pages(self.inventory_pages())
        data = compare(b"[]" if prior is None else prior, pages, full)
        return decode(data, baseline=prior is None, full=full)

    def scan(self, ledger: Ledger, full: bool = False) -> InventoryScan:
        return self._scan(ledger.snapshot_json(MAX_BYTES), full)

    def inventory(self) -> list[MediaItem]:
        return list(self._scan(None, True).inventory)
