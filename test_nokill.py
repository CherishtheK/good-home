from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from conversation import reply
from matching import Store
from nokill import NoKillNetwork, age_from_listing


def listing(key, name, city="Oakland"):
    return {
        "id": key, "name": name, "city": city, "state": "CA", "species": "dog",
        "section": "adoption", "size": "small", "age": "adult",
        "photos": [f"https://media.nokillnetwork.org/listings/{key}.webp"],
        "url": f"https://www.nokillnetwork.org/adoption/{key}",
    }


class NoKeyFeed(TestCase):
    def test_age_can_come_from_an_explicit_description(self):
        self.assertEqual(age_from_listing({"description": "This one-year-old boy needs a home."}), "adult")
        self.assertEqual(age_from_listing({"description": "She is 7 months old."}), "puppy")
        self.assertEqual(age_from_listing({"description": "He lives with a 79-year-old person."}), "")

    def test_fallback_filters_saves_matches_and_deduplicates_renamed_listings(self):
        day = date(2026, 12, 12)
        calls = []

        def request(zip_code, radius, cats):
            calls.append((day, cats))
            records = [listing(5, "Fern" if day.day == 12 else "Fern updated")]
            if day.day == 13:
                records.append(listing(6, "Sunny"))
            if cats:
                return records + [listing(8, "Outside Bay", "Modesto")]
            return records + [listing(7, "Unknown cat compatibility")]

        with TemporaryDirectory() as temporary:
            feed = NoKillNetwork(request, (("94612", 30),))
            store = Store(Path(temporary) / "watch.sqlite3", lambda: day, fallback=feed)
            first = reply(store, "owner", "small adult, cat-friendly in Oakland")
            self.assertEqual(first.shown, ("nokill:5",))
            self.assertIn("nØkill Network listing", first.text)
            self.assertIn("![Photo of this dog](https://media.nokillnetwork.org/listings/5.webp)", first.text)
            self.assertIn("https://www.nokillnetwork.org/adoption/5", first.text)
            store.mark_shown("owner", first.shown)
            self.assertFalse(reply(store, "owner", "check now").shown)
            self.assertEqual(len(calls), 2)

            day = date(2026, 12, 13)
            self.assertEqual(store.run_due(), 1)
            self.assertEqual(reply(store, "owner", "new matches").shown, ("nokill:6",))
            self.assertEqual(len(calls), 4)

    def test_no_new_matches_and_age_unverified_are_distinct(self):
        available = [
            listing(5, "Adult dog"),
            listing(6, "Unknown age") | {"age": None},
            listing(7, "Known puppy") | {"age": "baby"},
        ]
        with TemporaryDirectory() as temporary:
            feed = NoKillNetwork(lambda *_: available, (("94612", 30),))
            store = Store(Path(temporary) / "watch.sqlite3", lambda: date(2026, 12, 12), fallback=feed)
            first = reply(store, "owner", "Set watch: adult dog near Oakland")
            store.mark_shown("owner", first.shown)
            self.assertIn("already shown", reply(store, "owner", "New matches").text)
            self.assertIn("Oakland Animal Services", reply(store, "owner", "More sources").text)

            preview = reply(store, "owner", "Show age unverified")
            self.assertEqual(preview.shown, ("nokill:6",))
            self.assertNotIn("Known puppy", preview.text)
            self.assertIn("age unverified", preview.text)
            store.mark_shown("owner", preview.shown)
            self.assertFalse(reply(store, "owner", "Show age unverified").shown)
            self.assertEqual(store.status("owner")[0].age, "adult")

    def test_preview_is_read_only_and_distinguishes_unseen_from_history(self):
        available = [listing(5, "Already shown"), listing(6, "Still unseen")]
        with TemporaryDirectory() as temporary:
            feed = NoKillNetwork(lambda *_: available, (("94612", 30),))
            store = Store(Path(temporary) / "watch.sqlite3", lambda: date(2026, 12, 12), fallback=feed)
            self.assertIn("Set up a watch first", reply(store, "owner", "preview").text)
            reply(store, "owner", "Set watch: adult dog near Oakland")
            store.mark_shown("owner", ("nokill:5",))

            preview = reply(store, "owner", "preview")
            self.assertIn("Good Home adoption digest", preview.text)
            self.assertIn("**2** matching listings · **1** unseen", preview.text)
            self.assertIn("Still unseen", preview.text)
            self.assertNotIn("Already shown", preview.text)
            self.assertFalse(preview.shown)
            self.assertEqual(reply(store, "owner", "New matches").shown, ("nokill:6",))

            store.mark_shown("owner", ("nokill:6",))
            history_preview = reply(store, "owner", "预览")
            self.assertIn("**0** 条没看过", history_preview.text)
            self.assertIn("已看过", history_preview.text)
            self.assertFalse(history_preview.shown)
