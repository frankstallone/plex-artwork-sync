from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class MediaItem:
    rating_key: str
    media_type: str
    title: str
    year: int | None
    tmdb_id: int
    added_at: int
    updated_at: int

    @property
    def display_name(self) -> str:
        return f"{self.title} ({self.year})" if self.year else self.title


@dataclass(frozen=True, slots=True)
class ArtworkSet:
    creator: str
    assets: dict[str, str]
    set_id: int | None = None
    title: str = ""


@dataclass(frozen=True, slots=True)
class DiffEntry:
    kind: str
    item: MediaItem


@dataclass(frozen=True, slots=True)
class DiffResult:
    needs_baseline: bool
    items: tuple[DiffEntry, ...] = ()


@dataclass(frozen=True, slots=True)
class InventoryScan:
    diff: DiffResult
    # Only required for baseline creation and exact-title matching.
    inventory: tuple[MediaItem, ...] = ()


@dataclass(frozen=True, slots=True)
class SyncReport:
    baselined: int = 0
    planned: tuple[str, ...] = ()
    updated: tuple[str, ...] = ()
    unchanged: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()
    details: tuple[str, ...] = field(default_factory=tuple)
    protected: tuple[str, ...] = ()
