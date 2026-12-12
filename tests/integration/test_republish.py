import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.main import main


class Republish(unittest.TestCase):
    def test_offline_build_from_repository_layout(self):
        root = Path.cwd()
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            (tmp / "website").mkdir()
            (tmp / "build").mkdir()
            shutil.copy(root / "config.json",tmp / "config.json")
            (tmp / "build/direct-jobs.json").write_text("[]")
            try:
                os.chdir(tmp)
                with patch.dict(os.environ, {}, clear=True):
                    self.assertFalse(main(False))
                public = json.loads(Path("build/records.json").read_text())
                self.assertEqual(public["default_dataset"], "saved" if json.loads(Path("config.json").read_text())["source"]["adapter"]=="remotive" else "live")
                self.assertEqual(public["saved"]["records"], [])
                self.assertTrue(Path("data/state.json").is_file())
            finally:
                os.chdir(root)
