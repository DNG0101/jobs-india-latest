import io
import tarfile
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch
from src.deployment import verify_release
from src.errors import ConcurrencyError, PublicationError
from src.scheduler import publication, load
from src.config import load_config


class PublicationFence(unittest.TestCase):
    def test_stale_state_and_changed_content_rejected(self):
        cfg = load_config("tests/fixtures/remotive-config.json")
        with tempfile.TemporaryDirectory() as root, chdir(root):
            Path("dist").mkdir()
            Path("dist/index.html").write_text("verified")
            state = load()
            publication(cfg,state,"normal",0)
            import json
            metadata = json.dumps(state)
            archive = Path("artifact.tar")
            for content, remote, error in [(b"verified","v1",None),
                                            (b"changed","v1",PublicationError),
                                            (b"verified","v2",ConcurrencyError)]:
                with tarfile.open(archive,"w") as bundle:
                    entry = tarfile.TarInfo("./index.html")
                    entry.size = len(content)
                    bundle.addfile(entry,io.BytesIO(content))
                with patch("src.deployment.git",side_effect=["v1",metadata,remote]):
                    if error:
                        with self.assertRaises(error):
                            verify_release(archive,"v1")
                    else:
                        verify_release(archive,"v1")
