"""python3 -m unittest: what each key sends, and what happens when sending fails."""
import http.server
import json
import subprocess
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
        args, text = self.t3_call({"type": "t3-thread", "thread": "abc", "himmel_chief": "ignored"})
        self.assertEqual(args, ["thread", "send", "abc", "-"])
        self.assertTrue(text.startswith("hello\n"))

    def test_pinned_thread(self):
        key = {"type": "t3-thread", "project": "/code/app"}
        for pins, sent in (([True, False], True), ([False, False], False), ([True, True], False)):
            threads = json.dumps([{"threadId": f"t{n}", "pinned": pin} for n, pin in enumerate(pins)])
            with mock.patch.object(vk.subprocess, "run",
                                   return_value=mock.Mock(returncode=0, stdout=threads)) as run:
                if sent:
                    vk.send_thread(key, "hello")
                    self.assertEqual(run.call_args.args[0][1:], ["thread", "send", "t0", "-"])
                else:
                    with self.assertRaisesRegex(RuntimeError, "pinned threads in app"):
                        vk.send_thread(key, "hello")
                    self.assertEqual(run.call_count, 1)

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
                self.send_response({"/refuse": 401, "/moved": 302}.get(self.path, 200))
                self.send_header("Location", "/ok")
                self.end_headers()

            def do_GET(self):
                self.send_response(200)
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
        with mock.patch.dict("os.environ", http_proxy="http://127.0.0.1:9", no_proxy=""):
            vk.send_webhook(key, "hello")  # a proxy would see the words and the key
        self.assertEqual(got["auth"], "Bearer s3cret")
        self.assertTrue(got["body"]["message"].startswith("hello"))
        for path in ("refuse", "moved"):  # a redirect would lose the words and leak the key
            url.write_text(f"http://127.0.0.1:{server.server_port}/{path}\n")
            with self.assertRaises(OSError):
                vk.send_webhook(key, "hello")

    def failed_send(self, unsent):
        config = {"keys": {"a": {"type": "t3-thread", "label": "A", "thread": "abc"}}}
        model = mock.Mock(recognize=lambda path: " keep these words ")
        with mock.patch.object(vk, "UNSENT", unsent), \
                mock.patch.object(vk, "WAV", self.tmp / "none.wav"), \
                mock.patch.object(vk.GLib, "idle_add") as shown, \
                mock.patch.dict(vk.SEND, {"t3-thread": mock.Mock(side_effect=RuntimeError("no T3"))}):
            keys = vk.VoiceKeys(mock.Mock(), model, config)
            keys.busy = True
            try:
                keys.deliver("a", True)
            except OSError:
                pass
        done, result = shown.call_args.args
        self.assertIn("NOT sent", result[1])
        done(result)
        self.assertFalse(keys.busy)

    def test_failed_send_keeps_the_text(self):
        unsent = self.tmp / "unsent"
        self.failed_send(unsent)
        self.assertIn("keep these words", unsent.read_text())
        self.assertEqual(unsent.stat().st_mode & 0o777, 0o600)

    def test_unsaved_text_still_frees_the_keys(self):
        (self.tmp / "file").touch()
        self.failed_send(self.tmp / "file" / "unsent")

    def test_stopped_microphone_leaves_no_recording(self):
        wav = self.tmp / "wav"
        wav.touch()
        keys = vk.VoiceKeys(mock.Mock(), None, {"keys": {}})
        keys.recorder = mock.Mock(poll=lambda: 1)
        with mock.patch.object(vk, "WAV", wav):
            keys.tick(keys.recorder)
        self.assertFalse(wav.exists())

    def test_stuck_recorder_is_killed(self):
        keys = vk.VoiceKeys(mock.Mock(), None, {"keys": {}})
        with subprocess.Popen(["sh", "-c", "trap '' INT; echo; while :; do sleep 0.1; done"],
                              stdout=subprocess.PIPE) as recorder:
            self.addCleanup(recorder.wait)
            threading.Timer(3, recorder.kill).start()  # so a failure ends too
            recorder.stdout.readline()  # it ignores SIGINT from here on
            wait = recorder.wait
            recorder.wait = lambda timeout=None: wait(timeout and 0.3)
            keys.recorder = recorder
            keys.stop()
            self.assertIsNotNone(recorder.returncode)

    def test_one_key_for_two_actions_is_refused(self):
        bus = mock.Mock()
        bus.call_sync.return_value.unpack.return_value = [[]]
        keys = {name: {"key": "F19", "label": name} for name in ("cancel", "chat")}
        with mock.patch("builtins.print") as said:
            vk.register(bus, keys)
        self.assertNotIn(": ok", str(said.call_args_list))
        methods = [c.args[3] for c in bus.call_sync.call_args_list]
        self.assertEqual(methods.count("unregister"), 2)


if __name__ == "__main__":
    unittest.main()
