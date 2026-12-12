from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from conversation import EXAMPLE, reply
from matching import Store, parse_watch
from rescuegroups import FeedUnavailable, RescueGroups, in_bay_area


def records(*entries, page=1, pages=1):
    organization = {"type": "orgs", "id": "org1"}
    return {
        "meta": {"pages": pages, "pageReturned": page},
        "included": [
            organization | {"attributes": {
                "name": "Example Shelter", "url": "https://example.org/",
            }},
            {"type": "locations", "id": "oak", "attributes": {
                "city": "Oakland", "lat": "37.8044", "lon": "-122.2712",
            }},
            {"type": "locations", "id": "sac", "attributes": {
                "city": "Sacramento", "lat": "38.5816", "lon": "-121.4944",
            }},
        ],
        "data": [
            {"type": "animals", "id": id_, "attributes": {
                "name": name, "ageGroup": "Adult", "sizeGroup": "Small",
                "isCatsOk": cats, "url": f"https://example.org/dogs/{id_}",
                "pictureThumbnailUrl": f"https://example.org/dogs/{id_}.jpg",
                "isAdoptionPending": id_ == "pending",
            }, "relationships": {
                "orgs": {"data": [organization]},
                "locations": {"data": {"type": "locations", "id": location}},
            }} for id_, name, cats, location in entries
        ],
    }


class LiveFeed(TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        path = Path(workspace.name)
        self.key = path / "rescuegroups.key"
        self.today = date(2026, 12, 12)
        self.responses = []
        self.calls = []

        def request(key, page):
            self.calls.append(page)
            result = self.responses[page - 1]
            if isinstance(result, Exception):
                raise result
            return result

        env = patch.dict("os.environ", RESCUEGROUPS_API_KEY="", GOOD_HOME_EXCLUDED_ORG_IDS="")
        env.start()
        self.addCleanup(env.stop)
        self.feed = RescueGroups(self.key, request=request)
        self.store = Store(path / "watch.sqlite3", lambda: self.today, feed=self.feed)

    def test_midday_key_activation_preserves_watch_and_suppresses_demo_results(self):
        result = reply(self.store, "alice", EXAMPLE)
        self.store.mark_shown("alice", result.shown)
        self.assertIn("Miso", result.text)
        self.key.write_text("fake-test-key")
        self.responses = [
            records(("1", "Juniper", True, "oak"), pages=2),
            records(("2", "Unknown", None, "oak"), ("3", "Out of Area", True, "sac"),
                    ("pending", "Pending", True, "oak"), page=2, pages=2),
        ]
        self.assertEqual(self.store.run_due(), 1)
        self.assertEqual(self.calls, [1, 2])
        result = reply(self.store, "alice", "new matches")
        self.assertEqual(result.shown, ("rescuegroups:1",))
        self.assertIn("Example Shelter", result.text)
        self.assertIn("https://example.org/dogs/1", result.text)
        self.assertNotIn("Miso", result.text)
        self.store.mark_shown("alice", result.shown)
        self.assertFalse(reply(self.store, "alice", "check now").shown)
        self.assertEqual(self.calls, [1, 2])

        self.today = date(2026, 12, 13)
        self.responses = [records(("1", "Juniper Updated", True, "oak"), ("4", "Fern", True, "oak"))]
        self.assertEqual(self.store.run_due(), 1)
        self.assertEqual(reply(self.store, "alice", "new matches").shown, ("rescuegroups:4",))

    def test_failed_page_does_not_mark_the_daily_run_complete(self):
        self.store.save("alice", parse_watch(EXAMPLE.partition(": ")[2]))
        self.key.write_text("fake-test-key")
        self.responses = [records(("1", "Juniper", True, "oak"), pages=2), FeedUnavailable("test")]
        with self.assertRaises(FeedUnavailable):
            self.store.run_due()
        self.responses[1] = records(page=2, pages=2)
        self.assertEqual(self.store.run_due(), 1)
        self.assertEqual(self.calls, [1, 2, 1, 2])

    def test_bay_area_boundaries_and_organization_exclusion(self):
        self.assertTrue(in_bay_area(38.4404, -122.7141))  # Sonoma County
        self.assertFalse(in_bay_area(38.5816, -121.4944))  # Sacramento County
        self.key.write_text("fake-test-key")
        self.responses = [records(("1", "Juniper", True, "oak"))]
        self.assertEqual(len(self.feed.snapshot(self.today.isoformat())), 1)
        with patch.dict("os.environ", GOOD_HOME_EXCLUDED_ORG_IDS="org1"):
            self.assertEqual(self.feed.snapshot(self.today.isoformat()), ())
