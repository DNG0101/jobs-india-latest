import unittest

from src import budget
from src.api_client import allow_request


class Limits(unittest.TestCase):
    def test_sensitive_fields_are_blocked_before_checkpoint(self):
        from unittest.mock import patch
        from src.validation import public_fields, RecordValidationError
        with patch.dict("os.environ",{"SOURCE_TOKEN":"private-source-value"}):
            for row in ({"info":[{"api_key":"secret"}]},{"title":"echo private-source-value"}):
                with self.assertRaises(RecordValidationError):
                    public_fields(row)

    def test_hard_limits(self):
        budget.check_outputs(1, 0, 1, 1)
        for args in [(budget.MAX_REPO_KIB, 0, 1, 1), (1, 0, budget.MAX_STATE+1, 1),
                     (1, 0, 1, budget.MAX_SITE+1), (1, budget.MAX_ARTIFACTS, 1, 1)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                budget.check_outputs(*args)

    def test_rolling_remotive_allowance(self):
        state = {}
        url = "https://remotive.com/api/remote-jobs"
        self.assertTrue(allow_request(state, url, 0))
        self.assertFalse(allow_request(state, url, 5))
        for t in (60, 120, 180):
            self.assertTrue(allow_request(state, url, t))
        self.assertFalse(allow_request(state, url, 86399))
        self.assertTrue(allow_request(state, url, 86400))
