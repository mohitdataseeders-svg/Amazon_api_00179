"""Local stand-in for api.scrape.do: serves saved pages so the full API can be tested offline.
Run: python tests/mock_scrapedo.py   (port 8765), then set SCRAPEDO_BASE=http://127.0.0.1:8765/ in .env"""
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs, unquote

HERE = os.path.join(os.path.dirname(__file__), "samples")


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        q = parse_qs(urlparse(self.path).query)
        target = unquote(q.get("url", [""])[0])
        if "aodAjaxMain" in target:
            f = "aod_fixture.html"
        elif "/dp/B0CWP7M17B" in target:
            f = "sample_B0CWP7M17B.html"
        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"<html><title>Page Not Found</title>Dogs of Amazon</html>")
            return
        body = open(os.path.join(HERE, f), "rb").read()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8765), H).serve_forever()
