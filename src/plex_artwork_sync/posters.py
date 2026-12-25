"""HTTP and image-codec boundary for the native poster executable.

Only this process knows the Plex endpoint and token. Blood receives a
length-prefixed JSON control record plus raw input on stdin.
"""
from __future__ import annotations

import http.client
import io
import json
import os
import re
import struct
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .blood import MAX_BYTES, library_path


def executable():
    try:
        binary = library_path().with_suffix(".posters")
    except RuntimeError as exc:
        raise RuntimeError("Poster commands require a macOS 15+ arm64 virtual environment") from exc
    if not binary.is_file():
        raise RuntimeError("Build the native poster tool with python -m plex_artwork_sync.build_blood")
    return binary


def native(action: str, body: bytes = b"", **options):
    binary = executable()
    header = json.dumps({"action": action, **options}, allow_nan=False).encode()
    # The CLI uses the user's own Higgsfield login. Never inherit Plex credentials.
    env = {key: os.environ[key] for key in ("HOME", "PATH", "USER", "TMPDIR", "LANG", "XDG_CONFIG_HOME")
           if key in os.environ}
    try:
        result = subprocess.run([str(binary)], input=struct.pack("<I", len(header)) + header + body,
                                capture_output=True, env=env, timeout=980, umask=0o077)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Poster timeout. Inspect Higgsfield history before retrying") from None
    if result.returncode:
        reason = result.stderr.decode(errors="replace").strip() if result.returncode == 1 else ""
        raise RuntimeError(reason or "Poster operation failed. Inspect job history before retrying")
    return json.loads(result.stdout)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Source:
    def __init__(self, settings):
        self.url = settings.plex_url.rstrip("/")
        self.token = settings.plex_token
        self.opener = urllib.request.build_opener(NoRedirect(), urllib.request.ProxyHandler({}))

    def get(self, path: str, *, image=False):
        request = urllib.request.Request(self.url + path, headers={
            "Accept": "image/*" if image else "application/json", "X-Plex-Token": self.token,
        })
        try:
            return self.opener.open(request, timeout=15)
        except urllib.error.HTTPError as error:
            location = error.headers.get("Location", "")
            error.close()
            target = urllib.parse.urlsplit(location)
            if (not image or error.code not in {301, 302, 303, 307, 308}
                    or target.scheme != "https" or target.netloc != "images.plex.tv"
                    or "/transcode" in urllib.parse.unquote(target.path).lower()
                    or any(k.lower() in {"width", "height", "w", "h", "x-plex-token"}
                           for k, _ in urllib.parse.parse_qsl(target.query, keep_blank_values=True))
                    or self.token in urllib.parse.unquote(location)):
                raise ValueError("Plex request failed or unsafe redirect") from None
            # A fresh request strips Plex headers, and no second redirect is allowed.
            return self.opener.open(urllib.request.Request(location), timeout=15)

    @staticmethod
    def read(response, limit):
        expected = response.length
        data = response.read(limit + 1)
        if len(data) > limit or (expected is not None and expected != len(data)):
            raise ValueError("Truncated or oversized Plex response")
        return data

    def metadata(self, path):
        with self.get(path) as response:
            return self.read(response, MAX_BYTES)

    def poster(self, movie):
        key, path = movie["key"], movie["thumb"]
        if not key.isascii() or not key.isdigit() or not re.fullmatch(
            rf"/library/metadata/{key}/thumb(?:/[0-9]+)?", path
        ):
            raise ValueError("Unsupported or missing selected poster path")
        return self.get(path, image=True)

    @staticmethod
    def dimensions(response):
        from PIL import ImageFile

        # Large embedded profiles can precede JPEG dimensions. Grow the
        # probe geometrically to bound repeated parsing and normal traffic.
        parser = ImageFile.Parser()
        read = 0
        for limit in (4096, 16384, 65536, 262144, 1048576, 4194304, 8388608):
            chunk = response.read(limit - read)
            if not chunk:
                break
            read += len(chunk)
            parser.feed(chunk)
            if parser.image is not None:
                return parser.image.size
        return 0, 0

    def measure(self, pair):
        from PIL import Image

        position, movie = pair
        width = height = 0
        try:
            with self.poster(movie) as response:
                width, height = self.dimensions(response)
        except (OSError, ValueError, SyntaxError, http.client.HTTPException, Image.DecompressionBombError):
            pass
        return dict(position=position, title=movie["title"], year=movie["year"],
                    width=width, height=height)

    def reference(self, movie):
        from PIL import Image

        limit = 24 * 1024 * 1024
        with self.poster(movie) as response:
            data = self.read(response, limit)
        if not data or len(data) > limit:
            raise ValueError("Selected poster is missing or exceeds 24 MiB")
        try:
            with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
                extension = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}[image.format]
                if image.width * image.height > 40_000_000:
                    raise ValueError("Poster exceeds 40 megapixels")
                image.load()
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError("Unable to decode selected poster") from exc
        return extension, data


def run(args, settings):
    executable()
    try:
        return _run(args, settings)
    except http.client.HTTPException as exc:
        raise RuntimeError("Failed to read Plex response") from exc


def _run(args, settings):
    source = Source(settings)
    if args.command == "artwork-audit":
        from .artwork import audit

        return audit(source, settings.protected_poster_keys, args)
    section, = native("section", source.metadata("/library/sections"), section=args.section)
    key = section["key"]
    body = source.metadata(f"/library/sections/{key}/all")
    if args.command == "poster-audit":
        if args.below <= 0:
            raise ValueError("--below must be positive")
        movies = native("list", body)
        with ThreadPoolExecutor(max_workers=4) as pool:
            measured = list(pool.map(source.measure, enumerate(movies)))
        report = native("audit", json.dumps(measured).encode(), below=args.below)
        missing = report["unavailable"]
        print(f"Measured {report['total'] - missing}/{report['total']} selected posters, "
              f"{len(report['low'])} below {args.below}px, {missing} unavailable")
        for row in report["low"]:
            print(f"  {row['width']}x{row['height']}  {row['title']} ({row['year'] or 'unknown year'})")
        return 0

    movie, = native("select", body, title=args.title, year=args.year or 0)
    extension, image = "", b""
    if args.execute and args.mode == "restore":
        extension, image = source.reference(movie)
    result = native("draft", image, key=movie["key"], title=movie["title"], year=movie["year"],
                    mode=args.mode, model=args.model, resolution=args.resolution,
                    thinking=args.thinking_level or "", brief=args.brief, execute=args.execute,
                    cap=args.max_credits or "", output=str(args.output.absolute()) if args.output else "",
                    extension=extension)
    if args.execute:
        print(result["result"])
        print(f"Draft receipt saved to {args.output / 'result.json'}")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        print("Plan only. No generation or reference upload.")
    return 0
