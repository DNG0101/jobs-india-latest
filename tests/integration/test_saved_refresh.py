import json
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from src.config import load_config
from src.main import main
from src.state import write_json


class SavedRefresh(unittest.TestCase):
    def test_new_revision_imports_once_between_api_attempts(self):
        config = load_config("tests/fixtures/remotive-config.json")
        config["scraping"]["enabled"] = True
        row = dict(title="Engineer", company_name="Acme", locations="India", skills=[],
                   seniority="senior", job_type="full-time", discovered_on="2026-12-04 00:00:00",
                   url="https://example.org/jobs/1")
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            write_json("config.json", config)
            with patch("src.main.git", return_value="revision"), \
                 patch("src.main.read_saved_batch", return_value=([row], {})) as read, \
                 patch("src.main.fetch_configured") as fetch:
                main(False, check_saved=True)
                main(False, check_saved=True)
                read.assert_called_once()
                fetch.assert_not_called()
            output = json.loads(Path("build/records.json").read_text())
            self.assertEqual(output["saved"]["records"][0]["fields"]["title"], "Engineer")
