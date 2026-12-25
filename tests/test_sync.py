import tempfile
import unittest
from pathlib import Path

from plex_artwork_sync.models import ArtworkSet, MediaItem
from plex_artwork_sync.state import Ledger
from plex_artwork_sync.sync import SyncService


class FakePlex:
    def __init__(self, items: list[MediaItem]) -> None:
        self.items = items
        self.uploads: list[tuple[str, str, str]] = []

    def inventory(self) -> list[MediaItem]:
        return self.items

    def upload(self, item: MediaItem, kind: str, content: bytes) -> None:
        self.uploads.append((item.rating_key, kind, content.decode()))


class FakeArtwork:
    def __init__(self, sets: dict[int, list[ArtworkSet]]) -> None:
        self.sets = sets

    def ranked_sets(self, item: MediaItem) -> list[ArtworkSet]:
        return self.sets.get(item.tmdb_id, [])

    def download(self, asset_id: str) -> bytes:
        return asset_id.encode()


def item(key: str = "10", updated_at: int = 100) -> MediaItem:
    return MediaItem(key, "movie", "Example Movie", 2026, 123, 90, updated_at)


class SyncContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.temp_dir.name) / "state.sqlite")

    def tearDown(self) -> None:
        self.ledger.close()
        self.temp_dir.cleanup()

    def test_dry_run_reports_without_uploading_or_advancing_state(self) -> None:
        self.ledger.baseline([item()])
        changed = item(updated_at=101)
        plex = FakePlex([changed])
        artwork = FakeArtwork(
            {123: [ArtworkSet("Pejamas", {"poster": "poster-1"})]}
        )

        report = SyncService(plex, artwork, self.ledger).run(dry_run=True)

        self.assertEqual(report.updated, ())
        self.assertEqual(report.planned, ("Example Movie (2026)",))
        self.assertEqual(plex.uploads, [])
        self.assertEqual(len(self.ledger.diff([changed]).items), 1)
        run = self.ledger.recent_runs()[0]
        self.assertEqual(run["dry_run"], 1)
        self.assertEqual(run["item_count"], 1)

    def test_protected_only_matches_stay_visible_without_download_or_snapshot_advance(self):
        self.ledger.baseline([item()])
        changed = item(updated_at=101)
        plex = FakePlex([changed])
        artwork = FakeArtwork({123: [ArtworkSet("A", {"poster": "first"}),
                                    ArtworkSet("B", {"album": "second", "other": "third"})]})
        artwork.download = self.fail
        sync = SyncService(plex, artwork, self.ledger, protected_poster_keys=frozenset({"10"}))
        for kwargs in ({"dry_run": True}, {}, {"force": True, "title": changed.title}):
            report = sync.run(**kwargs)
            self.assertEqual(report.protected, ("Example Movie (2026) [key 10]",))
            self.assertFalse(report.failed or report.planned or report.updated or plex.uploads)
            self.assertEqual(report.details, ("poster=protected",))
            self.assertEqual(len(self.ledger.diff([changed]).items), 1)
            self.assertEqual(self.ledger.recent_runs()[0]["protected_count"], 1)

    def test_sync_uses_ranked_art_and_only_uploads_selected_items(self) -> None:
        existing = item()
        other = MediaItem("20", "movie", "Untouched", 2025, 999, 80, 100)
        self.ledger.baseline([existing, other])
        changed = item(updated_at=101)
        plex = FakePlex([changed, other])
        artwork = FakeArtwork(
            {
                123: [
                    ArtworkSet("Pejamas", {"poster": "poster-1"}),
                    ArtworkSet("willtong93", {"poster": "poster-2"}),
                ]
            }
        )

        report = SyncService(plex, artwork, self.ledger).run()

        self.assertEqual(plex.uploads, [("10", "poster", "poster-1")])
        self.assertEqual(report.updated, ("Example Movie (2026)",))
        self.assertEqual(report.unchanged, ())

    def test_title_force_targets_one_item_even_without_a_diff(self) -> None:
        target = item()
        other = MediaItem("20", "movie", "Untouched", 2025, 999, 80, 100)
        self.ledger.baseline([target, other])
        plex = FakePlex([target, other])
        artwork = FakeArtwork(
            {123: [ArtworkSet("willtong93", {"poster": "poster-2"})]}
        )

        report = SyncService(plex, artwork, self.ledger).run(
            title="Example Movie", force=True
        )

        self.assertEqual(plex.uploads, [("10", "poster", "poster-2")])
        self.assertEqual(report.updated, ("Example Movie (2026)",))


if __name__ == "__main__":
    unittest.main()
