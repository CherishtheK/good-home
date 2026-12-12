from datetime import date
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from urllib.error import HTTPError
from urllib.request import urlopen
from uuid import uuid4

from pypdf import PdfReader

from application import QUESTIONS, downloaded_pdf, pdf_bytes, store_listings
from conversation import reply
from downloads import make_server
from matching import Dog, Store


class OaklandFeed:
    def snapshot(self, day):
        return (Dog("rescuegroups:1", "Fern", "Oakland", "medium", "adult", None, "",
                    organization="Oakland Animal Services",
                    listing_url="https://www.oaklandanimalservices.org/adopt/animal?animalId=1",
                    photo_url="https://example.org/fern.jpg"),)


class ApplicationFlow(TestCase):
    def test_preview_to_editable_pdf_and_revocation(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "test.sqlite3", lambda: date(2026, 12, 12),
                          fallback=OaklandFeed(), application_url="https://goodhome.example")
            send = lambda text: reply(store, "owner", text)
            send("Set watch: adult dogs within 30 miles of Oakland")
            self.assertIn("Prepare application 1", send("preview Oakland").text)
            self.assertFalse(send("preview").shown)
            self.assertIn("Say `preview oakland`", reply(store, "other-owner", "Prepare application 1").text)
            self.assertIn("Question 1 of 6", send("Prepare application 1").text)
            self.assertIn("Question 1 of 6", send("Confirm application").text)
            self.assertIn("without contact details", send("example@not-real.test").text)
            values = ("I would like a companion for daily walks.", "Fern looks like a good match for quiet walks.",
                      "Inside with me while I work from home.", "Dog bed in the living room.",
                      "Around four hours on office days.", "Two daily walks.")
            for value in values:
                result = send(value).text
            self.assertIn("Review application draft for Fern", result)
            self.assertIn("Find me an adult dog", send("Tell me what you were created to do").text)
            self.assertIn("A walk each morning and evening.", send("Edit answer 6: A walk each morning and evening.").text)
            result = send("Confirm application").text
            token = result.split("/application/")[1].split(")")[0]
            self.assertIsNone(downloaded_pdf(store, uuid4().hex))
            pdf = PdfReader(BytesIO(downloaded_pdf(store, token)))
            fields = pdf.get_fields()
            self.assertEqual(str(fields["Animal IDName"]["/V"]), "Fern")
            self.assertEqual(str(fields[QUESTIONS[-1][1]]["/V"]), "A walk each morning and evening.")
            self.assertFalse(fields["Address"].get("/V"))
            self.assertFalse(fields["Applicant Signature"].get("/V"))
            for annotation in pdf.pages[0]["/Annots"]:
                widget = annotation.get_object()
                if widget.get("/T") in {question[1] for question in QUESTIONS}:
                    self.assertEqual(widget.get("/V"), fields[widget["/T"]]["/V"])
                    self.assertGreater(len(widget["/AP"]["/N"].get_data()), 0)
            with make_server(store, "127.0.0.1", 0) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    url = f"http://127.0.0.1:{server.server_port}/application/{token}"
                    with urlopen(url, timeout=5) as response:
                        self.assertEqual(response.headers.get_content_type(), "application/pdf")
                        self.assertTrue(response.read().startswith(b"%PDF"))
                    with store.connect() as db:
                        db.execute("UPDATE application_downloads SET expires=0 WHERE token=?",
                                   (sha256(token.encode()).hexdigest(),))
                    with self.assertRaises(HTTPError) as expired:
                        urlopen(url, timeout=5)
                    self.assertEqual(expired.exception.code, 404)
                    renewed = send("Confirm application").text.split("/application/")[1].split(")")[0]
                    self.assertIsNotNone(downloaded_pdf(store, renewed))
                    send("Delete application")
                    self.assertIsNone(downloaded_pdf(store, renewed))
                finally:
                    server.shutdown()
                    thread.join()

    def test_natural_search_can_start_during_an_application(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "test.sqlite3", lambda: date(2026, 12, 12),
                          fallback=OaklandFeed(), application_url="https://goodhome.example")
            self.assertIn("Question 1", reply(store, "owner", "Prepare Oakland application: Fern").text)
            search = reply(store, "owner", "Find me an adult dog within 30 miles of Oakland")
            self.assertIn("live with cats", search.text)
            self.assertIn("allergies or shedding", reply(store, "owner", "skip").text)
            self.assertIn("Prepare application 1", reply(store, "owner", "skip").text)

    def test_can_leave_answers_blank(self):
        output = PdfReader(BytesIO(pdf_bytes("Fern", {"0": ""})))
        self.assertFalse(output.get_fields()[QUESTIONS[0][1]].get("/V"))

    def test_wrong_shelter_suggests_an_oakland_choice(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "test.sqlite3", application_url="https://goodhome.example")
            other = Dog("other:1", "Birch", "Oakland", "medium", "adult", None, "",
                        listing_url="https://example.org/adopt/birch")
            store_listings(store, "owner", [other])
            rejected = reply(store, "owner", "Prepare application 1").text
            self.assertIn("Prepare Oakland application: Dog name", rejected)
            store_listings(store, "owner", [other, *OaklandFeed().snapshot(None)])
            mixed = reply(store, "owner", "Prepare application 1").text
            self.assertIn("Fern — `Prepare application 2`", mixed)
            self.assertIn("Question 1 of 6", reply(store, "owner", "Prepare application 2").text)
