"""Test a Good Home OpenAI key without echoing it, then save it privately."""

import argparse
import getpass
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError

from search_model import DEFAULT_MODEL, request_interpretation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key-file", type=Path, default=Path(__file__).with_name("data") / "openai.key")
    parser.add_argument("--model", default=os.environ.get("GOOD_HOME_OPENAI_MODEL", DEFAULT_MODEL))
    args = parser.parse_args()
    if not sys.stdin.isatty():
        raise SystemExit("Open your own Terminal and rerun this command so the key can be entered securely.")
    key = getpass.getpass("OpenAI API key (input hidden): ").strip()
    if not key:
        raise SystemExit("No key entered.")
    try:
        result = request_interpretation(
            key, args.model, "I live in Milpitas and want an adult dog within 10 miles.",
        )
    except HTTPError as error:
        guidance = {
            401: "Check that the key is still active.",
            403: "Check the API project's permissions and access to this model.",
            429: "Check the API organization's credit balance, usage limits and rate limits.",
        }.get(error.code, "Check the model name and OpenAI project settings.")
        raise SystemExit(f"OpenAI test failed (HTTP {error.code}). {guidance} Any previous key file was kept.") from None
    except (URLError, TimeoutError, OSError, ValueError, KeyError, TypeError, AttributeError):
        raise SystemExit("Could not complete the OpenAI test. Check your connection and try again. Any previous key file was kept.") from None
    if not result or result["intent"] != "search" or result["city"] != "Milpitas":
        raise SystemExit("OpenAI responded, but the smoke test did not recognize the search. Any previous key file was kept.")
    path = args.key_file
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with NamedTemporaryFile(mode="w", prefix=".openai-key-", dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(key + "\n")
            os.fchmod(temp.fileno(), 0o600)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    print(f"OpenAI test passed with {args.model}. Key saved with owner-only permissions to {path}.")


if __name__ == "__main__":
    main()
