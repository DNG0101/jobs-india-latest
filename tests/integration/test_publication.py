import tempfile
import unittest
from pathlib import Path

from src.publisher import ASSETS, DATA, publish


class Publication(unittest.TestCase):
    def test_manifest_and_symlink_protection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            build = root / "build"
            build.mkdir()
            for name, kind in DATA.items():
                (build / name).write_text("[]" if kind is list else "{}")
            (build / "state.json").write_text('{"internal":true}')
            out = root / "dist"
            publish(Path("frontend"), build, out)
            names = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
            self.assertEqual(names, set(ASSETS) | DATA.keys())
            (build / "records.json").unlink()
            (build / "records.json").symlink_to(build / "state.json")
            with self.assertRaises(ValueError):
                publish(Path("frontend"), build, root / "other")
