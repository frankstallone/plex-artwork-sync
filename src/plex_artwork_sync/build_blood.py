"""Compile the installed package's pinned native sources into this venv only."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .blood import SOURCES, library_path, open_library

BLOOD_VERSION = "0.0.24"


def main() -> None:
    target = library_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        root = Path(tmp)
        # Check the installed compiler before entering the pinned package.
        version = subprocess.check_output(["blood", "--version"], cwd=root, text=True)
        if version.split()[:2] != ["blood", BLOOD_VERSION]:
            raise RuntimeError(f"Install Blood {BLOOD_VERSION} first")
        for source in SOURCES.glob("?*.blood"):
            shutil.copyfile(source, root / source.name)
        for action in ("test", "check", "lint"):
            subprocess.run(["blood", action], cwd=root, check=True)
        output = root / "inventory.dylib"
        subprocess.run(["blood", "build", "plex_inventory", "--emit", "cdylib",
                        "-o", str(output)], cwd=root, check=True)
        open_library(output)
        poster = root / "posters"
        subprocess.run(["blood", "build", "plex_inventory.main", "-o", str(poster)],
                       cwd=root, check=True)
        os.replace(poster, target.with_suffix(".posters"))
        os.replace(output, target)
    print(f"Installed {target}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc)) from exc
