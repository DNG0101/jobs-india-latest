import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from src.config import load_config
from src.publisher import ASSETS, DATA, publish, scan_public_files
from src.errors import PublicationError, SerialNumberError
from unittest.mock import patch
from src.state import write_json


def fixture():
    cfg=load_config("tests/fixtures/remotive-config.json")
    src={"last_success":None,"partial":False,"default_dataset":"saved","saved":{"records":[]},"live":{"records":[]}}
    return cfg,src


class Publication(unittest.TestCase):
    def test_manifest_and_symlink_protection(self):
        cfg,src=fixture()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);build=root/"build";out=root/"dist"
            row=dict(date="1970-01-01",serial_number=1,first_scraped_at=0,expires_at=172800,
                     fields={"title":"Public","internal":"do not publish"})
            src["saved"]["records"].append(row)
            write_json(build/"records.json",src)
            write_json(build/"state.json",{"internal":True})
            publish(Path("frontend"),build,out,config=cfg,runtime={"consecutive_failures":0},now=60)
            names={p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
            expected_assets=set(ASSETS)
            for asset in ("app.js", "style.css"):
                source=Path("frontend")/asset
                digest=hashlib.sha256(source.read_bytes()).hexdigest()[:20]
                versioned=source.with_stem(f"{source.stem}.{digest}").name
                self.assertIn(f'"./{versioned}"',(out/"index.html").read_text())
                self.assertEqual(source.read_bytes(),(out/versioned).read_bytes())
                expected_assets.remove(asset)
                expected_assets.add(versioned)
            self.assertEqual(names,expected_assets|DATA.keys()|{"data/dates.json","data/public_config.json","data/status.json","data/1970-01-01.json"})
            manifest=json.loads((out/"data/dates.json").read_text())
            for name,digest in manifest["hashes"].items():
                buf=(out/"data"/(name+".json")).read_bytes()
                self.assertEqual(hashlib.sha256(buf).hexdigest(),digest)
                self.assertEqual(json.loads(buf)["snapshot"],manifest["snapshot"])
            self.assertFalse(any(b'do not publish' in path.read_bytes() for path in out.rglob("*.json")))
            row["date"]="1970-01-02";write_json(build/"records.json",src)
            with self.assertRaises(ValueError):
                publish(Path("frontend"),build,root/"invalid",config=cfg,runtime={"consecutive_failures":0},now=60)
            (build/"records.json").unlink()
            (build/"records.json").symlink_to(build/"state.json")
            with self.assertRaises(ValueError):
                publish(Path("frontend"),build,root/"other",config=cfg,runtime={"consecutive_failures":0},now=60)

    def test_credential_screening(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for payload in ({"nested":{"access_token":"secret"}},{"url":"a-live-credential"},
                            {"text":"-----BEGIN PRIVATE KEY-----"}):
                write_json(root/"jobs.json",payload)
                with patch.dict("os.environ",{"SOURCE_TOKEN":"a-live-credential"}):
                    with self.assertRaises(PublicationError):
                        scan_public_files(root)

    def test_cross_dataset_serial_and_expiry_boundary(self):
        cfg,src=fixture()
        row=dict(date="1970-01-01",serial_number=1,first_scraped_at=0,expires_at=172800,fields={"title":"one"})
        src["saved"]["records"]=[row]
        src["live"]["records"]=[row]
        with tempfile.TemporaryDirectory() as temp:
            out=Path(temp)/"site"
            with self.assertRaises(SerialNumberError):
                publish(destination=out,config=cfg,runtime={"consecutive_failures":0},source=src,now=100)
            publish(destination=out,config=cfg,runtime={"consecutive_failures":0},source=src,now=172800)
            self.assertEqual(json.loads((out/"data/dates.json").read_bytes())["counts"],{})

    def test_empty_snapshot_stable_and_excludes_source_config(self):
        cfg,src=fixture()
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);write_json(root/"build/records.json",src)
            for dest in ("one","two"):
                publish(Path("frontend"),root/"build",root/dest,config=cfg,runtime={"consecutive_failures":0},now=60)
            a=(root/"one/data/dates.json").read_bytes()
            self.assertEqual(a,(root/"two/data/dates.json").read_bytes())
            self.assertEqual(json.loads(a)["dates"],[])
            self.assertNotIn("api_url",(root/"one/data/public_config.json").read_text())
