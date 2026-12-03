import json
import re
from pathlib import Path


def load_config():
    config = json.loads(Path("website/platform.json").read_text())
    for name in ("saved", "live"):
        spec = config[name]
        if not spec.get("name") or not isinstance(spec.get("fields"), dict):
            raise ValueError("Dataset needs a name and field mapping")
        if not spec.get("identity") or not set(spec["identity"]) <= spec["fields"].keys():
            raise ValueError("Identity must reference mapped fields")
        placeholders = set(re.findall(r"\{(\w+)\}", spec["copy_template"]))
        if placeholders - {"serial"} - spec["fields"].keys():
            raise ValueError("Unknown field in copy template")
    return config
