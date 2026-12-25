from __future__ import annotations

import http.client
import json
import mimetypes
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any

from .models import MediaItem

Requester = Callable[[str, str, bytes | None, str | None], bytes]


class PlexError(RuntimeError):
    pass


class PlexClient:
    response_limit: int | None = None

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        requester: Requester | None = None,
        timeout: float = 30,
        protected_poster_keys: frozenset[str] = frozenset(),
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.protected_poster_keys = protected_poster_keys
        self._requester = requester or self._request

    def inventory_pages(self) -> Iterator[bytes]:
        sections = self._json("/library/sections").get("MediaContainer", {}).get("Directory", [])
        for section in sections:
            if section.get("type") in {"movie", "show"}:
                path = f"/library/sections/{section['key']}/all?includeGuids=1"
                yield self._requester("GET", path, None, None)

    def inventory(self) -> list[MediaItem]:
        items: list[MediaItem] = []
        for page in self.inventory_pages():
            payload = json.loads(page)
            for raw in payload.get("MediaContainer", {}).get("Metadata", []):
                tmdb_id = self._tmdb_id(raw)
                if tmdb_id is None:
                    continue
                items.append(
                    MediaItem(
                        rating_key=str(raw["ratingKey"]),
                        media_type=str(raw["type"]),
                        title=str(raw["title"]),
                        year=int(raw["year"]) if raw.get("year") else None,
                        tmdb_id=tmdb_id,
                        added_at=int(raw.get("addedAt", 0)),
                        updated_at=int(raw.get("updatedAt", 0)),
                    )
                )
        return items

    def upload(self, item: MediaItem, kind: str, content: bytes) -> None:
        object_id = item.rating_key
        endpoint = "posters"
        if kind == "backdrop":
            endpoint = "arts"
        elif kind == "logo":
            endpoint = "clearLogos"
        elif kind.startswith("season:"):
            season_number = int(kind.partition(":")[2])
            object_id = self._season_id(item.rating_key, season_number)
        # Check the final target as well as the earlier selection policy. Season
        # lookups and unrecognized asset kinds can also reach the poster endpoint.
        if endpoint == "posters" and object_id in self.protected_poster_keys:
            raise PlexError(f"Refusing to replace protected poster for Plex item {object_id}")
        content_type = _image_type(content)
        self._requester(
            "POST",
            f"/library/metadata/{object_id}/{endpoint}",
            content,
            content_type,
        )

    def _season_id(self, show_id: str, season_number: int) -> str:
        payload = self._json(f"/library/metadata/{show_id}/children")
        for season in payload.get("MediaContainer", {}).get("Metadata", []):
            if int(season.get("index", -1)) == season_number:
                return str(season["ratingKey"])
        raise PlexError(f"Season {season_number} not found for Plex item {show_id}")

    def _json(self, path: str) -> dict[str, Any]:
        return json.loads(self._requester("GET", path, None, None))

    def _request(
        self,
        method: str,
        path: str,
        body: bytes | None,
        content_type: str | None,
    ) -> bytes:
        separator = "&" if "?" in path else "?"
        url = f"{self.base_url}{path}{separator}{urllib.parse.urlencode({'X-Plex-Token': self.token})}"
        headers = {"Accept": "application/json"}
        if content_type:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                if self.response_limit is None or method != "GET":
                    return response.read()
                expected = response.length
                data = response.read(self.response_limit + 1)
                if len(data) > self.response_limit:
                    raise PlexError("Plex response exceeds Blood limit. Use --engine python")
                if expected is not None and len(data) != expected:
                    raise PlexError("Truncated Plex response")
                return data
        except (http.client.HTTPException, urllib.error.URLError) as error:
            raise PlexError(f"Plex {method} {path} failed: {error}") from error

    @staticmethod
    def _tmdb_id(raw: dict[str, Any]) -> int | None:
        for guid in raw.get("Guid", []):
            value = str(guid.get("id", ""))
            if value.startswith("tmdb://"):
                return int(value.removeprefix("tmdb://"))
        return None


def _image_type(content: bytes) -> str:
    if content.startswith(b"\x89PNG"):
        return "image/png"
    if content.startswith(b"RIFF") and b"WEBP" in content[:16]:
        return "image/webp"
    return mimetypes.types_map.get(".jpg", "image/jpeg")
