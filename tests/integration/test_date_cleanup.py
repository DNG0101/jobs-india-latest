import json
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from src.config import load_config
from src.ledger import Ledger
from src.main import main
from src.publisher import publish
from src.state import TTL, write_json


class DateCleanup(unittest.TestCase):
    def test_final_expiry_removes_only_the_empty_partition(self):
        frontend = Path("frontend").resolve()
        cfg = load_config("tests/fixtures/remotive-config.json")
        cfg["scraping"]["enabled"] = False
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            write_json("config.json", cfg)
            ledger = Ledger()
            try:
                for uid, first in enumerate((0, 60, 86400)):
                    ledger.accept("live", (str(uid), None, None, None),
                                  {"title": str(uid)}, first, first, True, set())
                ledger.save()
            finally:
                ledger.sql.close()

            for instant, count in ((TTL - 1, 2), (TTL, 1), (TTL + 60, 0)):
                with self.subTest(instant=instant), patch("src.main.time.time", return_value=instant):
                    main(False)
                    out = Path(str(instant))
                    publish(frontend, destination=out)
                    data = out / "data"
                    index = json.loads((data / "dates.json").read_text())
                    previous = data / "1970-01-01.json"
                    self.assertEqual(previous.exists(), bool(count))
                    self.assertEqual("1970-01-01" in index["dates"], bool(count))
                    self.assertEqual("1970-01-01" in index["hashes"], bool(count))
                    if count:
                        self.assertEqual(len(json.loads(previous.read_text())["records"]), count)
                    self.assertIn("1970-01-02", index["dates"])
                    self.assertTrue((data / "1970-01-02.json").is_file())
