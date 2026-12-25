"""Only route synthetic services and record peak RSS in installed-CLI tests."""
import atexit
import os
import resource
import sys
from pathlib import Path

try:
    port = int(os.environ["FIXTURE_PORT"])

    def guard(event, args):
        if event == "socket.connect" and args[1] != ("127.0.0.1", port):
            raise RuntimeError("Non-fixture connection refused")
        if event == "socket.getaddrinfo" and args[0] != "127.0.0.1":
            raise RuntimeError("External DNS refused")

    sys.addaudithook(guard)
    from plex_artwork_sync import mediux

    if not Path(mediux.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("Expected installed consumer package")
    mediux.MediuxClient.WEB_URL = f"http://127.0.0.1:{port}"
    mediux.MediuxClient.ASSET_URL = mediux.MediuxClient.WEB_URL + "/assets"

    @atexit.register
    def save_peak():
        Path("rss").write_text(str(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))
except BaseException as exc:
    print(exc, file=sys.stderr)
    os._exit(70)
