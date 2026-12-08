"""Check the exact tar being published against the state branch's staged digest."""
import argparse
import hashlib
import json
import tarfile
from pathlib import Path

from .budget import MAX_SITE
from .checkpoint import BRANCH, git
from .errors import ConcurrencyError, PublicationError


def verify_archive(archive, expected_digest):
    if archive.stat().st_size > MAX_SITE:
        raise PublicationError.issue("Pages archive exceeds size limit")
    hashes = {}
    with tarfile.open(archive, "r:") as bundle:
        for entry in bundle:
            name = entry.name.removeprefix("./")
            if entry.isdir():
                continue
            if (not entry.isfile() or name in hashes or Path(name).is_absolute()
                    or ".." in Path(name).parts or Path(name).as_posix() != name):
                raise PublicationError.issue("Invalid or repeated Pages archive member")
            with bundle.extractfile(entry) as stream:
                hashes[name] = hashlib.file_digest(stream, "sha256").digest()
    digest = hashlib.sha256()
    for name in sorted(hashes, key=lambda name: Path("dist",name)):
        digest.update(("dist/"+name).encode()+b"\0"+hashes[name])
    if "index.html" not in hashes or digest.hexdigest() != expected_digest:
        raise PublicationError.issue("Pages archive differs from staged public snapshot")


def verify_release(archive, revision):
    if git("rev-parse","HEAD") != revision:
        raise ConcurrencyError()
    state = json.loads(git("show",revision+":data/scheduler.json"))
    verify_archive(archive, state["pending_digest"])
    if git("ls-remote","--exit-code","origin","refs/heads/"+BRANCH).split()[0] != revision:
        raise ConcurrencyError()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("revision")
    args = parser.parse_args()
    verify_release(args.archive,args.revision)
