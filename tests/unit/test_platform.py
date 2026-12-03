import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

from src import api_client, extractor, state

ZONE = ZoneInfo("Asia/Kolkata")
SPEC = {"records_path": "data.rows", "count_path": "count", "fields":
        {"title": "place.name", "rate": "rate"}, "identity": ["title"]}


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.state = {"records": {}, "seen": {}, "counters": {}}

    def batch(self, names):
        return extractor.extract({"count": len(names), "data": {"rows":
            [{"place": {"name": n}, "rate": i} for i, n in enumerate(names)]}}, SPEC)

    def test_generic_reverse_dedup_expiry(self):
        now = 1700000000
        state.ingest(self.state, self.batch(["A", "B", "B"]), now, ZONE)
        self.assertEqual([(r["fields"]["title"], r["serial"]) for r in self.state["records"].values()],
                         [("B", 1), ("A", 2)])
        state.ingest(self.state, self.batch(["C","A"]), now+60, ZONE)
        state.ingest(self.state, self.batch(["A"]), now+state.TTL, ZONE)
        r, = self.state["records"].values()
        self.assertEqual((r["fields"]["title"], r["expires"]), ("C",now+60+state.TTL))
        state.ingest(self.state, [], now+60+state.TTL, ZONE)
        self.assertEqual(self.state["records"], {})

    def test_rollover_and_replace(self):
        # 18:29:59 UTC is one second before midnight in India.
        t = 18*3600+29*60+59
        state.ingest(self.state, self.batch(["A"]), t, ZONE)
        state.ingest(self.state, self.batch(["B"]), t+1, ZONE, True)
        r, = self.state["records"].values()
        self.assertEqual((r["day"], r["serial"]), ("1970-01-02", 1))
        state.ingest(self.state, self.batch(["A"]), t+2, ZONE)
        self.assertEqual(len(self.state["records"]), 2)

    def test_corrupt_count_and_missing_identity(self):
        with self.assertRaises(ValueError): extractor.extract({"count":2,"data":{"rows":[]}}, SPEC)
        with self.assertRaises(ValueError): extractor.project([{"rate":1}], SPEC)

    def test_one_request_even_on_denial(self):
        with patch.object(api_client,"build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError("https://example.org",403,"Denied",{},None)
            with self.assertRaises(HTTPError): api_client.download("https://example.org/jobs")
            self.assertEqual(opener.return_value.open.call_count, 1)
        self.assertIsNone(api_client.SingleRequest().redirect_request(None,None,302,"",{},"https://example.org"))

    def test_snapshot_migration(self):
        row = ("id", {"url":"https://example.org/job"})
        state.ingest(self.state, [row], 200000, ZONE, timestamps={row[1]["url"]:1})
        self.assertFalse(self.state["records"])
        self.assertEqual(self.state["seen"]["id"][0], 1)
