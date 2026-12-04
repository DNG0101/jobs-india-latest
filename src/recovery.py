"""Offline recovery from the verified ledger; never load a saved response."""
import argparse
import os
import time
from pathlib import Path

from . import scheduler
from .checkpoint import checkpoint
from .errors import RecoveryError
from .main import main
from .state import write_json


def rebuild():
    if not Path("data/ledger.sqlite3").is_file():
        raise RecoveryError()
    main(live=False, check_saved=False)


def record(outcome, deploy):
    state = scheduler.load()
    result = "failed" if outcome != "success" else (
        "deployed" if deploy == "true" else "pending" if state["pending_publication"] else "up_to_date")
    state["last_recovery"] = {"run_id":os.environ["GITHUB_RUN_ID"], "at":int(time.time()), "result":result}
    write_json(scheduler.PATH,state)
    checkpoint()
    return result


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action", choices=["rebuild","record"])
    args=parser.parse_args()
    if args.action=="rebuild":
        rebuild()
    else:
        print("Recovery result:", record(os.environ["OUTCOME"],os.environ["DEPLOY"]))
