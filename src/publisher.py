"""Assemble a fresh Pages directory from an explicit list of public files."""
import json
import shutil
from pathlib import Path

ASSETS = ("index.html", "app.js", "style.css", "favicon.svg", "404.html", "site/index.html")
DATA = {"date-window.json": dict, "records.json": dict, "jobs.json": list, "direct-jobs.json": list}


def publish(frontend=Path("frontend"), build=Path("build"), destination=Path("dist")):
    # Refuse to reuse a directory that might contain artifacts from an earlier build.
    destination.mkdir(exist_ok=False)
    for source, names in ((frontend, ASSETS), (build, DATA)):
        for name in names:
            path = source / name
            if not path.is_file() or path.resolve() != source.resolve() / name:
                raise ValueError(f"Missing or linked publication input: {name}")
            if source == build and not isinstance(json.loads(path.read_bytes()), DATA[name]):
                raise ValueError(f"Invalid public JSON: {name}")
            target = destination / name
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(path, target)


if __name__ == "__main__":
    publish()
