"""Run the integration suite and save machine-readable, actually observed results."""
import json
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = []

    def startTest(self, test):
        self.started = time.monotonic()
        super().startTest(test)

    def addSuccess(self, test):
        self.records.append({"test": test.id(), "result": "PASS", "seconds": round(time.monotonic()-self.started, 3)})
        super().addSuccess(test)

    def addFailure(self, test, err):
        self.records.append({"test": test.id(), "result": "FAIL", "detail": self._exc_info_to_string(err, test)})
        super().addFailure(test, err)

    def addError(self, test, err):
        self.records.append({"test": test.id(), "result": "ERROR", "detail": self._exc_info_to_string(err, test)})
        super().addError(test, err)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_*.py", top_level_dir=str(ROOT))
    result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(suite)
    from datetime import datetime, timezone
    evidence = {"executed_at": datetime.now(timezone.utc).isoformat(), "tests_run": result.testsRun,
                "successful": result.wasSuccessful(), "results": result.records}
    (ROOT / "artifacts").mkdir(exist_ok=True)
    (ROOT / "artifacts" / "integration-results.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    sys.exit(0 if result.wasSuccessful() else 1)
