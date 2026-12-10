"""Run known workflow entry points with sanitized terminal diagnostics."""
import runpy
import sys

from .errors import (CheckpointError, ConfigurationError, PersistenceError, PublicationError,
                     RecoveryError, ResourceLimitError, classify, report)


def cli():
    stages = {"health": CheckpointError, "summary": PersistenceError, "checkpoint": CheckpointError, "scheduler": PersistenceError,
              "main": PersistenceError, "watchdog": ResourceLimitError,
              "deployment": PublicationError, "budget": ResourceLimitError, "publisher": PublicationError,
              "recovery": RecoveryError, "validate": ConfigurationError}
    stage = sys.argv.pop(1)
    try:
        if stage == "validate":
            from .config import load_config
            load_config()
        else:
            runpy.run_module("src." + stage, run_name="__main__")
    except Exception as exc:
        report(classify(exc, stages[stage]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli())
