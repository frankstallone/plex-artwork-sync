from __future__ import annotations

import argparse
import logging
import sys
import sqlite3
from functools import partial
from pathlib import Path

from .config import load_settings
from .mediux import MediuxClient
from .models import DiffResult
from .plex import PlexClient
from .state import Ledger
from .sync import SyncService

LOGGER = logging.getLogger("plex-artwork-sync")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plex-artwork-sync",
        description="Apply ranked MediUX artwork only to Plex items changed since the last run.",
    )
    parser.add_argument("--config", type=Path, help="Config TOML path")
    parser.add_argument("--state", type=Path, help="SQLite state path")
    parser.add_argument(
        "--engine", choices=("python", "blood"), default="python",
        help="Inventory parser and diff engine (default: python, blood requires local build)",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("baseline", help="Snapshot Plex without changing artwork")
    commands.add_parser("diff", help="Show new and changed Plex items")
    commands.add_parser("runs", help="Show recent sync runs")
    sync = commands.add_parser("sync", help="Apply artwork to the current diff")
    sync.add_argument("--dry-run", action="store_true", help="Plan without uploads or snapshot changes")
    sync.add_argument("--title", help="Target one exact Plex title")
    sync.add_argument("--force", action="store_true", help="Process --title even when it is unchanged")
    audit = commands.add_parser("poster-audit", help="Measure the selected movie posters with Blood")
    audit.add_argument("--section", default="Movies")
    audit.add_argument("--below", type=int, default=500)
    art = commands.add_parser("artwork-audit", allow_abbrev=False,
                              help="Check selected movie, show and season posters and backdrops")
    art.add_argument("--section", action="append", help="Exact library, repeatable (default: Movies and TV Shows)")
    art.add_argument("--poster-below", type=int, default=500, help="Poster width cutoff in pixels (default: 500)")
    art.add_argument("--backdrop-below", type=int, default=1280, help="Backdrop width cutoff in pixels (default: 1280)")
    art.add_argument("--output", type=Path, help="Fresh private directory for HTML, previews and full JSON")
    art.add_argument("--limit", type=int, default=24, help="Preview count per artwork type (default: 24)")
    draft = commands.add_parser("poster-draft", allow_abbrev=False, help="Preview a Blood poster plan or explicitly submit it")
    draft.add_argument("--section", default="Movies")
    draft.add_argument("--title", required=True)
    draft.add_argument("--year", type=int)
    draft.add_argument("--mode", choices=("reimagine", "restore"), default="reimagine")
    draft.add_argument("--model", choices=("seedream_v5_pro", "nano_banana_3"),
                       default="seedream_v5_pro", help="Default: Seedream 5.0 Pro")
    draft.add_argument("--resolution", default="2k")
    draft.add_argument("--thinking-level", choices=("high",),
                       help="Nano Banana 3 always uses high thinking")
    draft.add_argument("--brief", default="")
    draft.add_argument("--execute", action="store_true", help="Allow a paid job and any reference upload")
    draft.add_argument("--max-credits", help="Credit cap, decimal with up to six places")
    draft.add_argument("--output", type=Path, help="Fresh local draft directory")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "force", False) and not getattr(args, "title", None):
        parser.error("--force requires --title")
    if args.command == "artwork-audit":
        if not all(0 < n <= 2**31 - 1 for n in (args.limit, args.poster_below, args.backdrop_below)):
            parser.error("Specify positive 32-bit widths and preview limit")
        if args.section and len(set(args.section)) != len(args.section):
            parser.error("Specify each section once")
    if args.command == "poster-draft":
        if args.thinking_level and args.model != "nano_banana_3":
            parser.error("--thinking-level applies only to Nano Banana 3")
        if args.execute and (args.output is None or not args.max_credits):
            parser.error("--execute requires --output and --max-credits")
        if args.year is not None and args.year <= 0:
            parser.error("--year must be positive")
    try:
        if args.command in {"poster-draft", "poster-audit", "artwork-audit"}:
            from . import posters

            try:
                return posters.run(args, load_settings(args.config, args.state))
            except ModuleNotFoundError as exc:
                if exc.name != "PIL":
                    raise
                raise RuntimeError("Install the optional posters extra") from exc
        client = PlexClient
        if args.engine == "blood":
            from .blood import BloodPlex, load_library

            load_library()
            client = BloodPlex
        settings = load_settings(args.config, args.state)
        _configure_logging(settings.log_path)
        ledger = Ledger(settings.state_path)
        try:
            plex = client(settings.plex_url, settings.plex_token,
                          protected_poster_keys=settings.protected_poster_keys)
            scan = partial(plex.scan, ledger) if args.engine == "blood" else None
            if args.command == "baseline":
                inventory = plex.inventory()
                ledger.baseline(inventory)
                _emit(f"Baseline saved: {len(inventory)} Plex movies and shows")
                return 0
            if args.command == "diff":
                return _show_diff(scan(False).diff if scan else ledger.diff(plex.inventory()))
            if args.command == "runs":
                return _show_runs(ledger)
            artwork = MediuxClient(settings.creators)
            report = SyncService(
                plex, artwork, ledger, scan=scan, protected_poster_keys=settings.protected_poster_keys
            ).run(
                dry_run=args.dry_run,
                title=args.title,
                force=args.force,
            )
            return _show_report(report, args.dry_run)
        finally:
            ledger.close()
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
        _emit(f"Error: {error}", error=True)
        return 1


def _show_diff(diff: DiffResult) -> int:
    if diff.needs_baseline:
        _emit("No baseline yet. Run: plex-artwork-sync baseline")
        return 2
    if not diff.items:
        _emit("No Plex movie or TV changes since the last successful run.")
        return 0
    _emit(f"Changed since last successful run: {len(diff.items)}")
    for entry in diff.items:
        _emit(f"  {entry.kind:7} {entry.item.media_type:5} {entry.item.display_name}")
    return 0


def _show_runs(ledger: Ledger) -> int:
    rows = ledger.recent_runs()
    if not rows:
        _emit("No sync runs recorded yet.")
        return 0
    for row in rows:
        _emit(
            f"#{row['id']} {row['finished_at']} items={row['item_count']} "
            f"updated={row['updated_count'] or 0} unmatched={row['unmatched_count'] or 0} "
            f"failed={row['failed_count'] or 0}"
            + (f" protected={row['protected_count']}" if row["protected_count"] else "")
        )
    return 0


def _show_report(report, dry_run: bool) -> int:
    if report.baselined:
        prefix = "Would establish" if dry_run else "Established"
        _emit(f"{prefix} initial baseline: {report.baselined} Plex movies and shows")
        return 0
    if dry_run:
        _emit(f"Dry run: {len(report.planned)} matched, {len(report.unchanged)} unmatched")
        for title in report.planned:
            _emit(f"  would update {title}")
    else:
        _emit(f"Updated: {len(report.updated)}; unmatched: {len(report.unchanged)}; failed: {len(report.failed)}")
        for title in report.updated:
            _emit(f"  updated {title}")
    for title in report.protected:
        _emit(f"  protected poster {title}")
    for title in report.unchanged:
        _emit(f"  unmatched {title}")
    for error in report.failed:
        _emit(f"  failed {error}", error=True)
    return 1 if report.failed else 0


def _configure_logging(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    LOGGER.setLevel(logging.INFO)
    LOGGER.handlers.clear()
    LOGGER.addHandler(handler)


def _emit(message: str, *, error: bool = False) -> None:
    print(message, file=sys.stderr if error else sys.stdout)
    if LOGGER.handlers:
        (LOGGER.error if error else LOGGER.info)(message)


if __name__ == "__main__":
    raise SystemExit(main())
