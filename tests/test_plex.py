import json
import unittest

from plex_artwork_sync.models import MediaItem
from plex_artwork_sync.plex import PlexClient, PlexError


class PlexBoundaryTests(unittest.TestCase):
    def test_refuses_protected_poster_endpoints_including_resolved_seasons(self):
        calls = []

        def request(method, path, body, content_type):
            calls.append((method, path))
            return b'{"MediaContainer":{"Metadata":[{"index":1,"ratingKey":"40"}]}}'

        client = PlexClient("http://plex", "token", requester=request,
                            protected_poster_keys=frozenset({"10", "40"}))
        show = MediaItem("10", "show", "Example", 2026, 123, 90, 101)
        for kind in ("poster", "album", "other", "season:1"):
            with self.subTest(kind=kind), self.assertRaisesRegex(PlexError, "protected poster"):
                client.upload(show, kind, b"fake")
        client.upload(show, "logo", b"fake")
        self.assertEqual(calls, [("GET", "/library/metadata/10/children"),
                                 ("POST", "/library/metadata/10/clearLogos")])

    def test_inventory_combines_movie_and_show_libraries_and_requires_tmdb_ids(self) -> None:
        responses = {
            "/library/sections": {
                "MediaContainer": {
                    "Directory": [
                        {"key": "1", "type": "movie", "title": "Movies"},
                        {"key": "2", "type": "show", "title": "TV Shows"},
                    ]
                }
            },
            "/library/sections/1/all?includeGuids=1": {
                "MediaContainer": {
                    "Metadata": [
                        {
                            "ratingKey": "10",
                            "type": "movie",
                            "title": "Movie",
                            "year": 2026,
                            "addedAt": 90,
                            "updatedAt": 100,
                            "Guid": [{"id": "tmdb://123"}],
                        },
                        {
                            "ratingKey": "11",
                            "type": "movie",
                            "title": "Unmatched",
                            "addedAt": 90,
                            "updatedAt": 100,
                            "Guid": [{"id": "imdb://tt1"}],
                        },
                    ]
                }
            },
            "/library/sections/2/all?includeGuids=1": {
                "MediaContainer": {
                    "Metadata": [
                        {
                            "ratingKey": "20",
                            "type": "show",
                            "title": "Show",
                            "year": 2025,
                            "addedAt": 80,
                            "updatedAt": 101,
                            "Guid": [{"id": "tmdb://456"}],
                        }
                    ]
                }
            },
        }

        def request(method: str, path: str, body: bytes | None, content_type: str | None) -> bytes:
            self.assertEqual(method, "GET")
            return json.dumps(responses[path]).encode()

        inventory = PlexClient("http://plex", "token", requester=request).inventory()

        self.assertEqual(
            [(item.rating_key, item.media_type, item.tmdb_id) for item in inventory],
            [("10", "movie", 123), ("20", "show", 456)],
        )


if __name__ == "__main__":
    unittest.main()
