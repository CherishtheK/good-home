"""Accept a key privately, check the production API, and activate the local agent."""

import argparse
from getpass import getpass
from pathlib import Path
from tempfile import NamedTemporaryFile

from rescuegroups import FeedUnavailable, fetch_page


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key-file", type=Path, default=Path(__file__).resolve().parent / "data" / "rescuegroups.key")
    args = parser.parse_args()
    key = getpass("RescueGroups API key (hidden): ").strip()
    if not key or any(ch.isspace() for ch in key):
        raise SystemExit("Enter a single RescueGroups API key without spaces.")
    try:
        fetch_page(key, 1)
    except FeedUnavailable as error:
        raise SystemExit(f"Key wasn't activated. {error}") from None
    path = args.key_file.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        tempfile = Path(file.name)
        file.write(key + "\n")
    try:
        tempfile.replace(path)
    finally:
        tempfile.unlink(missing_ok=True)
    print("RescueGroups connection verified. In ASI:One, send 'Check now' and then 'Status'.")


if __name__ == "__main__":
    main()
