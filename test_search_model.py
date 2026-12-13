"""Regression coverage for the optional OpenAI search path."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from conversation import reply
from matching import Store
from search_model import FIELDS, OpenAISearch, read_key, request_interpretation


def model_reply(**updates):
    return dict.fromkeys(FIELDS) | {"intent": "search", "whole_bay_area": False, "skip": False} | updates


class SearchModelIntegration(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        self.store = Store(self.path / "good-home.sqlite3", application_url="https://example.test")

    def test_natural_multilingual_request_then_distance_clarification(self):
        interpret = MagicMock(return_value=model_reply(city="Milpitas", age="adult_or_senior",
                                                       travel_minutes=20, cats=True, allergy=False))
        result = reply(self.store, "user", "我住 Milpitas，想找个不是幼犬的，家里有猫，最多开20分钟。", interpret)
        self.assertIn("Milpitas", result.text)
        self.assertIn("20 分钟", result.text)
        self.assertIsNone(self.store.status("user"))
        self.assertEqual(interpret.call_count, 1)
        result = reply(self.store, "user", "10 miles", interpret)
        self.assertIn("within 10 miles of Milpitas", result.text)
        watch, _ = self.store.status("user")
        self.assertTrue(watch.cats)
        self.assertEqual(watch.age, "adult_or_senior")
        self.assertEqual(interpret.call_count, 1)

    def test_model_rejected_distance_inference_for_travel_time(self):
        interpret = MagicMock(return_value=model_reply(city="Oakland", radius_miles=20))
        result = reply(self.store, "user", "Oakland 20min", interpret)
        self.assertIn("20 minutes", result.text)
        self.assertIsNone(self.store.status("user"))

    def test_use_model_on_unrecognized_followup_without_resetting_preferences(self):
        reply(self.store, "user", "Find me an adult cat-friendly dog")
        interpret = MagicMock(return_value=model_reply(intent="answer", city="Milpitas"))
        result = reply(self.store, "user", "Mulpitas", interpret)
        interpret.assert_called_with("Mulpitas", "location")
        self.assertIn("allergies", result.text)
        status = reply(self.store, "user", "No", interpret)
        self.assertIn("within 30 miles of Milpitas", status.text)
        self.assertIn("confirmed cat-friendly", status.text)
        self.assertEqual(self.store.status("user")[0].age, "adult")

    def test_application_and_explicit_commands_never_call_model(self):
        interpret = MagicMock()
        reply(self.store, "user", "Set watch: adult dog near Oakland", interpret)
        reply(self.store, "user", "Preview", interpret)
        reply(self.store, "user", "Prepare Oakland application: Tura", interpret)
        result = reply(self.store, "user", "I want a companion for daily walks.", interpret)
        self.assertIn("Question 2", result.text)
        interpret.assert_not_called()

    def test_http_failure_uses_existing_rules(self):
        key = self.path / "openai.key"
        key.write_text("test-only")
        key.chmod(0o600)
        with patch.dict("os.environ", {"OPENAI_API_KEY": ""}), patch(
            "search_model.request_interpretation",
            side_effect=HTTPError("https://api.openai.com", 429, "test", None, None),
        ):
            with self.assertLogs("search_model", level="WARNING"):
                result = reply(self.store, "user", "Find me an adult dog near Milpitas", OpenAISearch(key))
        self.assertIn("live with cats", result.text)

    def test_ignores_keys_readable_by_other_accounts(self):
        path = self.path / "openai.key"
        path.write_text("test-only")
        path.chmod(0o644)
        with patch.dict("os.environ", {"OPENAI_API_KEY": ""}):
            self.assertFalse(read_key(path))
            path.chmod(0o600)
            self.assertEqual(read_key(path), "test-only")

    @patch("search_model.build_opener")
    def test_request_has_typed_output_and_no_application_history(self, build):
        fields = model_reply(city="Oakland", age="adult", radius_miles=15)
        response = build.return_value.open.return_value.__enter__.return_value
        response.read.return_value = json.dumps({"status": "completed", "output": [
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps(fields)}]},
        ]})
        result = request_interpretation("test-only", "gpt-5.4-mini", "Oakland, 15 miles, adult dog me@example.com")
        self.assertEqual(result, fields)
        request = build.return_value.open.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(body["text"]["format"]["type"], "json_schema")
        self.assertFalse(body["store"])
        self.assertNotIn("me@example.com", body["input"])
        fields["city"] = "Atlantis"
        response.read.return_value = json.dumps({"status": "completed", "output": [
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps(fields)}]},
        ]})
        self.assertIsNone(request_interpretation("test-only", "gpt-5.4-mini", "Atlantis"))
