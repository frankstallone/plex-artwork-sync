import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from plex_artwork_sync import build_blood
from plex_artwork_sync.cli import build_parser, main


class EngineTests(unittest.TestCase):
    def test_manifest_pins_match_build_preflight(self):
        experiment = Path(__file__).resolve().parents[1] / "experiment/kernel"
        for kernel in (build_blood.SOURCES, experiment):
            with self.subTest(kernel=kernel):
                manifest = (kernel / "package.blood").read_text()
                self.assertIn(f'toolchain: "{build_blood.BLOOD_VERSION}"', manifest)

    def test_build_rejects_other_compilers_before_entering_pinned_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "inventory.dylib"
            required = build_blood.BLOOD_VERSION
            for version in ("0.0.22", "0.0.23", required + "0", required + "-dev"):
                with (
                    self.subTest(version=version),
                    patch.object(build_blood, "library_path", return_value=target),
                    patch("subprocess.check_output", return_value=f"blood {version} (store vintage #1234)\n"),
                    patch("subprocess.run") as build,
                ):
                    with self.assertRaises(RuntimeError) as error:
                        build_blood.main()
                    self.assertIn(f"Install Blood {required}", str(error.exception))
                    build.assert_not_called()
                    self.assertEqual(list(target.parent.iterdir()), [])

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
