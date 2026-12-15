"""Regression tests for the unchanged-job replay path."""
import tempfile
import unittest
from contextlib import chdir

from src.ledger import Ledger
from src.identity import evidence


class Replay(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.ledger=Ledger(":memory:")
        self.db=self.ledger.sql
        self.addCleanup(self.db.close)
        self.assertEqual(self.submit(),"accepted")

    def submit(self,title="Analyst",update=True):
        fields=dict(title=title,company="Example",url="https://example.org/jobs/1")
        keys=evidence("fixture",[("job_id",1),("application_url",fields["url"])],fields,["title","company"])
        seen=set()
        outcome=self.ledger.accept("live",keys,fields,100,101,update,seen,False,fields)
        self.assertEqual(seen,{1})
        return outcome

    def test_replay_avoids_redundant_writes(self):
        sql=[]
        self.db.set_trace_callback(sql.append)
        self.assertEqual(self.submit(),"duplicates")
        self.assertFalse(any(line.startswith(("UPDATE","INSERT","DELETE")) for line in sql))

    def test_changed_details_keep_serial_and_expiry(self):
        before=next(self.ledger.rows("live"))
        self.assertEqual(self.submit("Senior Analyst"),"updated")
        before["fields"]["title"]="Senior Analyst"
        self.assertEqual(next(self.ledger.rows("live")),before)

    def test_hidden_row_must_become_visible(self):
        self.db.execute("UPDATE active SET visible=0")
        self.assertEqual(self.submit(),"duplicates")
        self.assertEqual(next(self.ledger.rows("live"))["serial"],1)

    def test_missing_alias_is_repaired(self):
        for kind in ("url","fp","listing"):
            with self.subTest(kind=kind):
                self.db.execute("DELETE FROM aliases WHERE kind=?",(kind,))
                self.assertEqual(self.submit(),"duplicates")
                self.assertEqual(self.db.execute("SELECT uid FROM aliases WHERE kind=?",(kind,)).fetchall(),[(1,)])
