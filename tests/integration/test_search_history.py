import unittest
from unittest.mock import patch
from src.saved_jobs import replace_mode, direct_job
from src.errors import ExtractionError


class SearchHistory(unittest.TestCase):
    def test_legacy_flags_are_read_only_in_global_environment(self):
        with patch("src.saved_jobs.git",return_value='env:\n  previous_clear: "false" # append\njobs:\n  previous_clear: true'):
            self.assertFalse(replace_mode("old"))

    def test_legacy_timer_without_flag_preserves_original_default(self):
        with patch("src.saved_jobs.git",return_value='env:\n  WORKING: "on"'):
            self.assertTrue(replace_mode("old"))

    def test_ambiguous_history_stops_destructive_replacement(self):
        with patch("src.saved_jobs.git",return_value="env:\n  previous_clear: off"):
            with self.assertRaises(ExtractionError):
                replace_mode("old")

    def test_discovery_inside_formatted_fields(self):
        fields=dict(title="Analyst",company_name="Example",locations="India",skills="SQL",
                    seniority="junior",job_type="contract",url="https://example.org/1",
                    discovered_on="2026-12-10 10:08:07")
        self.assertEqual(direct_job(dict(is_blurred=True,_formatted=fields))["discovered_on"],fields["discovered_on"])
        self.assertIsNone(direct_job(dict(is_blurred=False,_formatted=fields)))

    def test_only_boolean_true_and_formatted_employer_url_qualify(self):
        from src.saved_jobs import matching_jobs
        fields=dict(title="Engineer",company_name="Example",locations="India",skills="SQL",
                    seniority="senior",job_type="full-time",url="https://jobs.example.org/apply?job=12")
        hit=dict(is_blurred=True,discovered_on="2026-12-12 09:00:00",_formatted=fields,
                 url="https://remotive.com/other",remotive_com_url="https://remotive.com/job")
        hits=[dict(hit,is_blurred=False),dict(hit,is_blurred="true"),
              dict(hit,_formatted=dict(fields,url="https://www.remotive.com/job")),hit]
        jobs=list(matching_jobs({"result":{"results":[{"hits":hits}]}}))
        self.assertEqual([r["url"] for r in jobs],[fields["url"]])

    def test_empty_direct_view_keeps_public_jobs_separate(self):
        import json
        import tempfile
        from pathlib import Path
        from src.config import load_config
        from src.publisher import publish
        cfg=load_config("tests/fixtures/remotive-config.json")
        row=dict(date="1970-01-01",serial_number=1,first_scraped_at=1,expires_at=172801,
                 fields={"title":"Feed only","url":"https://remotive.com/job"})
        source=dict(default_dataset="live",last_success=1,partial=False,
                    saved={"records":[]},live={"records":[row]})
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"site"
            publish(destination=out,config=cfg,source=source,runtime={"consecutive_failures":0},now=10)
            self.assertEqual(json.loads((out/"data/public_config.json").read_text())["default_dataset"],"saved")
            self.assertEqual(json.loads((out/"direct-jobs.json").read_text()),[])
            self.assertEqual(len(json.loads((out/"jobs.json").read_text())),1)
