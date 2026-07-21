import json
import unittest

from plex_artwork_sync.plex import PlexClient


class PlexBoundaryTests(unittest.TestCase):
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
