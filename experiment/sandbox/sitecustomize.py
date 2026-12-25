"""Only loaded for the synthetic CLI subprocess. Fail closed on setup errors."""
import atexit
import os
import sys

try:
    port = int(os.environ["FIXTURE_PORT"])

    def loopback(event, args):
        if event == "socket.connect" and args[1] != ("127.0.0.1", port):
            raise RuntimeError("Only fixture HTTP is allowed")
        if event == "socket.getaddrinfo" and args[0] != "127.0.0.1":
            raise RuntimeError("External name resolution blocked")

    sys.addaudithook(loopback)
    import resource
    from pathlib import Path
    from plex_artwork_sync import mediux

    if Path(mediux.__file__).resolve().parents[1] != Path(os.environ["FIXTURE_SRC"]):
        raise RuntimeError("Wrong checkout")
    engine = os.environ["PLEX_ARTWORK_EXPERIMENT"]
    if engine in {"blood", "combined"}:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from plex_artwork_sync import state
        if engine == "combined":
            from plex_artwork_sync import plex
            from combined import RawPlex, StrictLedger
            plex.PlexClient = RawPlex
            state.Ledger = StrictLedger
        else:
            from native import BloodLedger
            state.Ledger = BloodLedger

    mediux.MediuxClient.WEB_URL = f"http://127.0.0.1:{port}"

    @atexit.register
    def save_peak():
        Path("rss").write_text(str(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))

    if os.environ.get("PROFILE"):
        import cProfile
        import pstats

        profile = cProfile.Profile()

        @atexit.register
        def save_profile():
            profile.disable()
            with open("profile", "w") as output:
                pstats.Stats(profile, stream=output).strip_dirs().sort_stats("cumulative").print_stats(50)

        profile.enable()
except BaseException as exc:
    print(exc, file=sys.stderr)
    os._exit(70)
