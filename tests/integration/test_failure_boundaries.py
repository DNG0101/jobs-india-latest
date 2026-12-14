"""A failed input or diagnostic must not defeat cleanup and reporting."""
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from email.message import Message
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from src.api_client import fetch_configured, retry_at
from src.config import load_config
from src.errors import SourceRateLimitError, SourceResponseError, ResponseSizeLimitError
from src.metrics import emit, observations
from src.summary import outcomes


class FailureBoundaries(unittest.TestCase):
    def setUp(self):
        self.cfg=load_config("tests/fixtures/remotive-config.json")

    def fetch(self):
        return fetch_configured(self.cfg["source"],self.cfg["safety"],json.load)

    def test_rate_limit_without_headers_still_closes_and_never_retries(self):
        stream=BytesIO()
        with patch("src.api_client.build_opener") as opener:
            opener.return_value.open.side_effect=HTTPError("https://example.org",429,"limit",None,stream)
            with self.assertRaises(SourceRateLimitError) as raised:
                self.fetch()
            self.assertEqual(raised.exception.retry_at,0)
            self.assertTrue(stream.closed)
            opener.return_value.open.assert_called_once()

    def test_unrepresentable_retry_does_not_poison_scheduler(self):
        self.assertEqual(retry_at("9"*5000,100),0)
        self.assertEqual(retry_at("000000003600",100),3700)
        self.assertEqual(retry_at("253402300799",100),0)

    def test_ambiguous_or_truncated_response_is_closed_before_decoding(self):
        for fields,error in [([("Content-Length","2"),("Content-Length","3")],SourceResponseError),
                             ([("Content-Length","2"),("Transfer-Encoding","chunked")],SourceResponseError),
                             ([("Content-Length","9"*5000)],ResponseSizeLimitError),
                             ([("Content-Length","0003")],SourceResponseError)]:
            with self.subTest(error=error),patch("src.api_client.build_opener") as opener:
                response=BytesIO(b"{}")
                response.status=200
                response.headers=Message()
                response.headers["Content-Type"]="application/json"
                for key,value in fields:
                    response.headers[key]=value
                opener.return_value.open.return_value=response
                with self.assertRaises(error):
                    self.fetch()
                self.assertTrue(response.closed)
                opener.return_value.open.assert_called_once()

    def test_interrupted_metrics_keep_valid_measurements_without_disclosing_input(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,SCRAPER_METRICS=tmp+"/metrics"):
            emit(requests=1)
            with Path(tmp+"/metrics").open("ab") as stream:
                stream.write(b'{"private":"sensitive\xff\n')
            emit(checkpoints=3)
            with redirect_stdout(StringIO()) as output:
                result=observations()
            self.assertNotIn("sensitive",output.getvalue())
            self.assertEqual((result["requests"],result["checkpoints"]),(1,3))
            self.assertTrue(result["metrics_incomplete"])
            self.assertNotEqual(outcomes({"FETCH":"true","PROCESS":"0"},result,{},{})[1],"SUCCESS")

    def test_unwritable_metrics_do_not_mask_checkpoint_error(self):
        from src.metrics import timed
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,SCRAPER_METRICS=tmp):
            with self.assertRaisesRegex(RuntimeError,"checkpoint failed"),timed("persistence"):
                raise RuntimeError("checkpoint failed")
            self.assertTrue(observations()["metrics_incomplete"])

    def test_recovery_rechecks_changed_dashboard_without_credentials(self):
        from src.scheduler import verify_dashboard
        state={}
        with patch.dict(os.environ,GITHUB_EVENT_NAME="workflow_run",PUBLICATION_GITHUB_TOKEN="test",SOURCE_TOKEN="test"), \
             patch("subprocess.check_output",return_value=b"first") as revision,patch("subprocess.run") as run:
            verify_dashboard(state,"recovery")
            verify_dashboard(state,"normal")
            run.assert_called_once()
            self.assertNotIn("PUBLICATION_GITHUB_TOKEN",run.call_args.kwargs["env"])
            self.assertNotIn("SOURCE_TOKEN",run.call_args.kwargs["env"])
            revision.return_value=b"changed"
            verify_dashboard(state,"normal")
            self.assertEqual(run.call_count,2)

    def test_failed_browser_check_never_marks_new_dashboard_verified(self):
        from src.scheduler import verify_dashboard
        from src.errors import PublicationError
        from subprocess import CalledProcessError
        state={"verified_dashboard":"old"}
        with patch.dict(os.environ,GITHUB_EVENT_NAME="push"),patch("subprocess.check_output",return_value=b"new"), \
             patch("subprocess.run",side_effect=CalledProcessError(1,"browser")) as run:
            with self.assertRaises(PublicationError):
                verify_dashboard(state,"recovery")
            self.assertEqual(state["verified_dashboard"],"old")
            verify_dashboard(state,"normal")
            run.assert_called_once()
            self.assertNotEqual(state["verified_dashboard"],"old")
