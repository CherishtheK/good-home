import email
import socketserver
import threading
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from email_digest import send_once
from matching import Dog, Store, Watch


class LocalMailHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 Good Home test mail sink\r\n")
        while line := self.rfile.readline():
            verb = line.split()[0].upper()
            if verb == b"DATA":
                self.wfile.write(b"354 End with a dot\r\n")
                payload = []
                while (body_line := self.rfile.readline()) not in {b".\r\n", b""}:
                    payload.append(body_line[1:] if body_line.startswith(b"..") else body_line)
                self.server.messages.append(email.message_from_bytes(b"".join(payload), policy=email.policy.default))
                self.wfile.write(b"250 accepted\r\n")
            elif verb == b"QUIT":
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"250 ok\r\n")


class Feed:
    def snapshot(self, _day):
        return (Dog(
            "eastbay:32", "Maple", "Oakland", "small", "adult", None, "Terrier",
            organization="East Bay SPCA",
            listing_url="https://eastbayspca.org/adopt#32",
            photo_url="https://eastbayspca.org/wp-content/uploads/maple.jpg",
        ),)


class EmailDigest(TestCase):
    def test_smtp_delivery_and_no_resend(self):
        with TemporaryDirectory() as directory, socketserver.TCPServer(("127.0.0.1", 0), LocalMailHandler) as server:
            server.messages = []
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                store = Store(Path(directory) / "test.sqlite3", lambda: date(2026, 12, 12), fallback=Feed())
                config = {
                    "GOOD_HOME_DIGEST_TO": "test@example.invalid",
                    "GOOD_HOME_DIGEST_FROM": "good-home@example.invalid",
                    "GOOD_HOME_SMTP_HOST": "127.0.0.1",
                    "GOOD_HOME_SMTP_PORT": str(server.server_address[1]),
                    "GOOD_HOME_SMTP_MODE": "local",
                }
                self.assertEqual(send_once(store, Watch(age="adult"), config), 1)
                self.assertEqual(send_once(store, Watch(age="adult"), config), 0)
                self.assertEqual(len(server.messages), 1)
                message = server.messages[0]
                self.assertIn("Maple", message.get_body(("plain",)).get_content())
                html = message.get_body(("html",)).get_content()
                self.assertIn('src="https://eastbayspca.org/wp-content/uploads/maple.jpg"', html)
                self.assertIn('href="https://eastbayspca.org/adopt#32"', html)
            finally:
                server.shutdown()
                thread.join()
