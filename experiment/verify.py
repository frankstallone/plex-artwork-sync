"""Run the original public-contract suite with the native Ledger substituted."""
import unittest

from native import BloodLedger
from plex_artwork_sync import state

if __name__ == "__main__":
    state.Ledger = BloodLedger
    tests = unittest.defaultTestLoader.discover("tests")
    if not tests.countTestCases():
        raise SystemExit("No original tests found")
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    raise SystemExit(not result.wasSuccessful())
