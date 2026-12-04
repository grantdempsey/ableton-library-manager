import faulthandler
import gc
from pathlib import Path
import sys
import unittest


class MainThreadTestResult(unittest.TextTestResult):
    def startTest(self, test):
        # Finished GUI fixtures must be collected before the next test starts workers.
        gc.collect()
        super().startTest(test)


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    faulthandler.dump_traceback_later(180, repeat=True)
    try:
        suite = unittest.defaultTestLoader.discover(str(root / "tests"))
        result = unittest.TextTestRunner(
            verbosity=2, resultclass=MainThreadTestResult,
        ).run(suite)
        return not result.wasSuccessful()
    finally:
        faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    raise SystemExit(main())
