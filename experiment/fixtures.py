"""Synthetic loopback Plex and MediUX, with no writes allowed over HTTP."""
import json
import os
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from plex_artwork_sync.models import MediaItem
from plex_artwork_sync.state import Ledger

HERE = Path(__file__).resolve().parent
SRC = Path.cwd().resolve() / "src"
CLI = Path(os.environ.get("FIXTURE_CLI", Path.home() / ".local/bin/plex-artwork-sync"))


def inventory(size, changes):
    prior = [
        MediaItem(str(i), "movie" if i % 4 else "show", f"Title {i} – 東京",
                  1980 + i % 45 if i % 13 else None, i + 100000,
                  1600000000 + i, 1700000000 + i)
        for i in range(size)
    ]
    current = prior.copy()
    for i in range(changes):
        pos = i * size // changes + (i % 4 if size >= changes * 4 else 0)
        row = current[pos]
        current[pos] = (replace(row, updated_at=row.updated_at + 1) if i % 2
                        else replace(row, rating_key=str(size + i)))
    return prior, current


def page(kind):
    def asset(num, creator, name):
        return {"id": name, "modified_on": "2026-01-01", "uploaded_by": {"username": creator},
                "set_id": {"id": num, "set_name": creator}}

    assets = [asset(2, "willtong93", "secondary"), asset(1, "Pejamas", "preferred"),
              asset(3, "Pejamas", "winner"), asset(4, "Unknown", "ignored")]
    posters = {kind + "_posters": assets}
    if kind == "show":
        posters["seasons"] = [{"season_number": 1, "season_posters": assets[:1]}]
    data = {kind + "Posters": posters,
            kind + "Backdrops": {kind + "_backdrops": [asset(2, "willtong93", "background")]},
            kind + "Albums": {}, kind + "Logos": [], "children": []}
    return json.dumps(data, separators=(",", ":")).replace('"', r'\"').encode()


def routes(current):
    sections = []
    paths = {}
    for key, kind in enumerate(("movie", "show"), 1):
        sections.append({"key": str(key), "type": kind})
        rows = [
            dict(ratingKey=r.rating_key, type=kind, title=r.title, year=r.year,
                 addedAt=r.added_at, updatedAt=r.updated_at,
                 Guid=[{"id": "imdb://tt0"}, {"id": f"tmdb://{r.tmdb_id}"}])
            for r in current if r.media_type == kind
        ]
        paths[f"/library/sections/{key}/all"] = json.dumps(
            {"MediaContainer": {"Metadata": rows}}).encode()
        paths[f"/{kind}s"] = page(kind)
    paths["/library/sections"] = json.dumps({"MediaContainer": {"Directory": sections}}).encode()
    return paths


@contextmanager
def fixture(size, changes, *, seed=True, delay_ms=0):
    prior, current = inventory(size, changes)
    responses = routes(current)
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            requests.append("POST")
            self.send_error(405)

        def do_GET(self):
            path = self.path.partition("?")[0]
            requests.append(path)
            if delay_ms:
                time.sleep(delay_ms / 1000)
            data = responses.get(path, responses.get(path.rpartition("/")[0]))
            if data is None:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Handler) as server:
        home = Path(tmp)
        port = server.server_port
        (home / "fixture.toml").write_text(f'[plex]\nurl="http://127.0.0.1:{port}"\n')
        state = home / "test.sqlite"
        if seed:
            ledger = Ledger(state)
            ledger.baseline(prior)
            ledger.close()

        def invoke(*args, engine="python", profile=False):
            if engine not in {"python", "blood", "combined"} or not args or not (
                args in [("--help",), ("diff",)] or (args[0] == "sync" and "--dry-run" in args)
            ):
                raise ValueError("Fixture only permits help, diff and dry-run")
            requests.clear()
            (home / "rss").unlink(missing_ok=True)
            env = dict(HOME=tmp, PATH=os.defpath, NO_PROXY="*", PLEX_TOKEN="synthetic",
                       PYTHONPATH=os.pathsep.join(map(str, (HERE / "sandbox", SRC))),
                       FIXTURE_PORT=str(port), FIXTURE_SRC=str(SRC), PROFILE="1" if profile else "",
                       PLEX_ARTWORK_EXPERIMENT=engine, PYTHONNOUSERSITE="1")
            start = time.perf_counter_ns()
            result = subprocess.run([str(CLI), "--config", "fixture.toml", "--state", str(state), *args],
                                    env=env, cwd=tmp, capture_output=True, text=True, timeout=60)
            elapsed = (time.perf_counter_ns() - start) / 1e6
            rss = int((home / "rss").read_text()) if (home / "rss").exists() else None
            if rss is None or "POST" in requests:
                raise AssertionError((result, requests))
            return result, elapsed, rss

        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield invoke, requests, state
        finally:
            server.shutdown()
            thread.join()
