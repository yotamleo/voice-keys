#!/usr/bin/env python3
"""Native messaging host: Chrome starts it, voice-keys POSTs to it on loopback.

It exists only while Chrome runs with the extension, so a closed Chrome is a
refused connection and voice-keys keeps the text.
"""
import hmac
import json
import os
import struct
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 47392
SECRET = (Path(__file__).resolve().parent / "secret").read_text().strip()
if not SECRET:
    sys.exit("secret file is empty")

turn = threading.Lock()  # one message at a time
waiting = {}
last_id = 0


def read_chrome():
    while len(head := sys.stdin.buffer.read(4)) == 4:
        reply = json.loads(sys.stdin.buffer.read(struct.unpack("=I", head)[0]))
        if slot := waiting.get(reply["id"]):
            slot[1] = reply["error"]
            slot[0].set()
    os._exit(0)  # Chrome closed the pipe


def hand_over(target, message):
    """None once the chat shows the message, else why not."""
    global last_id
    with turn:
        last_id += 1
        slot = waiting[last_id] = [threading.Event(), None]
        data = json.dumps({"id": last_id, "target": target, "message": message}).encode()
        sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
        sys.stdout.buffer.flush()
        answered = slot[0].wait(25)
        del waiting[last_id]
    return slot[1] if answered else f"No answer from Chrome, check {target.title()}"


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def do_POST(self):
        # Browsers always put Origin on a cross-site POST; voice-keys never does.
        if "Origin" in self.headers:
            return self.answer(403, "Web pages may not send")
        given = self.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(given, f"Bearer {SECRET}".encode()):
            return self.answer(401, "Wrong key")
        if self.path not in ("/gemini", "/dots"):
            return self.answer(404, "Unknown target")
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 100_000:
                raise ValueError
            message = json.loads(self.rfile.read(length))["message"]
            if not isinstance(message, str) or not message.strip():
                raise ValueError
        except (TypeError, ValueError, KeyError):
            return self.answer(400, "Bad request")
        error = hand_over(self.path[1:], message)
        self.answer(502 if error else 200, error or "OK")

    def answer(self, status, reason):
        # voice-keys shows the reason phrase in its "NOT sent" popup.
        self.send_response(status, reason.encode("ascii", "replace").decode().replace("\n", " "))
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    read_chrome()
