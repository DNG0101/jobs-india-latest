import copy
import tempfile
import unittest
from contextlib import chdir
from unittest.mock import patch

from src.errors import StateCorruptionError
from src.health import migrate
from src.scheduler import load
from src.summary import outcomes


class Monitoring(unittest.TestCase):
    def test_migration_preserves_state_and_rejects_future_schema(self):
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            state=load()
        original=copy.deepcopy(state)
        self.assertEqual(migrate(state),dict(original,schema_version=1))
        self.assertEqual(state,original)
        self.assertEqual(migrate(migrate(state)),migrate(state))
        with self.assertRaises(StateCorruptionError):
            migrate(dict(state,schema_version=2))

    def test_scrape_and_deployment_are_independent(self):
        env={"PROCESS":"0","DEPLOY":"failure","DEPLOY_DUE":"true","OUTCOME":"failure"}
        self.assertEqual(outcomes(env,{"requests":1},{},{}),("FAILED","SUCCESS","PUBLICATION_FAILED"))
        env.update(PROCESS="42",DEPLOY="success",ACK="success",OUTCOME="success")
        self.assertEqual(outcomes(env,{"requests":1},{"accepted":3},{}),("PARTIAL_SUCCESS","PARTIAL_SUCCESS","SUCCESS"))

    def test_offline_modes_and_interruptions(self):
        self.assertEqual(outcomes({"MODE":"recovery","POST":"success"},{},{},{}),("RECOVERED","SKIPPED","SKIPPED"))
        self.assertEqual(outcomes({},{"timed_out":True},{},{})[1],"TIMED_OUT")
        self.assertEqual(outcomes({"OUTCOME":"cancelled"},{},{},{})[0],"CANCELLED")
