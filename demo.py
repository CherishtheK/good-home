"""Run the Good Home workflow locally, including from ASI:Work's terminal."""

import argparse
import os
from pathlib import Path

from conversation import HELP, reply
from matching import Store


def main():
    parser = argparse.ArgumentParser(description="Try Good Home without credentials.")
    parser.add_argument("message", nargs="*")
    parser.add_argument("--daily", action="store_true", help="Run the daily search for all saved watches.")
    args = parser.parse_args()
    default_db = Path(__file__).resolve().parent / "data" / "good-home.sqlite3"
    store = Store(os.environ.get("GOOD_HOME_DB", default_db))

    def run(text):
        result = reply(store, "local-demo", text)
        print(result.text)
        store.mark_shown("local-demo", result.shown)

    if args.daily:
        print(f"{store.run_due()} new matches saved.")
    elif args.message:
        run(" ".join(args.message))
    else:
        print(HELP)
        while True:
            try:
                text = input("\nYou: ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if text.strip().casefold() in ("quit", "exit"):
                break
            run(text)


if __name__ == "__main__":
    main()
