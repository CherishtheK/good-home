"""Build a local email preview or send a digest to an operator-configured address."""

import argparse
import fcntl
import hashlib
import os
import smtplib
import ssl
from email import policy
from email.message import EmailMessage
from email.utils import formatdate
from html import escape
from pathlib import Path

from matching import Store, parse_watch
from nokill import NoKillNetwork
from rescuegroups import RescueGroups
from shelter_feeds import LocalShelters

ROOT = Path(__file__).resolve().parent
DEFAULT_SEARCH = "adult dog within 30 miles of Oakland"


def build_message(sender, recipient, rows):
    message = EmailMessage(policy=policy.SMTP)
    message["From"] = sender
    message["To"] = recipient
    message["Date"] = formatdate(localtime=True)
    message["Subject"] = f"Good Home · {len(rows)} new adoption {'match' if len(rows) == 1 else 'matches'}"
    plain = ["New Bay Area dogs from your Good Home search."]
    cards = []
    for dog, _ in rows:
        source = dog.organization or ("The nØkill Network" if dog.id.startswith("nokill:") else "RescueGroups")
        details = " · ".join(part for part in (dog.city, dog.age, source) if part)
        plain.extend(["", f"{dog.name} — {details}", dog.listing_url, f"Photo: {dog.photo_url}"])
        if dog.source_note:
            plain.append(dog.source_note)
        photo = f'<img src="{escape(dog.photo_url)}" alt="Photo of {escape(dog.name)}" width="220" style="max-width:100%;height:auto;border-radius:12px">' if dog.photo_url else ""
        cards.append(
            '<section style="margin:24px 0;padding:18px;border:1px solid #d7e3df;border-radius:16px">'
            f'{photo}<h2 style="margin:12px 0 4px">{escape(dog.name)}</h2><p>{escape(details)}</p>'
            f'<p><a href="{escape(dog.listing_url)}">Open original adoption listing</a></p>'
            f'<p style="color:#52675e">{escape(dog.source_note)}</p></section>'
        )
    if not rows:
        plain.extend(["", "No new matching listings."])
        cards.append("<p>No new matching listings.</p>")
    message.set_content("\n".join(plain))
    message.add_alternative(
        '<!doctype html><html lang="en"><meta charset="UTF-8">'
        '<title>Good Home adoption digest</title>'
        '<main style="max-width:560px;margin:24px auto;padding:16px;font:16px/1.5 system-ui;color:#183c33">'
        '<h1>Good Home</h1><p>New Bay Area dogs from your search.</p>'
        + "".join(cards) + '</main></html>',
        subtype="html",
    )
    return message


def send_smtp(message, config):
    host = config["GOOD_HOME_SMTP_HOST"]
    port = int(config.get("GOOD_HOME_SMTP_PORT", "587"))
    mode = config.get("GOOD_HOME_SMTP_MODE", "starttls")
    context = ssl.create_default_context()
    if mode == "ssl":
        server = smtplib.SMTP_SSL(host, port, timeout=15, context=context)
    elif mode == "starttls" or (mode == "local" and host in {"localhost", "127.0.0.1", "::1"}):
        server = smtplib.SMTP(host, port, timeout=15)
    else:
        raise ValueError("Use starttls/ssl for an external SMTP relay.")
    with server:
        if mode == "starttls":
            server.starttls(context=context)
        username = config.get("GOOD_HOME_SMTP_USER")
        if username:
            server.login(username, config["GOOD_HOME_SMTP_PASSWORD"])
        server.send_message(message)


def send_once(store, watch, config, transport=send_smtp):
    recipient = config["GOOD_HOME_DIGEST_TO"]
    sender = config["GOOD_HOME_DIGEST_FROM"]
    owner = "email:" + hashlib.sha256(recipient.strip().lower().encode()).hexdigest()
    # One sender per database, including overlapping scheduled invocations.
    with store.path.with_suffix(".digest.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        store.save(owner, watch)
        rows = store.results(owner)[:10]
        if not rows:
            return 0
        transport(build_message(sender, recipient, rows), config)
        store.mark_shown(owner, [dog.id for dog, _ in rows])
        return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--search", default=DEFAULT_SEARCH)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", type=Path, help="Write a local .eml preview without sending.")
    mode.add_argument("--send", action="store_true", help="Send to GOOD_HOME_DIGEST_TO using the configured relay.")
    args = parser.parse_args()
    watch = parse_watch(args.search)
    if args.preview:
        if args.preview.suffix != ".eml":
            parser.error("--preview expects a .eml path.")
        if args.preview.exists():
            parser.error("Choose a new preview filename.")
    else:
        required = {"GOOD_HOME_DIGEST_TO", "GOOD_HOME_DIGEST_FROM", "GOOD_HOME_SMTP_HOST"}
        missing = sorted(key for key in required if not os.environ.get(key))
        if missing:
            parser.error("Missing settings: " + ", ".join(missing))

    database = Path(os.environ.get("GOOD_HOME_DB", ROOT / "data" / "good-home.sqlite3"))
    key = os.environ.get("GOOD_HOME_RESCUEGROUPS_KEY_FILE", database.with_name("rescuegroups.key"))
    store = Store(database, feed=RescueGroups(key), fallback=NoKillNetwork(), local_shelter=LocalShelters())
    if args.preview:
        from matching import matches
        today = store.clock().isoformat()
        candidates = sorted(
            (dog for dog in store.catalogue(today, store.source) if dog.photo_url and dog.listing_url and matches(watch, dog)),
            key=lambda dog: dog.posted_at, reverse=True,
        )
        rows = [(dog, today) for dog in candidates[:10]]
        message = build_message("good-home@example.invalid", "preview@example.invalid", rows)
        with args.preview.open("xb") as file:
            file.write(message.as_bytes())
        print(f"Saved local preview with {len(rows)} listings. No email sent.")
    else:
        count = send_once(store, watch, os.environ)
        print(f"Sent {count} new listings." if count else "No new matching listings to send.")


if __name__ == "__main__":
    main()
