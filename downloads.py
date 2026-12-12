"""Serve short-lived PDF downloads for the ASI:One conversation."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from application import downloaded_pdf
from matching import Store


def make_server(store, host, port):
    class Downloads(BaseHTTPRequestHandler):
        def log_request(self, code="-", size="-"):
            # The download URL is a bearer credential.
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            route, _, token = path.rpartition("/")
            if path == "/health":
                self.send(200, b"ok", "text/plain")
                return
            pdf = downloaded_pdf(store, token) if route == "/application" else None
            if pdf is None:
                self.send(404, b"Draft link unavailable. To renew it, say Confirm application in Good Home.",
                          "text/plain; charset=utf-8")
                return
            self.send(200, pdf, "application/pdf", attachment=True)

        def send(self, status, content, content_type, attachment=False):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Robots-Tag", "noindex, nofollow")
            if attachment:
                self.send_header("Content-Disposition", 'attachment; filename="oakland-adoption-draft.pdf"')
            self.end_headers()
            self.wfile.write(content)

    return ThreadingHTTPServer((host, port), Downloads)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Same SQLite path as GOOD_HOME_DB")
    parser.add_argument("--port", type=int, default=8098)
    args = parser.parse_args()
    with make_server(Store(args.db), "127.0.0.1", args.port) as server:
        server.serve_forever()
