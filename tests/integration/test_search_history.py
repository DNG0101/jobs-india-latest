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
