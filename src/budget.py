"""Conservative limits for this repository's checkpoint and short-lived artifacts."""
from .errors import ResourceLimitError
import argparse
import json
from pathlib import Path

MIB = 1024 * 1024
MAX_STATE = 16 * MIB
MAX_SITE = 8 * MIB
MAX_RAW = 8 * MIB
MAX_ARTIFACTS = 96 * MIB
MAX_REPO_KIB = 512 * 1024


def check_outputs(repo_kib, outstanding, state_size, archive_size):
    if repo_kib >= MAX_REPO_KIB:
        raise ResourceLimitError("Repository reached its 512 MiB operating budget")
    if state_size > MAX_STATE or archive_size > MAX_SITE:
        raise ResourceLimitError("Checkpoint or Pages archive exceeds its size budget")
    # Reserve space for ZIP headers and account for uncompressed tar size.
    if outstanding + archive_size + MIB > MAX_ARTIFACTS:
        raise ResourceLimitError("Repository artifact budget reached; retry after artifacts expire")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo_kib", type=int)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("raw", type=Path)
    args = parser.parse_args()
    pages = json.loads(args.inventory.read_text())
    outstanding = sum(a["size_in_bytes"] for page in pages for a in page["artifacts"])
    archive_size = args.archive.stat().st_size
    check_outputs(args.repo_kib, outstanding, Path("data/ledger.sqlite3").stat().st_size, archive_size)
    raw = args.raw.stat().st_size if args.raw.is_file() else 0
    archive_raw = 0 < raw <= MAX_RAW and outstanding + archive_size + raw + 2*MIB <= MAX_ARTIFACTS
    print("archive_raw=" + str(archive_raw).lower())


if __name__ == "__main__":
    main()
