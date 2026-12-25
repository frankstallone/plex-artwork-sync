"""Native parity tests. Build the library first, then run with PYTHONPATH=src."""
import random
import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from fixtures import fixture, inventory, page
from native import BloodLedger, classify, frame
from plex_artwork_sync.config import DEFAULT_CREATORS
from plex_artwork_sync.mediux import MediuxClient
from plex_artwork_sync.models import MediaItem
from plex_artwork_sync.state import Ledger
from plex_artwork_sync.sync import SyncService


class DiffTests(unittest.TestCase):
    def setUp(self):
        self.db = BloodLedger(Path(":memory:"))
        self.addCleanup(self.db.close)

    def test_each_field_exact_keys_and_order(self):
        row = MediaItem("007", "show", "é\0\t\\", None, 0, -(2**63), 2**63 - 1)
        self.db.baseline([row])
        changes = [
            replace(row, **mutation)
            for mutation in (
                dict(media_type="movie"), dict(title="e\u0301\0\t\\"), dict(year=0),
                dict(tmdb_id=2**64), dict(added_at=0), dict(updated_at=-1),
            )
        ]
        added = replace(row, rating_key="7")
        current = [added, row, *changes, added]
        result = self.db.diff(iter(current))
        self.assertEqual([e.kind for e in result.items], ["new"] + ["changed"] * 6 + ["new"])
        self.assertEqual([e.item for e in result.items], [added, *changes, added])
        self.assertEqual(result, Ledger.diff(self.db, current))

    def test_seeded_inventory_parity(self):
        rng = random.Random(7351)
        words = ["", "01", "1", "x\0y", "Straße", "𝄞", "e\u0301", "é", "a" * 4096, "\n|,"]
        for case in range(300):
            with self.subTest(case=case):
                self.db.db.execute("DELETE FROM inventory")
                before = [
                    MediaItem(rng.choice(words) + str(i), rng.choice(("movie", "show")),
                              rng.choice(words), rng.choice([0, None, 1998]), i, -i, i * 500)
                    for i in range(rng.randrange(70))
                ]
                self.db.baseline(before)
                current = []
                for row in before:
                    for _ in range(rng.randrange(3)):
                        current.append(rng.choice([
                            row, replace(row, title=rng.choice(words)),
                            replace(row, rating_key="new:" + row.rating_key),
                            replace(row, updated_at=rng.randrange(-100, 100)),
                            replace(row, year=rng.choice([None, 0, 2024])),
                        ]))
                rng.shuffle(current)
                self.assertEqual(self.db.diff(iter(current)), Ledger.diff(self.db, current))

    def test_bad_native_frames_never_return_partial_decisions(self):
        valid = frame("k", "movie", "a", None, 1, 2, 3)
        for prior, now, count in [(valid[:-1], valid, 1), (valid, valid + b"x", 1),
                                  (b"", valid, 0), (valid, b"", 1), (b"", valid[:-1] + b"\xff", 1)]:
            with self.assertRaisesRegex(RuntimeError, "rejected inventory"):
                classify(prior, now, count)
        self.assertEqual(classify(valid, valid, 1), b"\0")


class ServiceTests(unittest.TestCase):
    def test_first_sync_priority_partial_failure_retry_and_refresh(self):
        old, _ = inventory(4, 0)
        changed = [replace(r, updated_at=100) for r in old[:3]] + old[3:]
        refreshed = [replace(r, updated_at=101) for r in changed]
        received = []

        class Plex:
            rows = old

            def inventory(self):
                return self.rows

            def upload(self, item, kind, content):
                received.append((item.rating_key, kind, content))
                if item.rating_key == "1" and kind == "backdrop":
                    raise RuntimeError("simulated upload failure")
                self.rows = refreshed

        def fetch(kind, tmdb):
            return "" if tmdb == old[2].tmdb_id else page(kind).decode()

        plex = Plex()
        art = MediuxClient(DEFAULT_CREATORS, page_fetcher=fetch, asset_fetcher=str.encode)
        with closing(BloodLedger(Path(":memory:"))) as db:
            service = SyncService(plex, art, db)
            self.assertEqual(service.run().baselined, 4)
            self.assertEqual(received, [])
            plex.rows = changed
            report = service.run()
            self.assertEqual(received, [
                ("0", "poster", b"winner"), ("0", "season:1", b"secondary"),
                ("0", "backdrop", b"background"), ("1", "poster", b"winner"),
                ("1", "backdrop", b"background"),
            ])
            self.assertEqual(report.updated, (old[0].display_name,))
            self.assertEqual(report.unchanged, (old[2].display_name,))
            self.assertEqual(report.failed, (old[1].display_name + ": simulated upload failure",))
            self.assertIn("poster=Pejamas, season:1=willtong93, backdrop=willtong93", report.details)
            self.assertEqual([e.item.rating_key for e in db.diff(refreshed).items], ["1", "2", "3"])
            # Failure and unmatched keep their pre-run values. Untargeted key 3 also stays put.
            self.assertEqual([r[0] for r in db.db.execute(
                "SELECT updated_at FROM inventory ORDER BY rating_key")],
                [101, *[r.updated_at for r in old[1:]]])
            self.assertEqual([r[0] for r in db.db.execute("SELECT outcome FROM run_items ORDER BY rowid")],
                             ["updated", "failed", "unmatched"])
            # Simulate a retry where only the successful item has a post-upload timestamp.
            plex.rows = [refreshed[0], *changed[1:]]
            retry = service.run(dry_run=True)
            self.assertEqual(retry.planned, (old[1].display_name,))
            self.assertEqual(retry.unchanged, (old[2].display_name,))
            self.assertEqual(len(received), 5)


class CliTests(unittest.TestCase):
    def test_missing_baseline_preview_does_not_seed_state(self):
        with fixture(8, 0, seed=False) as (invoke, requests, state):
            for engine in ("python", "blood", "combined"):
                diff, *_ = invoke("diff", engine=engine)
                self.assertEqual(diff.returncode, 2)
                self.assertIn("No baseline yet", diff.stdout)
                preview, *_ = invoke("sync", "--dry-run", engine=engine)
                self.assertEqual(preview.returncode, 0)
                self.assertIn("Would establish initial baseline: 8", preview.stdout)
                self.assertEqual(len(requests), 3)
                with closing(sqlite3.connect(state)) as db:
                    for table in ("inventory", "meta", "runs"):
                        self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone(), (0,))

    def test_cli_exact_target_and_dry_run_effects(self):
        with fixture(40, 4) as (invoke, requests, state), closing(sqlite3.connect(state)) as db:
            original = list(db.execute("SELECT * FROM inventory ORDER BY rating_key"))
            title = "TITLE 1 – 東京"
            cases = [
                (["diff"], 0, "last successful run: 4", 3),
                (["sync", "--dry-run"], 0, "4 matched", 7),
                (["sync", "--dry-run", "--title", title], 0, "0 matched", 3),
                (["sync", "--dry-run", "--title", title, "--force"], 0, "1 matched", 4),
                (["sync", "--dry-run", "--title", "Title 1", "--force"], 1, "No exact Plex title", 3),
                (["sync", "--dry-run", "--force"], 2, "--force requires --title", 0),
            ]
            for args, code, message, count in cases:
                outputs = []
                for engine in ("python", "blood", "combined"):
                    result, *_ = invoke(*args, engine=engine)
                    self.assertEqual(result.returncode, code, result)
                    self.assertIn(message, result.stdout + result.stderr)
                    self.assertEqual(len(requests), count)
                    if count == 4:
                        self.assertEqual(requests[-1], "/movies/100001")
                    outputs.append((result.stdout, result.stderr, tuple(requests)))
                    self.assertEqual(original, list(db.execute("SELECT * FROM inventory ORDER BY rating_key")))
                for output in outputs[1:]:
                    self.assertEqual(output, outputs[0])
            self.assertEqual(list(db.execute("SELECT dry_run FROM runs")), [(1,)] * 9)
            self.assertEqual(list(db.execute("SELECT outcome, COUNT(*) FROM run_items GROUP BY outcome")),
                             [("planned", 15)])


if __name__ == "__main__":
    unittest.main()
