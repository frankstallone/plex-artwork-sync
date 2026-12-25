"""Exercise a non-editable installation through its real console script."""
import csv
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fixtures import HERE, inventory, routes
from plex_artwork_sync.state import Ledger


@contextmanager
def service(paths, delay=0, *, fake_provider=False):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def handle_request(self):
            path = self.path.partition("?")[0]
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            requests.append((self.command, path, body))
            if delay:
                time.sleep(delay / 1000)
            result = paths.get(path, paths.get(path.rpartition("/")[0], 404))
            if callable(result):
                result = result()
            if isinstance(result, int):
                self.send_error(result)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(result)))
            self.end_headers()
            self.wfile.write(result)

        do_GET = do_POST = handle_request

    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Handler) as server:
        home = Path(tmp)
        state = home / "fixture.sqlite"
        port = server.server_port
        (home / "fixture.toml").write_text(f'[plex]\nurl="http://127.0.0.1:{port}"\n')
        cli = Path(sys.prefix) / "bin/plex-artwork-sync"
        if sys.prefix == sys.base_prefix or not cli.is_file():
            raise RuntimeError("Use the test consumer venv")
        env = dict(HOME=tmp, PATH=os.defpath, NO_PROXY="*", PLEX_TOKEN="synthetic",
                   PYTHONPATH=str(HERE / "consumer"), FIXTURE_PORT=str(port), PYTHONNOUSERSITE="1")

        if fake_provider:
            env["PATH"] = str(home / "bin")

        def invoke(*args, engine="blood", status=0):
            requests.clear()
            (home / "rss").unlink(missing_ok=True)
            start = time.perf_counter_ns()
            result = subprocess.run([str(cli), "--config", "fixture.toml", "--state", str(state),
                                     "--engine", engine, *args], env=env, cwd=tmp,
                                    capture_output=True, text=True, timeout=60)
            ms = (time.perf_counter_ns() - start) / 1e6
            if result.returncode != status:
                raise AssertionError((result, requests))
            return result.stdout + result.stderr, ms, int((home / "rss").read_text())

        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield state, invoke, requests
        finally:
            server.shutdown()
            thread.join()


def benchmark(writer, size, changes, delay):
    old, new = inventory(size, changes)
    if size == 1734:
        old = [replace(i, media_type="movie") for i in old]
        new = [replace(i, media_type="movie") for i in new]
    paths = routes(new)
    if size == 1734:
        paths["/library/sections"] = json.dumps(
            {"MediaContainer": {"Directory": [{"key": "1", "type": "movie"}]}}).encode()
    args = ("sync", "--dry-run") if changes else ("diff",)
    with service(paths, delay) as (state, invoke, requests):
        db = Ledger(state)
        db.baseline(old)
        db.close()
        for i in range(22):
            results = []
            for engine in ("python", "blood")[::(-1 if i % 2 else 1)]:
                output, ms, rss = invoke(*args, engine=engine)
                assert len(requests) == (2 if size == 1734 else 3) + changes
                assert all(method == "GET" for method, _, _ in requests)
                assert ("20 matched" if changes else "No Plex movie") in output
                results.append((output, tuple(requests)))
                if i:
                    writer.writerow([args[0], size, changes, delay, engine, i, ms, rss])
            assert results[0] == results[1]
    print(size, changes, delay, flush=True)


if __name__ == "__main__":
    with open(sys.argv[1], "w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow("stage size changes delay_ms engine trial ms rss_bytes".split())
        for size in (1734, 2000, 50000):
            benchmark(writer, size, 0, 0)
            benchmark(writer, size, 20, 0)
        benchmark(writer, 1734, 20, 5)
