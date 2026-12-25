from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from .models import ArtworkSet, InventoryScan, MediaItem, SyncReport
from .state import Ledger


class PlexPort(Protocol):
    def inventory(self) -> list[MediaItem]: ...

    def upload(self, item: MediaItem, kind: str, content: bytes) -> None: ...


class ArtworkPort(Protocol):
    def ranked_sets(self, item: MediaItem) -> list[ArtworkSet]: ...

    def download(self, asset_id: str) -> bytes: ...


class SyncService:
    def __init__(
        self, plex: PlexPort, artwork: ArtworkPort, ledger: Ledger, *,
        scan: Callable[[bool], InventoryScan] | None = None,
        protected_poster_keys: frozenset[str] = frozenset(),
    ) -> None:
        self.scan = scan
        self.protected_poster_keys = protected_poster_keys
        self.plex = plex
        self.artwork = artwork
        self.ledger = ledger

    def run(
        self,
        *,
        dry_run: bool = False,
        title: str | None = None,
        force: bool = False,
    ) -> SyncReport:
        if self.scan is None:
            inventory = self.plex.inventory()
            diff = self.ledger.diff(inventory)
        else:
            result = self.scan(bool(title))
            inventory, diff = result.inventory, result.diff
        if diff.needs_baseline and not (title and force):
            if not dry_run:
                self.ledger.baseline(inventory)
            return SyncReport(baselined=len(inventory))

        candidates = [entry.item for entry in diff.items]
        if title:
            matches = [item for item in inventory if item.title.casefold() == title.casefold()]
            if not matches:
                return SyncReport(failed=(f"No exact Plex title: {title}",))
            if not force:
                changed_keys = {item.rating_key for item in candidates}
                matches = [item for item in matches if item.rating_key in changed_keys]
            candidates = matches

        protected: list[str] = []
        planned: list[str] = []
        updated: list[str] = []
        unmatched: list[str] = []
        failed: list[str] = []
        outcomes: dict[str, str] = {}
        details: dict[str, str] = {}

        for item in candidates:
            try:
                selected = self._select_assets(self.artwork.ranked_sets(item))
                if item.rating_key in self.protected_poster_keys and selected:
                    # Only explicitly independent targets may pass. Album and
                    # unknown kinds currently default to Plex's poster endpoint.
                    allowed = {
                        kind: asset for kind, asset in selected.items()
                        if kind in {"backdrop", "logo"} or kind.startswith("season:")
                    }
                    if len(allowed) != len(selected):
                        protected.append(f"{item.display_name} [key {item.rating_key}]")
                        details[item.rating_key] = "poster=protected"
                        if not allowed:
                            outcomes[item.rating_key] = "protected"
                            continue
                        selected = allowed
                if not selected:
                    unmatched.append(item.display_name)
                    outcomes[item.rating_key] = "unmatched"
                    continue
                planned.append(item.display_name)
                if dry_run:
                    outcomes[item.rating_key] = "planned"
                    continue
                for kind, (creator, asset_id) in selected.items():
                    self.plex.upload(item, kind, self.artwork.download(asset_id))
                updated.append(item.display_name)
                outcomes[item.rating_key] = "updated"
                attribution = [f"{kind}={creator}" for kind, (creator, _) in selected.items()]
                if item.rating_key in details:
                    attribution.insert(0, details[item.rating_key])
                details[item.rating_key] = ", ".join(attribution)
            except Exception as error:  # The boundary must leave failures retryable.
                failed.append(f"{item.display_name}: {error}")
                outcomes[item.rating_key] = "failed"
                details[item.rating_key] = str(error)

        if dry_run:
            self.ledger.record_run(candidates, outcomes, details, dry_run=True)
        else:
            refreshed = {item.rating_key: item for item in self.plex.inventory()}
            snapshots = [refreshed.get(item.rating_key, item) for item in candidates]
            self.ledger.record_run(snapshots, outcomes, details)

        return SyncReport(
            planned=tuple(planned),
            updated=tuple(updated),
            unchanged=tuple(unmatched),
            failed=tuple(failed),
            details=tuple(details.values()),
            protected=tuple(protected),
        )

    @staticmethod
    def _select_assets(sets: list[ArtworkSet]) -> dict[str, tuple[str, str]]:
        selected: dict[str, tuple[str, str]] = {}
        for artwork_set in sets:
            for kind, asset_id in artwork_set.assets.items():
                selected.setdefault(kind, (artwork_set.creator, asset_id))
        return selected
