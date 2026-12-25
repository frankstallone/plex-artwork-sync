"""Read selected Plex images. No state, provider or upload dependencies."""
from __future__ import annotations

import http.client
import json
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .posters import native

ASSETS = {"poster": ("thumb", "2:3"), "backdrop": ("art", "16:9")}
KINDS = ("movie", "show", "season")
STATES = ("low", "missing", "unreadable", "ok")


class Reader:
    """One shared request clock, including gallery fetches and library pages."""

    def __init__(self, source):
        self.source = source
        self.lock = threading.Lock()
        self.next_request = 0.0

    def pace(self):
        with self.lock:
            wait = self.next_request - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.next_request = time.monotonic() + 0.04

    def metadata(self, path):
        self.pace()
        return self.source.metadata(path)

    def measure(self, path):
        from PIL import Image, ImageFile

        self.pace()
        try:
            with self.source.get(path, image=True) as response:
                parser = ImageFile.Parser()
                for _ in range(128):
                    chunk = response.read(4096)
                    if not chunk:
                        break
                    parser.feed(chunk)
                    if parser.image:
                        return parser.image.size
        except (OSError, ValueError, SyntaxError, http.client.HTTPException, Image.DecompressionBombError):
            pass
        return 0, 0

    def preview(self, path, target, expected):
        from PIL import Image
        from io import BytesIO

        self.pace()
        try:
            with self.source.get(path, image=True) as response:
                data = self.source.read(response, 24 * 1024**2)
            with Image.open(BytesIO(data)) as im:
                if im.size != expected or im.width * im.height > 40_000_000:
                    return False
                im.thumbnail((600, 540))
                clean = im.convert("RGB")
                clean.info.clear()
        except (OSError, ValueError, SyntaxError, http.client.HTTPException, Image.DecompressionBombError):
            return False
        clean.save(target, "JPEG", quality=88)
        return True


def inventory(reader, sections):
    directory = reader.metadata("/library/sections")
    libraries = [native("library", directory, section=name)[0] for name in sections]
    items = []
    for library in libraries:
        path = f"/library/sections/{library['key']}/all"
        kinds = ["movie"] if library["kind"] == "movie" else ["show", "season"]
        for kind in kinds:
            page = reader.metadata(path + ("?type=3" if kind == "season" else ""))
            for row in native("subjects", page, mode=kind):
                row["section"] = library["title"]
                items.append(row)
    return items


def selected(item, field):
    """Only this item's exact endpoint or its show's inherited artwork."""
    match = re.fullmatch(rf"/library/metadata/([0-9]+)/{field}(?:/[0-9]+)?", item[field])
    if not match:
        return "", False
    key = match[1]
    if key == item["key"]:
        return item[field], False
    if item["kind"] == "season" and key == item["parent_key"]:
        return item[field], True
    return "", False


def classify(items, asset, sizes, cutoff, protected):
    field, ratio = ASSETS[asset]
    samples = []
    for i, item in enumerate(items):
        path, _ = selected(item, field)
        width, height = sizes.get(path, (0, 0))
        samples.append(dict(position=i, present=bool(item[field]), width=width, height=height))
    for sample in native("classify", json.dumps(samples).encode(), below=cutoff):
        item = items[sample.pop("position")]
        path, inherited = selected(item, field)
        key = item["parent_key"] if inherited else item["key"]
        identity = {k: v for k, v in item.items() if k not in {"thumb", "art"}}
        yield dict(**identity, **sample, asset=asset, expected=ratio, inherited=inherited,
                   protected=asset == "poster" and key in protected, filename=""), path


def label(row):
    title = row["title"]
    if row["kind"] == "season":
        title = f"{row['parent']} / {title}"
    if row["year"]:
        title += f" ({row['year']})"
    return title


def audit(source, protected, args):
    from PIL import Image

    Image.init()
    started = time.monotonic()
    if args.output:
        args.output.mkdir(mode=0o700)
    reader = Reader(source)
    items = inventory(reader, args.section or ["Movies", "TV Shows"])
    paths = dict.fromkeys(path for item in items for field, _ in ASSETS.values()
                          if (path := selected(item, field)[0]))
    with ThreadPoolExecutor(max_workers=4) as pool:
        sizes = dict(zip(paths, pool.map(reader.measure, paths)))
    scanned = time.monotonic() - started
    counts = Counter(item["kind"] for item in items)
    print(" ".join(f"{kind}={counts[kind]}" for kind in KINDS))
    thresholds = {"poster": args.poster_below, "backdrop": args.backdrop_below}
    rows = []
    previews = {}
    for asset, cutoff in thresholds.items():
        ranked = list(classify(items, asset, sizes, cutoff, protected))
        totals = Counter(row["status"] for row, _ in ranked)
        print(f"{asset} <{cutoff}px ({ASSETS[asset][1]}) " +
              " ".join(f"{state}={totals[state]}" for state in STATES))
        for row, path in ranked:
            rows.append(row)
            if row["status"] == "ok":
                continue
            if row["status"] == "low":
                if args.output and row["rank"] <= args.limit:
                    if path not in previews:
                        name = f"{asset}-{row['rank']:04d}.jpg"
                        previews[path] = name if reader.preview(path, args.output / name, sizes[path]) else ""
                    row["filename"] = previews[path]
                status = f"#{row['rank']} {row['width']}x{row['height']}"
            else:
                status = row["status"]
            flags = [flag for flag in ("inherited", "protected") if row[flag]]
            print(f"  {status}  {row['kind']} {label(row)}", *flags)
    report = dict(counts=counts, thresholds=thresholds, unique_sources=len(paths),
                  scan_seconds=round(scanned, 2), items=rows)
    if args.output:
        from .gallery import gallery

        (args.output / "index.html").write_text(gallery(report), encoding="utf-8")
        (args.output / "audit.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    print(f"Scan {scanned:.2f}s, total {time.monotonic() - started:.2f}s")
    return 0
