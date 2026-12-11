"""Run discovered tests and publish measured totals in the GitHub Actions summary."""
import os
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


class Results(unittest.TextTestResult):
    successes=0

    def addSuccess(self,test):
        super().addSuccess(test)
        self.successes+=1


if __name__=="__main__":
    suite=unittest.defaultTestLoader.discover(str(ROOT/"tests"))
    result=unittest.TextTestRunner(verbosity=2,buffer=True,resultclass=Results).run(suite)
    failures=len(result.failures)+len(result.errors)+len(result.unexpectedSuccesses)
    message=(f"Python tests executed {result.testsRun} · Passed {result.successes} · "
             f"Failed or errored {failures} · Skipped {len(result.skipped)}")
    print(message)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as summary:
            print(message,file=summary)
    sys.exit(0 if result.wasSuccessful() else 1)
