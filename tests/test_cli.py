import unittest

from plex_artwork_sync.cli import build_parser


class CliContractTests(unittest.TestCase):
    def test_sync_supports_dry_run_title_and_force(self) -> None:
        args = build_parser().parse_args(
            ["sync", "--dry-run", "--title", "The Mandalorian", "--force"]
        )

        self.assertEqual(args.command, "sync")
        self.assertTrue(args.dry_run)
        self.assertEqual(args.title, "The Mandalorian")
        self.assertTrue(args.force)

    def test_diff_and_runs_are_explicit_read_only_commands(self) -> None:
        self.assertEqual(build_parser().parse_args(["diff"]).command, "diff")
        self.assertEqual(build_parser().parse_args(["runs"]).command, "runs")


if __name__ == "__main__":
    unittest.main()
