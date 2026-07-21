import tempfile
import unittest
from pathlib import Path

from plex_artwork_sync.models import MediaItem
from plex_artwork_sync.state import Ledger


def movie(*, key: str = "10", updated_at: int = 100) -> MediaItem:
    return MediaItem(
        rating_key=key,
        media_type="movie",
        title="Example Movie",
        year=2026,
        tmdb_id=123,
        added_at=90,
        updated_at=updated_at,
    )


class LedgerContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.temp_dir.name) / "state.sqlite")

    def tearDown(self) -> None:
        self.ledger.close()
        self.temp_dir.cleanup()

    def test_first_snapshot_establishes_a_safe_baseline(self) -> None:
        item = movie()

        result = self.ledger.diff([item])

        self.assertTrue(result.needs_baseline)
        self.assertEqual(result.items, ())
        self.ledger.baseline([item])
        self.assertFalse(self.ledger.diff([item]).needs_baseline)

    def test_diff_reports_new_and_changed_items_since_baseline(self) -> None:
        original = movie()
        self.ledger.baseline([original])
        changed = movie(updated_at=101)
        added = movie(key="11")

        result = self.ledger.diff([changed, added])

        self.assertEqual(
            [(entry.kind, entry.item.rating_key) for entry in result.items],
            [("changed", "10"), ("new", "11")],
        )

    def test_only_successful_items_leave_the_retry_queue(self) -> None:
        original = movie()
        self.ledger.baseline([original])
        changed = movie(updated_at=101)
        added = movie(key="11")

        self.ledger.record_run(
            [changed, added],
            outcomes={"10": "updated", "11": "unmatched"},
        )

        result = self.ledger.diff([changed, added])
        self.assertEqual(
            [(entry.kind, entry.item.rating_key) for entry in result.items],
            [("new", "11")],
        )


if __name__ == "__main__":
    unittest.main()
