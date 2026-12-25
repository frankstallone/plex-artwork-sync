import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from plex_artwork_sync.cli import build_parser, main


class EngineTests(unittest.TestCase):
    def test_default_and_explicit_engine(self):
        self.assertEqual(build_parser().parse_args(["diff"]).engine, "python")
        self.assertEqual(build_parser().parse_args(["--engine", "blood", "sync"]).engine, "blood")

    def test_missing_native_install_fails_before_opening_ledger(self):
        with tempfile.TemporaryDirectory() as home, patch.dict("os.environ", {
            "HOME": home, "PLEX_TOKEN": "synthetic"
        }, clear=True), patch("sys.prefix", home), redirect_stderr(StringIO()) as errors:
            state = Path(home) / "state.sqlite"
            status = main(["--state", str(state), "--engine", "blood", "diff"])
            self.assertEqual(status, 1)
            self.assertIn("--engine python", errors.getvalue())
            self.assertFalse(state.exists())
