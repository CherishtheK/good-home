from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from conversation import EXAMPLE, reply
from matching import Store


class DailyAdoptionWatch(TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.path = Path(workspace.name) / "watch.sqlite3"
        self.today = date(2026, 12, 12)
        self.store = Store(self.path, lambda: self.today)

    def send(self, text, owner="alice"):
        result = reply(self.store, owner, text)
        self.store.mark_shown(owner, result.shown)
        return result

    def test_demo_returns_only_new_matches(self):
        first = self.send(EXAMPLE)
        self.assertEqual(set(first.shown), {"demo-miso", "demo-pepper"})
        self.assertEqual(self.send("demo next day").shown, ("demo-olive",))
        self.assertIn("No new matches", self.send("demo next day").text)
        self.assertIn("Miso", self.send("history").text)

    def test_daily_search_survives_restart_without_a_chat_request(self):
        self.send(EXAMPLE)
        restarted = Store(self.path, lambda: self.today)
        self.assertEqual(restarted.run_due(), 0)
        self.today = date(2026, 12, 13)
        with ThreadPoolExecutor(max_workers=3) as pool:
            counts = list(pool.map(lambda _: restarted.run_due(), range(3)))
        self.assertEqual(sum(counts), 1)
        self.assertEqual([dog.id for dog, _ in restarted.results("alice")], ["demo-olive"])
        self.assertEqual(self.send("new matches").shown, ("demo-olive",))
        self.assertFalse(self.send("check now").shown)

    def test_chinese_criteria_and_isolation(self):
        match = self.send("我在旧金山，30英里以内，想找小型成犬，家里有猫")
        self.assertEqual(set(match.shown), {"demo-miso", "demo-pepper"})
        self.assertIn("No watch yet", self.send("status", owner="bob").text)
        self.assertEqual(set(self.send(EXAMPLE, owner="bob").shown), set(match.shown))
        self.send("delete watch")
        self.assertIn("No watch yet", self.send("status").text)
        self.assertIn("Saved watch", self.send("status", owner="bob").text)

    def test_revising_a_watch_does_not_repeat_a_match(self):
        first = self.send(EXAMPLE)
        updated = self.send("Update watch: any dog in the Bay Area")
        self.assertTrue(updated.shown)
        self.assertTrue(set(first.shown).isdisjoint(updated.shown))

    def test_natural_search_reuses_city_and_excludes_puppies(self):
        self.send("Set watch: puppy near Oakland")
        question = self.send("try to find me a dog within 30mi radius and not puppy")
        self.assertIn("live with cats", question.text)
        new = self.send("Search now")
        self.assertIn("within 30 miles of Oakland", new.text)
        self.assertIn("adult or senior", new.text)
        self.assertEqual(set(new.shown), {"demo-miso", "demo-pepper", "demo-juniper", "demo-winnie"})

    def test_distance_without_a_known_city_asks_for_one(self):
        self.assertIn("Which Bay Area city", self.send("Find me a dog within 30mi and not puppy").text)

    def test_location_follow_up_accepts_oakland_typo_and_explains_travel_time(self):
        self.assertIn("Which Bay Area city", self.send("Find me an adult dog").text)
        clarification = self.send("Okland 20min").text
        self.assertIn("Got it, Oakland", clarification)
        self.assertIn("20 minutes", clarification)
        self.assertIn("What radius", clarification)
        self.assertIsNone(self.store.status("alice"))
        self.assertIn("live with cats", self.send("10 miles").text)
        self.assertIn("within 10 miles of Oakland", self.send("Search now").text)

    def test_location_follow_up_accepts_milpitas(self):
        self.assertIn("Which Bay Area city", self.send("Find me an adult dog").text)
        self.assertIn("couldn't recognize", self.send("Atlantis").text)
        self.assertIn("live with cats", self.send("Milpitas").text)
        self.assertIn("within 30 miles of Milpitas", self.send("Search now").text)

    def test_follow_up_answers_survive_restart_and_do_not_search_early(self):
        first = self.send("我想找一只小型成犬")
        self.assertIn("哪个城市", first.text)
        self.assertIsNone(self.store.status("alice"))
        self.store = Store(self.path, lambda: self.today)
        self.assertIn("和猫相处", self.send("Oakland，30 英里").text)
        self.assertIn("过敏", self.send("需要").text)
        self.assertIsNone(self.store.status("alice"))
        result = self.send("需要")
        self.assertIn("已保存", result.text)
        self.assertIn("无法确认是否适合过敏者", result.text)
        self.assertTrue(self.store.status("alice")[0].allergy_note)
        self.assertEqual(set(result.shown), {"demo-miso", "demo-pepper"})
        self.assertIsNone(self.store.get_intake("alice"))
        self.assertFalse(self.send("New matches").shown)

    def test_supplied_preferences_need_no_followups(self):
        answer = self.send("Find a small adult dog near Oakland, cat-friendly, no allergies.")
        self.assertIn("Saved:", answer.text)
        self.assertIsNone(self.store.get_intake("alice"))

    def test_cancelling_an_intake_keeps_saved_watch(self):
        self.send(EXAMPLE)
        previous = self.store.status("alice")
        self.send("Find a puppy")
        self.send("Cancel search")
        self.assertEqual(self.store.status("alice"), previous)
        self.assertIsNone(self.store.get_intake("alice"))

    def test_unseen_results_from_old_preferences_are_not_shown(self):
        reply(self.store, "alice", "Set watch: any dog in the Bay Area")
        result = self.send(EXAMPLE)
        self.assertEqual(set(result.shown), {"demo-miso", "demo-pepper"})
