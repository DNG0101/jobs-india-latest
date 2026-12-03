import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import platform_run as app

ZONE = ZoneInfo("Asia/Kolkata")
SPEC = {"records_path": "data.rows", "count_path": "count", "fields":
        {"title": "place.name", "rate": "rate"}, "identity": ["title"]}


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.state = {"records": {}, "seen": {}, "counters": {}}

    def batch(self, names):
        return app.extract({"count": len(names), "data": {"rows":
            [{"place": {"name": n}, "rate": i} for i, n in enumerate(names)]}}, SPEC)

    def test_generic_reverse_dedup_expiry(self):
        now = 1700000000
        app.ingest(self.state, self.batch(["A", "B", "B"]), now, ZONE)
        self.assertEqual([(r["fields"]["title"], r["serial"]) for r in self.state["records"].values()],
                         [("B", 1), ("A", 2)])
        app.ingest(self.state, self.batch(["C","A"]), now+60, ZONE)
        app.ingest(self.state, self.batch(["A"]), now+app.TTL, ZONE)
        r, = self.state["records"].values()
        self.assertEqual((r["fields"]["title"], r["expires"]), ("C",now+60+app.TTL))
        app.ingest(self.state, [], now+60+app.TTL, ZONE)
        self.assertEqual(self.state["records"], {})

    def test_rollover_and_replace(self):
        # 18:29:59 UTC is one second before midnight in India.
        t = 18*3600+29*60+59
        app.ingest(self.state, self.batch(["A"]), t, ZONE)
        app.ingest(self.state, self.batch(["B"]), t+1, ZONE, True)
        r, = self.state["records"].values()
        self.assertEqual((r["day"], r["serial"]), ("1970-01-02", 1))
        app.ingest(self.state, self.batch(["A"]), t+2, ZONE)
        self.assertEqual(len(self.state["records"]), 2)

    def test_corrupt_count_and_missing_identity(self):
        with self.assertRaises(ValueError): app.extract({"count":2,"data":{"rows":[]}}, SPEC)
        with self.assertRaises(ValueError): app.project([{"rate":1}], SPEC)

    def test_one_request_even_on_denial(self):
        with patch.object(app,"build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError("https://example.org",403,"Denied",{},None)
            with self.assertRaises(HTTPError): app.download("https://example.org/jobs")
            self.assertEqual(opener.return_value.open.call_count, 1)
        self.assertIsNone(app.SingleRequest().redirect_request(None,None,302,"",{},"https://example.org"))

    def test_snapshot_migration(self):
        row = ("id", {"url":"https://example.org/job"})
        app.ingest(self.state, [row], 200000, ZONE, timestamps={row[1]["url"]:1})
        self.assertFalse(self.state["records"])
        self.assertEqual(self.state["seen"]["id"][0], 1)
