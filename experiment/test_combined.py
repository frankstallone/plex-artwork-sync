"""Differential tests from Plex wire bytes to ordered DiffResult and snapshot effects."""
import json
import random
import unittest
from dataclasses import replace
from pathlib import Path

from combined import RawInventory, RawPlex, StrictLedger, UnsupportedPage
from fixtures import inventory, routes
from plex_artwork_sync.models import ArtworkSet, MediaItem
from plex_artwork_sync.state import Ledger
from plex_artwork_sync.sync import SyncService


def capture(pages):
    directory = [{"type": "artist", "key": "ignored"}]
    directory.extend({"type": "movie", "key": str(i)} for i in range(len(pages)))
    return RawInventory(json.dumps({"MediaContainer": {"Directory": directory}}).encode(), pages)


def page(rows, escaped=True):
    return json.dumps({"MediaContainer": {"size": len(rows), "Metadata": rows}},
                      ensure_ascii=escaped).encode()


class RawDiffTests(unittest.TestCase):
    def setUp(self):
        self.ledger = StrictLedger(Path(":memory:"))
        self.addCleanup(self.ledger.close)

    def test_first_tmdb_missing_fields_unicode_duplicates_and_string_numbers(self):
        self.ledger.baseline([MediaItem("1", "show", "A\0Ḃ", None, 1, -3, 0)])
        row = dict(ratingKey=1, type="show", title="A\0Ḃ", year=0, addedAt="-3",
                   Guid=[{"id": "imdb://tt2"}, {"id": "tmdb://01"}, {"id": "tmdb://2"}])
        raw = capture([page([{}, {"Guid": [{}]}, row, dict(row, year="0")]),
                       page([dict(row, ratingKey="01"), dict(row, title="😀")], False)])
        diff = self.ledger.diff(raw)
        self.assertEqual([(e.kind, e.item.rating_key, e.item.year) for e in diff.items],
                         [("changed", "1", 0), ("new", "01", None), ("changed", "1", None)])
        self.assertEqual(diff, Ledger.diff(self.ledger, raw.items))

    def test_generated_raw_pages(self):
        rng = random.Random(86174)
        words = ["", "0", "001", "a\0b", "é", "e\u0301", "💿", "\n\\", '"', "東京" * 80]
        for case in range(300):
            with self.subTest(case=case):
                self.ledger.db.execute("DELETE FROM inventory")
                prior = []
                rows = []
                for i in range(rng.randrange(45)):
                    key = rng.choice(words) + str(i)
                    title = rng.choice(words)
                    year = rng.choice([None, 0, 1990])
                    prior.append(MediaItem(key, "movie", title, year, i, 1, 2))
                    for _ in range(rng.randrange(3)):
                        row = dict(ratingKey=rng.choice([key, "n" + key]),
                                   title=rng.choice([title, rng.choice(words)]),
                                   type=rng.choice(["movie", "show"]), year=year,
                                   Guid=[{"id": "imdb://1"}, {"id": f"tmdb://{i}"}],
                                   addedAt=1, updatedAt=rng.choice([2, 3, -1, 2**63-1]),
                                   other={"ignored": [False, None, {}, [1.25]]})
                        if rng.randrange(8) == 0:
                            del row["Guid"]
                        fields = list(row.items())
                        rng.shuffle(fields)
                        rows.append(dict(fields))
                self.ledger.baseline(prior)
                rng.shuffle(rows)
                split = len(rows) // 2
                raw = capture([page(rows[:split]), page(rows[split:], False)])
                self.assertEqual(self.ledger.diff(raw), Ledger.diff(self.ledger, raw.items))

    def test_unsupported_and_invalid_inputs_replay_without_new_requests(self):
        self.ledger.baseline([])
        row = dict(ratingKey="x", type="show", title="⚡", addedAt=2**65,
                   Guid=[{"id": "tmdb://42"}])
        raw = capture([page([row])])
        with self.assertRaises(UnsupportedPage):
            self.ledger.diff(raw)
        self.ledger.strict = False
        self.assertEqual(self.ledger.diff(raw), Ledger.diff(self.ledger, raw.items))
        for bad in (b'{"MediaContainer":', b'{}false', page([dict(row, Guid=[{"id": "tmdb://bad"}])])):
            with self.assertRaises(ValueError):
                self.ledger.diff(capture([page([]), bad]))
        self.assertEqual(self.ledger.recent_runs(), [])

    def test_metadata_request_order_and_snapshot_refresh_after_partial_failure(self):
        prior, _ = inventory(4, 0)
        current = [replace(item, updated_at=20) for item in prior]
        refreshed = [replace(item, updated_at=30) for item in prior]
        self.ledger.baseline(prior)
        urls = []
        uploads = []
        responses = [routes(current), routes(refreshed)]

        def get(method, path, *_):
            self.assertEqual(method, "GET")
            urls.append(path)
            return responses[(len(urls) - 1) // 3][path.partition("?")[0]]

        class FakePlex(RawPlex):
            def upload(self, item, kind, content):
                uploads.append((item.rating_key, kind, content))
                if item.rating_key == "2":
                    raise RuntimeError("fake failure")

        class Art:
            def ranked_sets(self, item):
                if item.rating_key == "3":
                    return []
                return [ArtworkSet("A", {"poster": "a"}),
                        ArtworkSet("B", {"poster": "b", "logo": "l"})]

            def download(self, asset):
                return asset.encode()

        service = SyncService(FakePlex("", "", requester=get), Art(), self.ledger)
        report = service.run()
        self.assertEqual(urls, ["/library/sections", "/library/sections/1/all?includeGuids=1",
                                "/library/sections/2/all?includeGuids=1"] * 2)
        self.assertEqual(uploads, [("1", "poster", b"a"), ("1", "logo", b"l"),
                                   ("2", "poster", b"a"), ("0", "poster", b"a"),
                                   ("0", "logo", b"l")])
        self.assertEqual(report.updated, (prior[1].display_name, prior[0].display_name))
        self.assertEqual(report.unchanged, (prior[3].display_name,))
        self.assertEqual(report.failed, (prior[2].display_name + ": fake failure",))
        self.assertEqual([e.item.rating_key for e in self.ledger.diff(refreshed).items], ["2", "3"])


if __name__ == "__main__":
    unittest.main()
