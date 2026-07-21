import json
import unittest

from plex_artwork_sync.mediux import MediuxClient
from plex_artwork_sync.models import MediaItem


def escaped_section(name: str, value: object) -> str:
    encoded = json.dumps(value, separators=(",", ":")).replace('"', r'\"')
    return rf'\"{name}\":{encoded}'


class MediuxBoundaryTests(unittest.TestCase):
    def test_ranked_sets_follow_creator_order_and_fill_assets_from_fallbacks(self) -> None:
        posters = {
            "title": "Movie",
            "movie_posters": [
                {
                    "id": "will-poster",
                    "modified_on": "2026-01-01T00:00:00",
                    "uploaded_by": {"username": "willtong93"},
                    "set_id": {"id": 2, "set_name": "Will"},
                },
                {
                    "id": "pejamas-poster",
                    "modified_on": "2025-01-01T00:00:00",
                    "uploaded_by": {"username": "Pejamas"},
                    "set_id": {"id": 1, "set_name": "Pejamas"},
                },
            ],
        }
        backdrops = {
            "title": "Movie",
            "movie_backdrops": [
                {
                    "id": "will-backdrop",
                    "modified_on": "2026-01-01T00:00:00",
                    "uploaded_by": {"username": "willtong93"},
                    "set_id": {"id": 2, "set_name": "Will"},
                }
            ],
        }
        page = ",".join(
            (
                escaped_section("moviePosters", posters),
                escaped_section("movieBackdrops", backdrops),
                escaped_section("movieAlbums", {}),
                escaped_section("movieLogos", []),
                escaped_section("children", []),
            )
        )
        client = MediuxClient(
            creators=("Pejamas", "willtong93"),
            page_fetcher=lambda media_type, tmdb_id: page,
            asset_fetcher=lambda asset_id: asset_id.encode(),
        )
        movie = MediaItem("10", "movie", "Movie", 2026, 123, 90, 100)

        sets = client.ranked_sets(movie)

        self.assertEqual([art.creator for art in sets], ["Pejamas", "willtong93"])
        self.assertEqual(sets[0].assets, {"poster": "pejamas-poster"})
        self.assertEqual(
            sets[1].assets,
            {"poster": "will-poster", "backdrop": "will-backdrop"},
        )


if __name__ == "__main__":
    unittest.main()
