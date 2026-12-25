from __future__ import annotations

import os
import plistlib
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CREATORS = (
    "Pejamas",
    "willtong93",
    "cundallini",
    "MiniZaki",
    "Tiederian",
    "EVERGREEN",
)


@dataclass(frozen=True, slots=True)
class Settings:
    plex_url: str
    plex_token: str
    creators: tuple[str, ...]
    state_path: Path
    log_path: Path
    protected_poster_keys: frozenset[str] = frozenset()


def load_settings(config_path: Path | None = None, state_path: Path | None = None) -> Settings:
    # An explicit path may carry approval rules. Never silently discard it.
    explicit = config_path is not None or "PLEX_ARTWORK_SYNC_CONFIG" in os.environ
    config_path = config_path or Path(
        os.environ.get(
            "PLEX_ARTWORK_SYNC_CONFIG",
            Path.home() / ".config/plex-artwork-sync/config.toml",
        )
    )
    raw: dict = {}
    if explicit or config_path.exists():
        with config_path.open("rb") as handle:
            raw = tomllib.load(handle)
    plex = raw.get("plex", {})
    protected = plex.get("protected_poster_keys", [])
    if not isinstance(protected, list) or any(
        not isinstance(key, str) or not key.isascii() or not key.isdigit()
        for key in protected
    ):
        raise ValueError('plex.protected_poster_keys must be an array of quoted numeric rating keys')
    mediux = raw.get("mediux", {})
    local_state = Path.home() / ".local/state/plex-artwork-sync"
    token = (
        os.environ.get("PLEX_TOKEN")
        or plex.get("token")
        or _macos_plex_token()
    )
    if not token:
        raise RuntimeError(
            "No Plex token found. Set PLEX_TOKEN or plex.token in the config file."
        )
    return Settings(
        plex_url=str(plex.get("url", "http://127.0.0.1:32400")),
        plex_token=str(token),
        protected_poster_keys=frozenset(protected),
        creators=tuple(mediux.get("creators", DEFAULT_CREATORS)),
        state_path=state_path or local_state / "state.sqlite",
        log_path=local_state / "plex-artwork-sync.log",
    )


def _macos_plex_token() -> str | None:
    path = Path.home() / "Library/Preferences/com.plexapp.plexmediaserver.plist"
    if not path.exists():
        return None
    try:
        with path.open("rb") as handle:
            value = plistlib.load(handle).get("PlexOnlineToken")
        return str(value) if value else None
    except (OSError, plistlib.InvalidFileException):
        return None
