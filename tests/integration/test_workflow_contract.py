"""Check effective workflow structure using the runner's standard Ruby YAML parser."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path


def workflows():
    paths=sorted(Path(".github/workflows").glob("*.yml"))
    if shutil.which("ruby"):
        script='puts JSON.generate(ARGV.map { |p| YAML.safe_load(File.read(p)) })'
        documents=json.loads(subprocess.check_output(["ruby","-ryaml","-rjson","-e",script,*map(str,paths)]))
    else:
        # Optional local development fallback. Hosted Ubuntu uses Ruby's standard library.
        import yaml
        documents=[yaml.safe_load(path.read_bytes()) for path in paths]
    for doc in documents:
        if "on" not in doc:
            doc["on"]=doc.pop(True) if True in doc else doc.pop("true")
    return dict(zip((p.stem for p in paths),documents,strict=True))


class WorkflowContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.flows=workflows()
        cls.pages=cls.flows["pages"]
        cls.job=cls.pages["jobs"]["publish"]
        cls.steps=cls.job["steps"]

    def test_all_external_actions_use_full_commit_ids(self):
        for doc in self.flows.values():
            for job in doc["jobs"].values():
                for step in job.get("steps",[]):
                    if "uses" in step:
                        self.assertRegex(step["uses"],r"^actions/[\w-]+@[a-f0-9]{40}$")

    def test_initialization_is_manual_create_only_and_serialized(self):
        init = self.flows["initialize"]
        self.assertEqual(set(init["on"]), {"workflow_dispatch"})
        self.assertEqual(init["concurrency"], self.pages["concurrency"])
        self.assertEqual(init["permissions"], {"contents": "write"})
        job = init["jobs"]["initialize"]
        self.assertIn("refs/heads/main", job["if"])
        script = job["steps"][-1]["run"]
        self.assertIn('test -z "$existing"', script)
        self.assertIn('--force-with-lease="$ref:"', script)

    def test_pr_job_has_read_only_token(self):
        self.assertEqual(self.flows["tests"]["permissions"],{"contents":"read"})
        self.assertFalse(self.flows["tests"]["jobs"]["verify"]["steps"][0]["with"]["persist-credentials"])

    def test_privileged_workflows_reject_pr_events(self):
        for name in ("timer","recovery","pages"):
            self.assertFalse(set(self.flows[name]["on"]) & {"pull_request","pull_request_target"})
        self.assertIn("github.ref == 'refs/heads/main'",self.job["if"])

    def test_writers_share_serialized_reusable_job(self):
        for name in ("timer","recovery"):
            job=next(iter(self.flows[name]["jobs"].values()))
            self.assertEqual(job["uses"],"./.github/workflows/pages.yml")
        self.assertEqual(self.pages["concurrency"],{"group":"pages","cancel-in-progress":False,"queue":"max"})

    def test_recovery_is_offline_and_cannot_trigger_itself(self):
        recovery=self.flows["recovery"]
        self.assertNotIn(recovery["name"],recovery["on"]["workflow_run"]["workflows"])
        self.assertEqual(recovery["jobs"]["recover"]["with"]["mode"],"recovery")
        self.assertIn("head_repository.full_name == github.repository",recovery["jobs"]["recover"]["if"])

    def test_schedule_matches_half_hour_configuration_granularity(self):
        self.assertEqual(self.flows["timer"]["on"]["schedule"],[{"cron":"7,37 * * * *"}])

    def test_state_branch_writes_do_not_trigger_scraping(self):
        self.assertEqual(self.flows["timer"]["on"]["push"]["branches"],["main"])

    def test_publication_uses_only_packaged_site(self):
        step=next(s for s in self.steps if s.get("uses","").startswith("actions/upload-artifact@"))
        self.assertEqual(step["with"]["path"],"${{ runner.temp }}/artifact.tar")
        self.assertEqual(step["with"]["retention-days"],1)
        self.assertTrue(any(' -C dist .' in s.get("run","") for s in self.steps))

    def test_deployment_follows_verified_artifact(self):
        ids=[s.get("id",s.get("name")) for s in self.steps]
        self.assertLess(ids.index("checkpoint"),ids.index("Verify artifact and state branch revision"))
        self.assertLess(ids.index("Verify artifact and state branch revision"),ids.index("deploy"))
        self.assertLess(ids.index("deploy"),ids.index("ack"))
        self.assertEqual(self.job["environment"]["name"],"github-pages")

    def test_acknowledgement_and_final_report_are_failure_aware(self):
        ack=next(s for s in self.steps if s.get("id")=="ack")
        self.assertIn("always()",ack["if"])
        self.assertIn("action=nack",ack["run"])
        self.assertEqual(self.steps[-1]["if"],"always()")
        self.assertFalse(any(s.get("continue-on-error") for s in self.steps))

    def test_publication_permissions_match_checkpoint_and_oidc_operations(self):
        self.assertEqual(self.job["permissions"],{"actions":"read","contents":"write","pages":"write","id-token":"write"})

    def test_runner_budget_exceeds_internal_deadlines(self):
        limits=json.loads(Path("config.json").read_bytes())["recovery"]
        self.assertGreater(self.job["timeout-minutes"]*60,limits["maximum_processing_seconds"]+limits["publication_reserve_seconds"])

    def test_owner_only_url_writer(self):
        flow=self.flows["search-urls"]
        self.assertEqual(set(flow["on"]),{"workflow_dispatch"})
        self.assertEqual(flow["permissions"],{"contents":"write"})
        self.assertEqual(flow["concurrency"],self.pages["concurrency"])
        job=flow["jobs"]["update"]
        self.assertIn("github.actor_id == '98210183'",job["if"])
        self.assertIn("refs/heads/main",job["if"])
        self.assertNotIn("${{",job["steps"][-1]["run"])
