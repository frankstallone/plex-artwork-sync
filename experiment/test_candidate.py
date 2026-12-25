"""Run with the non-editable consumer venv after building the native library."""
import json
import random
import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from consumer_cli import service
from fixtures import inventory, routes
from plex_artwork_sync import blood
from plex_artwork_sync.blood import BloodPlex, load_library
from plex_artwork_sync.plex import PlexClient
from plex_artwork_sync.state import Ledger


class CandidateTests(unittest.TestCase):
    def test_real_cli_lifecycle_and_python_snapshot_replay(self):
        prior, _ = inventory(4, 0)
        changed = [replace(r, updated_at=20) for r in prior]
        refreshed = [replace(r, updated_at=30) for r in prior]
        paths = routes(prior)
        with service(paths) as (state, run, requests):
            self.assertIn("Would establish", run("sync", "--dry-run")[0])
            self.assertIn("No baseline", run("diff", status=2)[0])
            self.assertIn("Established", run("sync")[0])
            self.assertTrue(all(m == "GET" for m, *_ in requests))
            self.assertIn("Baseline saved", run("baseline", engine="python")[0])
            paths.update(routes(changed))
            expected = run("diff", engine="python")[0]
            self.assertEqual(run("diff")[0], expected)
            self.assertIn("4 matched", run("sync", "--dry-run")[0])
            self.assertTrue(all(m == "GET" for m, *_ in requests))
            self.assertEqual(run("diff")[0], expected)
            self.assertIn("requires --title", run("sync", "--force", status=2)[0])
            self.assertFalse(requests)
            self.assertIn("No exact Plex", run("sync", "--force", "--title", "Title", status=1)[0])
            paths["/movies/100003"] = b""
            paths["/assets"] = b"fake-art"
            paths["/library/metadata/0/children"] = b'{"MediaContainer":{"Metadata":[{"index":1,"ratingKey":"40"}]}}'
            for key in ("0", "1", "2", "40"):
                for endpoint in ("posters", "arts"):
                    paths[f"/library/metadata/{key}/{endpoint}"] = b""
            paths["/library/metadata/2/arts"] = 503

            def uploaded():
                paths.update(routes(refreshed))
                return b""

            paths["/library/metadata/0/arts"] = uploaded
            report = run("sync", status=1)[0]
            self.assertIn("Updated: 2; unmatched: 1; failed: 1", report)
            self.assertEqual([p.split("/")[-2] for m, p, _ in requests if m == "POST"],
                             ["1", "1", "2", "2", "0", "40", "0"])
            self.assertIn("2", run("diff")[0].splitlines()[0])
            self.assertIn("items=4 updated=2 unmatched=1 failed=1", run("runs")[0])
            with closing(sqlite3.connect(state)) as db:
                self.assertEqual([n for n, in db.execute("SELECT updated_at FROM inventory ORDER BY rating_key")],
                                 [30, 30, prior[2].updated_at, prior[3].updated_at])
                detail = db.execute("SELECT detail FROM run_items WHERE rating_key='1' AND outcome='updated'").fetchone()
                self.assertEqual(detail[0], "poster=Pejamas, backdrop=willtong93")
            title = prior[1].title.upper()
            self.assertIn("0 matched", run("sync", "--dry-run", "--title", title)[0])
            self.assertIn("1 matched", run("sync", "--dry-run", "--title", title, "--force")[0])
            self.assertEqual([p for _, p, _ in requests if p.startswith("/movies")], ["/movies/100001"])

    def test_transport_rejection_no_sync_effects(self):
        paths = routes(inventory(4, 0)[0])
        with service(paths) as (state, run, requests):
            run("baseline")
            for invalid in (503, b'{"MediaContainer":', b'{"MediaContainer":{"Metadata":[{"Guid":[{"id":"tmdb://x"}]}]}}',
                            b'{"bad":"\xff"}', b'{"MediaContainer":{},"MediaContainer":{}}'):
                paths["/library/sections/2/all"] = invalid
                output = run("sync", status=1)[0]
                self.assertNotIn("synthetic", output)
                self.assertNotIn("Traceback", output)
                self.assertTrue(all(p.startswith("/library/sections") for _, p, _ in requests))
            with closing(sqlite3.connect(state)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT count(*) FROM inventory").fetchone(), (4,))

    def test_abi_size_and_schema_guards(self):
        with patch.object(blood.C, "CDLL") as fake:
            fake.return_value.plex_inventory_abi.return_value = 99
            with self.assertRaisesRegex(RuntimeError, "Incompatible Blood ABI"):
                blood.open_library(Path("wrong"))
        with patch.object(blood, "MAX_BYTES", 18):
            with self.assertRaisesRegex(RuntimeError, "limit"):
                blood.frame_pages([b"00", b"1"])
        with closing(Ledger(Path(":memory:"))) as db:
            db.baseline(inventory(20, 0)[0])
            old = db.db.getlimit(sqlite3.SQLITE_LIMIT_LENGTH)
            with self.assertRaisesRegex(RuntimeError, "export"):
                db.snapshot_json(100)
            self.assertEqual(db.db.getlimit(sqlite3.SQLITE_LIMIT_LENGTH), old)
            db.db.execute("ALTER TABLE inventory RENAME COLUMN year TO wrong")
            with self.assertRaisesRegex(RuntimeError, "export"):
                db.snapshot_json(100000)

    def test_native_scan_matches_python_on_generated_wire_data(self):
        rng = random.Random(475)
        words = ["01", "", "a\\b", "東", "🎵", "a\0b", "Å", "A\u030a", "a" * 80]
        with closing(Ledger(Path(":memory:"))) as db:
            for case in range(300):
                rows = []
                old, _ = inventory(rng.randrange(35), 0)
                old = [replace(r, title=rng.choice(words), rating_key=rng.choice(words)+r.rating_key) for r in old]
                db.db.execute("DELETE FROM inventory")
                db.baseline(old)
                for r in old:
                    for _ in range(rng.randrange(3)):
                        row = dict(ratingKey=rng.choice([r.rating_key, "new"+r.rating_key]),
                                   title=rng.choice([r.title, rng.choice(words)]), type=r.media_type,
                                   year=rng.choice([r.year, "0", None, 0]), addedAt=str(r.added_at),
                                   updatedAt=rng.choice([r.updated_at, -2**63, 2**63-1]),
                                   Guid=[{}, {"id": "imdb://2"}, {"id": f"tmdb://{r.tmdb_id}"},
                                         {"id": "tmdb://1"}], extra=[{"foo": 0.2}])
                        if rng.randrange(8) == 0:
                            del row["Guid"]
                        rows.append(row)
                rng.shuffle(rows)
                data = json.dumps({"MediaContainer": {"Metadata": rows}}, ensure_ascii=case%2 == 0).encode()
                paths = routes([])
                paths["/library/sections/1/all"] = data

                def get(method, path, *_):
                    return paths[path.partition("?")[0]]

                expected = PlexClient("", "", requester=get).inventory()
                actual = BloodPlex("", "", requester=get).scan(db, full=True)
                self.assertEqual(list(actual.inventory), expected)
                self.assertEqual(actual.diff, db.diff(expected))
        self.assertEqual(load_library().plex_inventory_abi(), 2)


if __name__ == "__main__":
    unittest.main()
