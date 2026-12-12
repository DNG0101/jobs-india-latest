"""Operator settings, checkpoint integrity and provider admission across retries."""
import json
import re
import tempfile
import unittest
from contextlib import chdir, closing
from pathlib import Path

from src import checkpoint, scheduler
from src.config import load_config, validate
from src.errors import ConfigurationValidationError, StateCorruptionError
from src.extractor import project_response
from src.ledger import Ledger
from src.reverse_batch import ReverseBatch
from src.publisher import publish
from src.state import write_json
from src.validation import scheduler_state


class ReleaseGates(unittest.TestCase):
    def test_settings_guide_covers_all_config_sections(self):
        text = Path("docs/settings.md").read_text()
        for group, settings in load_config().items():
            if group == "schema_version":
                self.assertIn("`schema_version`", text)
                continue
            section = text.split("## " + group + "\n")[1].split("## ")[0]
            self.assertCountEqual(re.findall(r"^\| `([a-z_]+)` \|", section, re.M), settings.keys())

    def test_readme_examples_validate_and_extract(self):
        guide = Path("README.md").read_text()
        searches, jobs, mapping, prices = re.findall(r"```json\n(.*?)\n```", guide, re.S)
        from src.remotive import search_body
        self.assertEqual(len(search_body(json.loads(searches))["requests"]), 2)
        districts = re.search(r'`(\{"prices":.*?\})`', guide)[1]
        cfg = load_config("tests/fixtures/remotive-config.json")
        for raw, changes, key, expected in [
            (jobs, mapping, "job_title", ["Java Developer"]),
            (districts, prices, "district", ["Warangal", "Hyderabad"]),
        ]:
            for group, values in json.loads(changes).items():
                cfg[group].update(values)
            validate(cfg)
            with tempfile.TemporaryFile() as source, ReverseBatch() as batch:
                source.write(raw.encode())
                self.assertEqual(project_response(source, cfg, batch), 0)
                self.assertEqual([row[key] for _, row in batch], expected)

    def test_rolling_quota_in_next_automatic_eligibility(self):
        cfg = load_config("tests/fixtures/remotive-config.json")
        cfg["scraping"].update(enabled=True, interval_minutes=30)
        cfg["source"]["api_url"] = "https://remotive.com/api/remote-jobs"
        with tempfile.TemporaryDirectory() as temp, chdir(temp):
            state = scheduler.load()
        for stamp in (100, 1900, 3700, 5500):
            self.assertTrue(scheduler.decide(cfg, state, "normal", stamp, str(stamp)))
            scheduler.finish(cfg, state, True, stamp)
        self.assertEqual(state["next_eligible"], 86500)
        self.assertFalse(scheduler.decide(cfg, state, "normal", 86499, "early"))
        self.assertEqual(state["next_eligible"], 86500)
        self.assertTrue(scheduler.decide(cfg, state, "normal", 86500, "due"))

    def test_duplicate_explanation_only_describes_current_complete_run(self):
        cfg = load_config("tests/fixtures/remotive-config.json")
        source = dict(default_dataset="live", last_success=100, partial=False,
                      live={"records":[]}, saved={"records":[]})
        progress = dict(run_id="current", total=6, duplicates=6)
        runtime = dict(consecutive_failures=0, last_run="current", ingestion_progress={"live":progress})
        with tempfile.TemporaryDirectory() as tmp:
            for i, (run, partial, expected) in enumerate([
                ("current", False, 6), ("prior", False, None), ("current", True, None)
            ]):
                progress["run_id"] = run
                source["partial"] = partial
                out = Path(tmp, str(i))
                publish(destination=out, config=cfg, runtime=runtime, source=source, now=100)
                status = json.loads((out / "data/status.json").read_bytes())
                self.assertEqual(status.get("repeated_matches"), expected)
                self.assertNotIn("run_id", status)

    def test_corrupt_schedule_cannot_reopen_quota(self):
        with tempfile.TemporaryDirectory() as temp, chdir(temp):
            state = scheduler.load()
        for bad in ([80, 30], [1, 1], list(range(5))):
            with self.subTest(attempts=bad), self.assertRaises(StateCorruptionError):
                scheduler_state(dict(state, remotive_attempts=bad))

    def test_impossible_or_repeated_public_dates_rejected(self):
        with tempfile.TemporaryDirectory() as temp, chdir(temp):
            state = scheduler.load()
        for bad in (["2026-02-29"], ["2028-02-29"] * 2):
            with self.subTest(dates=bad), self.assertRaises(StateCorruptionError):
                scheduler_state(dict(state, published_dates=bad))

    def test_duplicate_metadata_key_cannot_override_reservation(self):
        with tempfile.TemporaryDirectory() as temp, chdir(temp):
            ledger = Ledger()
            with closing(ledger.sql):
                ledger.save()
            write_json(scheduler.PATH, scheduler.load())
            raw = scheduler.PATH.read_text()
            scheduler.PATH.write_text('{"outstanding_request":true,' + raw[1:])
            with self.assertRaises(StateCorruptionError):
                checkpoint.validate_metadata(Path("data"))

    def test_ledger_refuses_unknown_dataset_or_non_object_payload(self):
        with tempfile.TemporaryDirectory() as temp, chdir(temp):
            ledger = Ledger()
            with closing(ledger.sql) as db:
                ledger.accept("live", ("f"*64, None, None, None), {"title":"OK"}, 1, 1, True, set())
                for dataset, payload in [("lost", "{}"), ("live", "[]"), ("live", "{")]:
                    db.execute("UPDATE active SET dataset=?,fields=?", (dataset, payload))
                    with self.subTest(dataset=dataset, fields=payload), self.assertRaises(StateCorruptionError):
                        checkpoint.verify(db)

    def test_credential_or_multiline_columns_rejected_before_admission(self):
        for label in ("api-key", "authorization", "two\nlines", "line\u2028break"):
            cfg = load_config("tests/fixtures/remotive-config.json")
            cfg["extraction"]["fields"][label] = "title"
            with self.subTest(label=label), self.assertRaises(ConfigurationValidationError):
                validate(cfg)
