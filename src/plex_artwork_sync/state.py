from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from .models import DiffEntry, DiffResult, MediaItem


class Ledger:
    """Persistent inventory snapshots plus an auditable run ledger."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self._migrate()

    def close(self) -> None:
        self.db.close()

    def _migrate(self) -> None:
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS inventory (
                rating_key TEXT PRIMARY KEY,
                media_type TEXT NOT NULL,
                title TEXT NOT NULL,
                year INTEGER,
                tmdb_id INTEGER NOT NULL,
                added_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                seen_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                dry_run INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS run_items (
                run_id INTEGER NOT NULL,
                rating_key TEXT NOT NULL,
                media_type TEXT NOT NULL,
                title TEXT NOT NULL,
                outcome TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                FOREIGN KEY(run_id) REFERENCES runs(id)
            );
            """
        )
        self.db.commit()

    def diff(self, items: Iterable[MediaItem]) -> DiffResult:
        if not self._has_baseline():
            return DiffResult(needs_baseline=True)
        prior = {
            row["rating_key"]: row
            for row in self.db.execute("SELECT * FROM inventory")
        }
        entries: list[DiffEntry] = []
        for item in items:
            row = prior.get(item.rating_key)
            if row is None:
                entries.append(DiffEntry("new", item))
            elif self._changed(row, item):
                entries.append(DiffEntry("changed", item))
        return DiffResult(needs_baseline=False, items=tuple(entries))

    def baseline(self, items: Iterable[MediaItem]) -> None:
        now = _now()
        with self.db:
            for item in items:
                self._upsert(item, now)
            self.db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('baseline_at', ?)",
                (now,),
            )

    def record_run(
        self,
        items: Iterable[MediaItem],
        outcomes: Mapping[str, str],
        details: Mapping[str, str] | None = None,
        *,
        dry_run: bool = False,
    ) -> int:
        details = details or {}
        now = _now()
        item_map = {item.rating_key: item for item in items}
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO runs(started_at, finished_at, dry_run) VALUES(?, ?, ?)",
                (now, now, int(dry_run)),
            )
            run_id = int(cursor.lastrowid)
            for key, outcome in outcomes.items():
                item = item_map[key]
                self.db.execute(
                    """INSERT INTO run_items(
                           run_id, rating_key, media_type, title, outcome, detail
                       ) VALUES(?, ?, ?, ?, ?, ?)""",
                    (
                        run_id,
                        key,
                        item.media_type,
                        item.display_name,
                        outcome,
                        details.get(key, ""),
                    ),
                )
                if outcome == "updated":
                    self._upsert(item, now)
        return run_id

    def recent_runs(self, limit: int = 10) -> list[sqlite3.Row]:
        return list(
            self.db.execute(
                """SELECT r.id, r.started_at, r.finished_at, r.dry_run,
                          COUNT(i.rating_key) AS item_count,
                          SUM(i.outcome = 'updated') AS updated_count,
                          SUM(i.outcome = 'unmatched') AS unmatched_count,
                          SUM(i.outcome = 'failed') AS failed_count,
                          SUM(i.outcome = 'protected') AS protected_count
                   FROM runs r
                   LEFT JOIN run_items i ON i.run_id = r.id
                   GROUP BY r.id
                   ORDER BY r.id DESC LIMIT ?""",
                (limit,),
            )
        )

    def snapshot_json(self, max_bytes: int) -> bytes | None:
        """Export the existing snapshot in native ABI column order, with no writes."""
        if not self._has_baseline():
            return None
        limit = sqlite3.SQLITE_LIMIT_LENGTH
        previous = self.db.getlimit(limit)
        try:
            self.db.setlimit(limit, min(max_bytes, previous))
            return self.db.execute("""
                SELECT CAST(json_group_array(json_array(
                    rating_key, media_type, title, year, tmdb_id, added_at, updated_at
                )) AS BLOB) FROM inventory
            """).fetchone()[0]
        except sqlite3.Error as exc:
            raise RuntimeError(
                "Unable to export inventory. Check schema, SQLite JSON support and "
                "snapshot size or use --engine python"
            ) from exc
        finally:
            self.db.setlimit(limit, previous)

    def _has_baseline(self) -> bool:
        return (
            self.db.execute("SELECT 1 FROM meta WHERE key='baseline_at'").fetchone()
            is not None
        )

    @staticmethod
    def _changed(row: sqlite3.Row, item: MediaItem) -> bool:
        return any(
            (
                row["media_type"] != item.media_type,
                row["title"] != item.title,
                row["year"] != item.year,
                row["tmdb_id"] != item.tmdb_id,
                row["added_at"] != item.added_at,
                row["updated_at"] != item.updated_at,
            )
        )

    def _upsert(self, item: MediaItem, seen_at: str) -> None:
        self.db.execute(
            """INSERT INTO inventory(
                   rating_key, media_type, title, year, tmdb_id,
                   added_at, updated_at, seen_at
               ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(rating_key) DO UPDATE SET
                   media_type=excluded.media_type,
                   title=excluded.title,
                   year=excluded.year,
                   tmdb_id=excluded.tmdb_id,
                   added_at=excluded.added_at,
                   updated_at=excluded.updated_at,
                   seen_at=excluded.seen_at""",
            (
                item.rating_key,
                item.media_type,
                item.title,
                item.year,
                item.tmdb_id,
                item.added_at,
                item.updated_at,
                seen_at,
            ),
        )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
