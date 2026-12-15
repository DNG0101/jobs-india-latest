import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path

from src import checkpoint, scheduler
from src.ledger import Ledger
from src.state import write_json


class RemoteCheckpoint(unittest.TestCase):
    def test_lost_acknowledgement_checks_remote_before_repeating_push(self):
        from unittest.mock import patch
        with patch("src.checkpoint.git_once",side_effect=[TimeoutError(),"abc refs/heads/scraper-state","abc"]) as call:
            self.assertEqual(checkpoint.git("push","origin","HEAD:refs/heads/scraper-state"),"abc")
            self.assertEqual([c.args[0] for c in call.call_args_list],["push","ls-remote","rev-parse"])

    def test_restore_and_stale_writer(self):
        def git(*args):
            subprocess.run(["git", *args],check=True,capture_output=True)

        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            git("init","--bare","--initial-branch=scraper-state","remote.git")
            git("clone","remote.git",".runtime-state")
            ledger=Ledger()
            ledger.accept("live",("a"*64,None,None,None),{"title":"sample"},100,100,True,set())
            ledger.save()
            ledger.sql.close()
            state=scheduler.load()
            write_json("data/scheduler.json",dict(state,pending_publication=True,processed=1))
            shutil.copytree("data",".runtime-state/data")
            git("-C",".runtime-state","add","data")
            Path(".runtime-state/.gitignore").write_text("/data/\n")
            git("-C",".runtime-state","add",".gitignore")
            git("-C",".runtime-state","-c","user.name=test","-c","user.email=test@example.org","commit","-m","seed")
            git("-C",".runtime-state","push","-u","origin","scraper-state")
            git("clone","remote.git","stale")
            from unittest.mock import patch
            with patch("src.checkpoint.shutil.copyfile", wraps=shutil.copyfile) as copies:
                checkpoint.checkpoint()
                copies.assert_not_called()
            write_json("data/scheduler.json",dict(state,pending_publication=False,processed=1))
            checkpoint.checkpoint()
            shutil.rmtree("data")
            shutil.rmtree(".runtime-state")
            git("clone","remote.git",".runtime-state")
            scheduler_path=Path(".runtime-state/data/scheduler.json")
            original=scheduler_path.read_bytes()
            scheduler_path.write_bytes(original+b" ")
            from src.errors import StateCorruptionError
            with self.assertRaises(StateCorruptionError):
                checkpoint.restore()
            scheduler_path.write_bytes(original)
            checkpoint.restore()
            self.assertFalse(json.loads(Path("data/scheduler.json").read_text())["pending_publication"])
            ledger=Ledger()
            self.assertEqual([r["serial"] for r in ledger.rows("live")],[1])
            ledger.sql.close()
            shutil.rmtree(".runtime-state")
            Path("stale").rename(".runtime-state")
            write_json("data/scheduler.json",dict(state,pending_publication=True,processed=2))
            from src.errors import ConcurrencyError
            with self.assertRaises(ConcurrencyError):
                checkpoint.checkpoint()
