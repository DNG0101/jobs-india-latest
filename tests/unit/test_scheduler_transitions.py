import unittest
from src.config import load_config
from src import scheduler


class SchedulerTransitions(unittest.TestCase):
    def setUp(self):
        self.cfg=load_config("tests/fixtures/remotive-config.json")
        self.cfg["source"]["api_url"]="https://example.org/jobs"
        self.cfg["scraping"]["enabled"]=True
        self.state=scheduler.load()
        self.assertTrue(self.admit(100,"initial"))
        scheduler.finish(self.cfg,self.state,True,100)

    def admit(self,now,run,mode="normal"):
        return scheduler.decide(self.cfg,self.state,mode,now,run)

    def test_frequency_reduction_applies_to_existing_attempt(self):
        self.cfg["scraping"]["interval_minutes"]=30
        self.assertFalse(self.admit(1899,"early"))
        self.assertTrue(self.admit(1900,"boundary"))

    def test_frequency_increase_delays_the_next_attempt(self):
        self.cfg["scraping"]["interval_minutes"]=720
        self.assertFalse(self.admit(10900,"old-interval"))
        self.assertEqual(self.state["next_eligible"],43300)

    def test_missed_week_reserves_only_one_request(self):
        self.assertTrue(self.admit(604900,"after-delay"))
        scheduler.finish(self.cfg,self.state,True,604901)
        self.assertFalse(self.admit(604902,"second-heartbeat"))

    def test_same_run_cannot_reserve_twice_even_when_forced(self):
        self.assertFalse(self.admit(100000,"initial","immediate"))

    def test_pending_deployment_precedes_immediate_scrape(self):
        self.state["pending_publication"]=True
        self.assertFalse(self.admit(100000,"force","immediate"))

    def test_breaker_half_open_probe_closes_after_success(self):
        self.state.update(circuit="open",open_until=500)
        self.assertFalse(self.admit(499,"early","immediate"))
        self.assertTrue(self.admit(500,"probe","immediate"))
        self.assertEqual(self.state["circuit"],"half_open")
        scheduler.finish(self.cfg,self.state,True,501)
        self.assertEqual(self.state["circuit"],"closed")
