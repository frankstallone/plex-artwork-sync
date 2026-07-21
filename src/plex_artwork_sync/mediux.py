from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from .models import ArtworkSet, MediaItem

PageFetcher = Callable[[str, int], str]
AssetFetcher = Callable[[str], bytes]


class MediuxError(RuntimeError):
    pass


class MediuxClient:
    WEB_URL = "https://mediux.pro"
    ASSET_URL = "https://api.mediux.pro/assets"

    def __init__(
        self,
        creators: tuple[str, ...],
        *,
        page_fetcher: PageFetcher | None = None,
        asset_fetcher: AssetFetcher | None = None,
        timeout: float = 60,
    ) -> None:
        self.creators = creators
        self.timeout = timeout
        self._page_fetcher = page_fetcher or self._fetch_page
        self._asset_fetcher = asset_fetcher or self._fetch_asset

    def ranked_sets(self, item: MediaItem) -> list[ArtworkSet]:
        page = self._page_fetcher(item.media_type, item.tmdb_id)
        raw_sets = (
            self._movie_sets(page, item.tmdb_id)
            if item.media_type == "movie"
            else self._show_sets(page, item.tmdb_id)
        )
        ranked: list[ArtworkSet] = []
        for creator in self.creators:
            creator_sets = [value for value in raw_sets.values() if value["creator"] == creator]
            creator_sets.sort(
                key=lambda value: (value["updated_at"], value["set_id"]), reverse=True
            )
            ranked.extend(
                ArtworkSet(
                    creator=value["creator"],
                    assets=dict(value["assets"]),
                    set_id=value["set_id"],
                    title=value["title"],
                )
                for value in creator_sets
            )
        return ranked

    def download(self, asset_id: str) -> bytes:
        return self._asset_fetcher(asset_id)

    def _movie_sets(self, page: str, tmdb_id: int) -> dict[int, dict[str, Any]]:
        posters = self._section(page, "moviePosters", "movieBackdrops") or {}
        backdrops = self._section(page, "movieBackdrops", "movieAlbums") or {}
        albums = self._section(page, "movieAlbums", "movieLogos") or {}
        logos = self._section(page, "movieLogos", "children") or []
        sets: dict[int, dict[str, Any]] = {}
        title = posters.get("title") or backdrops.get("title") or f"Movie {tmdb_id}"
        self._add_assets(sets, posters.get("movie_posters", []), "poster", title)
        self._add_assets(sets, backdrops.get("movie_backdrops", []), "backdrop", title)
        self._add_assets(sets, albums.get("movie_osts", []), "album", title)
        self._add_assets(sets, logos, "logo", title)
        return sets

    def _show_sets(self, page: str, tmdb_id: int) -> dict[int, dict[str, Any]]:
        posters = self._section(page, "showPosters", "showBackdrops") or {}
        backdrops = self._section(page, "showBackdrops", "showAlbums") or {}
        logos = self._section(page, "showLogos", "children") or []
        sets: dict[int, dict[str, Any]] = {}
        title = posters.get("name") or backdrops.get("name") or f"Show {tmdb_id}"
        self._add_assets(sets, posters.get("show_posters", []), "poster", title)
        for season in posters.get("seasons", []):
            number = season.get("season_number")
            if number is None:
                continue
            self._add_assets(
                sets,
                season.get("season_posters", []),
                f"season:{number}",
                title,
            )
        self._add_assets(sets, backdrops.get("show_backdrops", []), "backdrop", title)
        self._add_assets(sets, logos, "logo", title)
        return sets

    @staticmethod
    def _add_assets(
        sets: dict[int, dict[str, Any]],
        assets: list[dict[str, Any]],
        kind: str,
        fallback_title: str,
    ) -> None:
        for asset in assets:
            creator = (asset.get("uploaded_by") or {}).get("username")
            set_info = asset.get("set_id") or {}
            raw_id = set_info.get("id")
            if not creator or raw_id is None or not str(raw_id).isdigit():
                continue
            set_id = int(raw_id)
            value = sets.setdefault(
                set_id,
                {
                    "set_id": set_id,
                    "creator": creator,
                    "title": set_info.get("set_name") or fallback_title,
                    "updated_at": asset.get("modified_on") or "",
                    "assets": {},
                },
            )
            value["assets"].setdefault(kind, str(asset["id"]))
            value["updated_at"] = max(
                str(value["updated_at"]), str(asset.get("modified_on") or "")
            )

    @staticmethod
    def _section(page: str, start_key: str, end_key: str) -> Any | None:
        pattern = re.compile(
            rf'\\"{re.escape(start_key)}\\":(.*?),\\"{re.escape(end_key)}\\":',
            re.S,
        )
        match = pattern.search(page)
        if not match:
            return None
        decoded = match.group(1).encode().decode("unicode_escape")
        return json.loads(decoded)

    def _fetch_page(self, media_type: str, tmdb_id: int) -> str:
        path = "movies" if media_type == "movie" else "shows"
        return self._get(f"{self.WEB_URL}/{path}/{tmdb_id}").decode()

    def _fetch_asset(self, asset_id: str) -> bytes:
        return self._get(f"{self.ASSET_URL}/{asset_id}")

    def _get(self, url: str) -> bytes:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "plex-artwork-sync/0.1 (+https://github.com/)"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.URLError as error:
            raise MediuxError(f"Unable to fetch {url}: {error}") from error
