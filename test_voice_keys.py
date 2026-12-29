"""python3 -m unittest: what each key sends, and what happens when sending fails."""
import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import voice_keys as vk


class Sending(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def t3_call(self, key, text="hello"):
        with mock.patch.object(vk.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            vk.SEND[key["type"]](key, text)
        return run.call_args.args[0][1:], run.call_args.kwargs["input"]

    def test_fixed_thread(self):
        args, text = self.t3_call({"type": "t3-thread", "thread": "abc"})
        self.assertEqual(args, ["thread", "send", "abc", "-"])
        self.assertTrue(text.startswith("hello\n"))

    def test_new_thread(self):
        args, _ = self.t3_call({"type": "t3-new-thread", "project": "/p", "provider": "x", "model": "m"})
        self.assertEqual(args, ["thread", "start", "--provider", "x", "--model", "m", "/p", "-"])

    def test_himmel_chief(self):
        def chief(thread, state="active", primary=False):
            return {"threadId": thread, "state": state, "mode": "t3", "primary": primary}
        registry = self.tmp / "chiefs.json"
        registry.write_text(json.dumps({"chiefs": {
            "old": chief("t0", "retired", True), "main": chief("t1", primary=True), "side": chief("t2")}}))
        with mock.patch.object(vk, "CHIEFS", registry):
            self.assertEqual(vk.himmel_chief("primary"), "t1")
            self.assertEqual(vk.himmel_chief("side"), "t2")
            with self.assertRaises(RuntimeError):
                vk.himmel_chief("old")

    def test_webhook(self):
        got = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.update(auth=self.headers["Authorization"],
                           body=json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(401 if self.path == "/refuse" else 200)
                self.end_headers()

            def log_message(self, *_):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url, secret = self.tmp / "url", self.tmp / "key"
        secret.write_text("s3cret\n")
        key = {"url_file": str(url), "key_file": str(secret)}
        url.write_text(f"http://127.0.0.1:{server.server_port}/ok\n")
        vk.send_webhook(key, "hello")
        self.assertEqual(got["auth"], "Bearer s3cret")
        self.assertTrue(got["body"]["message"].startswith("hello"))
        url.write_text(f"http://127.0.0.1:{server.server_port}/refuse\n")
        with self.assertRaises(OSError):
            vk.send_webhook(key, "hello")

    def test_failed_send_keeps_the_text(self):
        config = {"keys": {"a": {"type": "t3-thread", "label": "A", "thread": "abc"}}}
        model = mock.Mock(recognize=lambda path: " keep these words ")
        with mock.patch.object(vk, "UNSENT", self.tmp / "unsent"), \
                mock.patch.object(vk, "WAV", self.tmp / "none.wav"), \
                mock.patch.object(vk.GLib, "idle_add") as shown, \
                mock.patch.dict(vk.SEND, {"t3-thread": mock.Mock(side_effect=RuntimeError("no T3"))}):
            vk.VoiceKeys(None, model, config).deliver("a", True)
        self.assertIn("keep these words", (self.tmp / "unsent").read_text())
        self.assertIn("NOT sent", shown.call_args.args[1][1])


if __name__ == "__main__":
    unittest.main()
