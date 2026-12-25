"""Installed CLI, loopback Plex and temporary private report only."""
import io
import json
import unittest
import urllib.error
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image
from consumer_cli import service
from plex_artwork_sync.posters import Source


def page(rows, field="Metadata", **more):
    return json.dumps({"MediaContainer": {field: rows, **more}}).encode()


def image(w, h=300):
    data = io.BytesIO()
    Image.new("RGB", (w, h)).save(data, "PNG")
    return data.getvalue()


DIR = [dict(type="movie", title="Movies", key="1"), dict(type="show", title="TV Shows", key="2"),
       dict(type="movie", title="Movies 2", key="3")]


class ArtworkAudit(unittest.TestCase):
    def test_selected_assets_inheritance_order_and_private_gallery(self):
        shows = [dict(type="show", title="Same", year=2000, ratingKey=3,
                      thumb="/library/metadata/3/thumb", art="/library/metadata/3/art")]
        children = [dict(type="season", title="Specials", ratingKey="4", index=0,
                         parentRatingKey="3", parentTitle="Same", parentYear=2000,
                         thumb="/library/metadata/4/thumb", art="/library/metadata/3/art"),
                    dict(type="episode", ratingKey="6", thumb="/library/metadata/6/thumb"),
                    dict(type="season", title="Season 1", ratingKey="5", index=1,
                         parentRatingKey="3", parentTitle="Same",
                         thumb="/library/metadata/3/thumb", art="/library/metadata/9/art")]
        tv = iter([page(shows), page(children)])
        paths = {
            "/library/sections": page(DIR, "Directory"),
            "/library/sections/1/all": page([
                dict(type="movie", title="Same", year=2000, ratingKey="1",
                     thumb="/library/metadata/1/thumb/77", art="/library/metadata/1/art"),
                dict(type="movie", title="<script>é", ratingKey="2", thumb="/library/metadata/2/thumb"),
            ]),
            "/library/sections/2/all": lambda: next(tv),
            "/library/metadata/1/thumb/77": image(250),
            "/library/metadata/1/art": image(1280),
            "/library/metadata/2/thumb": image(150),
            "/library/metadata/3/thumb": image(500),
            "/library/metadata/3/art": image(1000),
            "/library/metadata/4/thumb": b"bad data",
        }
        with service(paths, fake_provider=True) as (state, run, requests):
            cfg = state.parent / "fixture.toml"
            cfg.write_text(cfg.read_text() + 'protected_poster_keys = ["1"]\n')
            folder = state.parent / "report"
            output = run("artwork-audit", "--output", str(folder))[0]
            self.assertIn("movie=2 show=1 season=2", output)
            self.assertFalse(state.exists() or (state.parent / ".local/state").exists())
            self.assertTrue(all(m == "GET" for m, _, _ in requests))
            sources = [p for _, p, _ in requests if p.startswith("/library/metadata")]
            self.assertEqual(set(sources), {p for p in paths if p.startswith("/library/metadata")})
            self.assertEqual(sources.count("/library/metadata/3/thumb"), 1)
            self.assertNotIn("/library/sections/3/all", [p for _, p, _ in requests])
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            report = json.loads((folder / "audit.json").read_text())
            rows = report["items"]
            self.assertEqual(len(rows), 10)
            self.assertEqual([(r["key"], r["rank"]) for r in rows if r["status"] == "low"],
                             [("2", 1), ("1", 2), ("3", 1), ("4", 2)])
            index = {(r["key"], r["asset"]): r for r in rows}
            self.assertEqual(index["3", "poster"]["status"], "ok")
            self.assertEqual(index["1", "backdrop"]["status"], "ok")
            self.assertEqual(index["2", "backdrop"]["status"], "missing")
            self.assertEqual(index["4", "poster"]["status"], "unreadable")
            self.assertEqual(index["5", "backdrop"]["status"], "unreadable")
            self.assertTrue(index["1", "poster"]["protected"])
            self.assertTrue(index["4", "backdrop"]["inherited"])
            self.assertEqual(index["4", "backdrop"]["parent"], "Same")
            self.assertTrue(index["5", "poster"]["inherited"])
            html = (folder / "index.html").read_text()
            self.assertIn("&lt;script&gt;é", html)
            self.assertNotIn("<script>", html)
            for token in ("synthetic", "127.0.0.1", "/library/metadata", "X-Plex-Token"):
                self.assertNotIn(token, html + (folder / "audit.json").read_text())
            for row in rows:
                if row["status"] == "low":
                    self.assertIn(row["filename"], html)
                    with Image.open(folder / row["filename"]) as im:
                        im.verify()
            run("artwork-audit", "--output", str(folder), status=1)
            self.assertFalse(requests)

    def test_large_embedded_metadata_before_jpeg_dimensions(self):
        buf = io.BytesIO()
        Image.new("RGB", (333, 500)).save(buf, "JPEG")
        raw = buf.getvalue()
        app = bytes.fromhex("ffe2ffff") + bytes(65533)
        paths = {
            "/library/sections": page(DIR, "Directory"),
            "/library/sections/1/all": page([dict(type="movie", title="Large", ratingKey="1",
                                                  thumb="/library/metadata/1/thumb")]),
            "/library/metadata/1/thumb": raw[:2] + app * 11 + raw[2:],
        }
        with service(paths) as (state, run, requests):
            output = run("artwork-audit", "--section", "Movies")[0]
            self.assertIn("333x500", output)
            self.assertFalse(state.exists())

    def test_custom_cutoffs_unavailable_get_and_preview_limit(self):
        paths = {
            "/library/sections": page(DIR, "Directory"),
            "/library/sections/3/all": page([
                dict(type="movie", title="One", ratingKey="8", thumb="/library/metadata/8/thumb",
                     art="/library/metadata/8/art"),
                dict(type="movie", title="Two", ratingKey="9", thumb="/library/metadata/9/thumb",
                     art="/library/metadata/9/art"),
            ]),
            "/library/metadata/8/thumb": image(601),
            "/library/metadata/9/thumb": image(600),
            "/library/metadata/8/art": 404,
            "/library/metadata/9/art": image(1000),
        }
        with service(paths) as (state, run, requests):
            report = state.parent / "out"
            cli = run("artwork-audit", "--section", "Movies 2", "--poster-below", "602",
                      "--backdrop-below", "1000", "--limit", "1", "--output", str(report))[0]
            self.assertIn("poster <602px (2:3) low=2", cli)
            self.assertIn("backdrop <1000px (16:9) low=0 missing=0 unreadable=1 ok=1", cli)
            rows = json.loads((report / "audit.json").read_text())["items"]
            self.assertEqual([r["title"] for r in rows if r["filename"]], ["Two"])
            self.assertEqual(len(list(report.glob("*.jpg"))), 1)
            self.assertFalse(state.exists())
            self.assertTrue(all(m == "GET" for m, _, _ in requests))

    def test_section_and_limit_guards(self):
        paths = {"/library/sections": page(DIR + [DIR[0]], "Directory")}
        with service(paths) as (state, run, requests):
            for arg in ("--poster-below", "--backdrop-below", "--limit"):
                run("artwork-audit", arg, "0", status=2)
                self.assertFalse(requests)
            for name in ("Movies", "movies", "TV"):
                run("artwork-audit", "--section", name, status=1)
                self.assertEqual(len(requests), 1)
            paths["/library/sections/3/all"] = page([], totalSize=2)
            run("artwork-audit", "--section", "Movies 2", status=1)
            self.assertFalse(state.exists())

    def test_redirect_never_forwards_credentials_or_accepts_resize(self):
        src = Source(SimpleNamespace(plex_url="http://plex", plex_token="fake-token"))
        for dest in ("https://other.invalid/image", "http://images.plex.tv/a",
                     "https://images.plex.tv/a?token=fake-token",
                     "https://images.plex.tv/photo/:/transcode?width=120",
                     "https://images.plex.tv/image.jpg"):
            src.opener.open = Mock(side_effect=[
                urllib.error.HTTPError("http://plex", 302, "", {"Location": dest}, io.BytesIO()),
                object(),
            ])
            if dest.endswith("/image.jpg"):
                src.get("/test", image=True)
                self.assertFalse(src.opener.open.call_args.args[0].headers)
            else:
                with self.assertRaises(ValueError):
                    src.get("/test", image=True)
                self.assertEqual(src.opener.open.call_count, 1)


if __name__ == "__main__":
    unittest.main()
