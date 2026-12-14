import json
import tempfile
import unittest
from contextlib import chdir
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from src.checkpoint import verify
from src.config import load_config, validate
from src.errors import StateCorruptionError
from src.identity import evidence
from src.ledger import Ledger
from src.main import main
from src.retention import expiry
from src.search_edit import change


def stamp(day, clock="00:00:00"):
    return int(datetime.fromisoformat(day+"T"+clock+"+05:30").timestamp())


class CalendarDays(unittest.TestCase):
    def setUp(self):
        self.cfg=load_config("tests/fixtures/remotive-config.json")
        self.cfg["scraping"]["enabled"]=False
        self.cfg["source"]["adapter"]="generic"
        self.cfg["source"]["api_url"]="https://example.org/jobs"
        self.cfg["extraction"]["fields"].update(title="title",company="company")
        validate(self.cfg)

    def test_settings_commit_validation_and_clear(self):
        raw=json.dumps(self.cfg)
        def edit(days):
            settings=dict(enabled=False,interval_minutes=360,eligibility_minutes=30,
                          maximum_automatic_per_day=4,last_job_days=days)
            return change(raw,"v",dict(operation="settings",revision="v",settings=json.dumps(settings)))
        for days in (1,2,7,30,None):
            raw=edit(days)
            self.assertEqual(json.loads(raw)["scraping"]["last_job_days"],days)
        for days in (0,True,-1,1.1,31,"2",[]):
            with self.subTest(days=days), self.assertRaises(ValueError):
                edit(days)

    def test_midnight_leap_and_year_boundaries(self):
        for first,end in [("2026-12-14","2026-12-16"),("2026-12-31","2027-01-02"),
                          ("2028-02-28","2028-03-01")]:
            for clock in ("00:00:00","23:59:59"):
                t=stamp(first,clock)
                self.assertEqual(expiry(t,2),stamp(end))
                self.assertEqual(expiry(t,None),t+172800)

    def test_paused_cleanup_restart_change_and_duplicate_history(self):
        with tempfile.TemporaryDirectory() as tmp,chdir(tmp),patch("src.main.fetch_configured") as fetch:
            t=stamp("2026-12-14","23:50:00")
            def maintenance(days,now):
                self.cfg["scraping"]["last_job_days"]=days
                Path("config.json").write_text(json.dumps(self.cfg))
                with patch("time.time",return_value=now):
                    self.assertFalse(main(False))
                db=Ledger()
                self.addCleanup(db.sql.close)
                verify(db.sql)
                return db
            db=maintenance(None,t)
            fields={"title":"Analyst","company":"A"}
            keys=evidence("example",[("job_id","a")],fields,["title","company"])
            def add(db,now):
                result=db.accept("live",keys,fields,now,now,True,set())
                db.save()
                return result
            self.assertEqual(add(db,t),"accepted")
            db=maintenance(7,t+60)
            self.assertEqual(add(db,t+3600),"duplicates")
            self.assertEqual(next(db.rows("live"))["expires_at"],stamp("2026-12-21"))
            end=stamp("2026-12-16")
            db=maintenance(2,end-1)
            row=next(db.rows("live"))
            self.assertEqual((row["date"],row["serial_number"],row["first_scraped_at"],row["expires_at"]),
                             ("2026-12-14",1,t,end))
            db=maintenance(2,end)
            self.assertEqual(list(db.rows("live")),[])
            db=maintenance(30,end+1)
            self.assertEqual(add(db,end+1),"duplicates")
            self.assertEqual(list(db.rows("live")),[])
            self.assertEqual(db.sql.execute("SELECT last FROM counters").fetchall(),[(1,)])
            db=maintenance(None,end+2)
            self.assertIsNone(db.calendar_days)
            fetch.assert_not_called()

    def test_policy_corruption_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp,chdir(tmp):
            db=Ledger()
            self.addCleanup(db.sql.close)
            self.cfg["scraping"]["last_job_days"]=2
            db.maintain(stamp("2026-12-14"),self.cfg)
            db.sql.execute("DELETE FROM calendar_retention")
            with self.assertRaises(StateCorruptionError):
                verify(db.sql)
