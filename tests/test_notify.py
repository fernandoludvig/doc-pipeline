import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from docpipe.notify import send_webhook


def serve(status):
    got = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(status)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}/", got


def test_posts_json():
    url, got = serve(200)
    send_webhook(url, {"doc_id": "a"})
    assert got == [{"doc_id": "a"}]


def test_raises_on_server_error():
    url, _ = serve(500)
    with pytest.raises(Exception):
        send_webhook(url, {"doc_id": "a"})
