import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from integrations.snapshot import records
from src.config import load_config
from src.publisher import publish


class ConsumerContract(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/"public"
        cfg=load_config("tests/fixtures/remotive-config.json")
        self.day="1970-01-01"
        self.now=datetime.fromtimestamp(100,timezone.utc)
        row=dict(date=self.day,serial_number=2,first_scraped_at=10,expires_at=172810,
                 fields={"title":"తెలుగు","private":"never export"})
        src=dict(saved={"records":[]},live={"records":[row]},default_dataset="live",partial=False,last_success=None)
        publish(destination=self.root,source=src,now=100,config=cfg,runtime={"consecutive_failures":0})

    def test_consumer_only_sees_approved_fields(self):
        with patch("socket.socket",side_effect=AssertionError):
            row,=records(self.root,self.day,now=self.now)
        self.assertEqual(row["fields"],{"title":"తెలుగు"})
        self.assertEqual(row["serial_number"],2)

    def test_dataset_isolation(self):
        self.assertEqual(records(self.root,self.day,"saved",now=self.now),[])

    def test_expired_snapshot_filters_at_read_time(self):
        self.assertEqual(records(self.root,self.day,now=datetime.fromtimestamp(172810,timezone.utc)),[])

    def test_absent_day_returns_empty(self):
        self.assertEqual(records(self.root,"1970-01-02",now=self.now),[])

    def test_modified_partition_fails_before_returning_rows(self):
        (self.root/"data"/(self.day+".json")).write_text("{}")
        with self.assertRaises(ValueError):
            records(self.root,self.day,now=self.now)

    def test_linked_config_is_rejected(self):
        path=self.root/"data/public_config.json"
        original=path.rename(path.with_suffix(".backup"))
        path.symlink_to(original)
        with self.assertRaises(ValueError):
            records(self.root,self.day,now=self.now)

    def test_date_traversal_is_rejected(self):
        with self.assertRaises(ValueError):
            records(self.root,"../scheduler",now=self.now)

    def test_requires_timezone_aware_cutoff(self):
        with self.assertRaises(ValueError):
            records(self.root,self.day,now=datetime(1970,1,1))

    def test_unrecognized_manifest_version(self):
        path=self.root/"data/dates.json"
        index=json.loads(path.read_bytes())
        index["schema_version"]=2
        path.write_text(json.dumps(index))
        with self.assertRaises(ValueError):
            records(self.root,self.day,now=self.now)
