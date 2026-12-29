"""One key per dictation target. Tap to start and stop, or hold to talk.

KDE owns the keys (KGlobalAccel) and tells this service about press and release,
so it never reads the keyboard and never touches the focused window.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

HOME = Path.home()
CONFIG = HOME / ".config/voice-keys/config.toml"
CHIEFS = HOME / ".himmel/state/cp/chief-target.json"
UNSENT = HOME / ".local/state/voice-keys/unsent.txt"
WAV = Path(os.environ.get("XDG_RUNTIME_DIR", "/run")) / "voice-keys.wav"
NOTE = "(Dictated by voice, may contain recognition mistakes.)"

COMPONENT = "voice_keys"
# Qt key codes of what F14 to F19 produce under the standard Linux key map.
# F13 is left out: it arrives as "Tools", which opens KDE's System Settings.
QT_KEYS = {"F14": 0x010000A7, "F15": 0x010000A8, "F16": 0x010000A9,
           "F17": 0x010000AA, "F18": 0x010000AB, "F19": 0x01000042}


def t3(*args, text=None):
    program = shutil.which("t3") or HOME / ".local/bin/t3"
    message = ["-"] if text else []
    done = subprocess.run([program, "thread", *args, *message], input=text and f"{text}\n\n{NOTE}",
                          text=True, capture_output=True, timeout=60, check=False)
    if done.returncode:
        raise RuntimeError(done.stderr.strip() or f"t3 exited {done.returncode}")
    return done.stdout


def pinned_thread(project):
    """Thread id of the one pinned thread in a project."""
    threads = json.loads(t3("list", "--project", os.path.expanduser(project), "--json"))
    pinned = [thread["threadId"] for thread in threads if thread["pinned"]]
    if len(pinned) != 1:  # t3 does not tell their order in the sidebar, so do not guess
        raise RuntimeError(f"{len(pinned)} pinned threads in {Path(project).name}, pin exactly one")
    return pinned[0]


def himmel_chief(name):
    """Thread id of a registered Himmel chief: a chief's name, or "primary"."""
    chiefs = json.loads(CHIEFS.read_text())["chiefs"]
    live = [c["threadId"] for key, c in chiefs.items()
            if c["state"] == "active" and c["mode"] == "t3"
            and (c.get("primary") if name == "primary" else key == name)]
    if len(live) != 1:
        raise RuntimeError(f"{len(live)} active chiefs match '{name}', expected 1")
    return live[0]


def send_thread(key, text):
    if "thread" in key:  # a fixed id wins, so an existing config keeps its target
        thread = key["thread"]
    elif "himmel_chief" in key:
        thread = himmel_chief(key["himmel_chief"])
    else:
        thread = pinned_thread(key["project"])
    t3("send", thread, text=text)


def send_new_thread(key, text):
    flags = [part for name in ("provider", "model") if name in key for part in (f"--{name}", key[name])]
    t3("start", *flags, os.path.expanduser(key["project"]), text=text)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would drop the words and hand the bearer key to another address."""

    def redirect_request(self, *_):
        return None


def send_webhook(key, text):
    url, secret = (Path(key[name]).expanduser().read_text().strip() for name in ("url_file", "key_file"))
    request = urllib.request.Request(url, json.dumps({"message": f"{text}\n\n{NOTE}"}).encode(), {
        "Authorization": f"Bearer {secret}", "Content-Type": "application/json", "User-Agent": "voice-keys"})
    handlers = [NoRedirect]
    if urllib.parse.urlsplit(url).hostname in ("127.0.0.1", "localhost", "::1"):
        handlers.append(urllib.request.ProxyHandler({}))  # words for this computer stay on it
    urllib.request.build_opener(*handlers).open(request, timeout=30).close()


SEND = {"t3-thread": send_thread, "t3-new-thread": send_new_thread, "webhook": send_webhook}


class VoiceKeys:
    def __init__(self, bus, model, config):
        self.bus = bus
        self.model = model
        self.keys = config["keys"]
        self.hold = config.get("hold_seconds", 0.4)
        self.limit = config.get("max_seconds", 300)
        self.microphone = config.get("microphone")
        self.recorder = None
        self.target = None
        self.started = 0.0
        self.busy = False

    def show(self, icon, text):
        self.bus.call("org.kde.plasmashell", "/org/kde/osdService", "org.kde.osdService",
                      "showText", GLib.Variant("(ss)", (icon, text)), None,
                      Gio.DBusCallFlags.NONE, 1000, None, None)

    def on_signal(self, _bus, _sender, _path, _iface, name, params):
        action = params.unpack()[1]
        if action not in self.keys:
            return
        if name == "globalShortcutPressed":
            self.press(action)
        elif name == "globalShortcutReleased":
            self.release(action)

    def press(self, action):
        if self.keys[action]["type"] == "cancel":
            if self.recorder:
                self.stop()
                WAV.unlink(missing_ok=True)
                self.show("dialog-cancel", "Dictation cancelled")
        elif self.recorder:
            if action == self.target:
                self.finish()
        elif self.busy:
            self.show("view-refresh", "Still sending the last one")
        else:
            self.start(action)

    def release(self, action):
        if self.recorder and action == self.target and time.monotonic() - self.started >= self.hold:
            self.finish()

    def start(self, action):
        self.target = action
        self.started = time.monotonic()
        source = ["--target", self.microphone] if self.microphone else []
        self.recorder = subprocess.Popen(
            ["pw-record", *source, "--rate", "16000", "--channels", "1", "--format", "s16", WAV])
        self.tick(self.recorder)
        GLib.timeout_add(1000, self.tick, self.recorder)

    def tick(self, recorder):
        if recorder is not self.recorder:
            return False
        if recorder.poll() is not None:
            self.recorder = None
            WAV.unlink(missing_ok=True)
            self.show("dialog-error", "The microphone stopped, nothing sent")
            return False
        seconds = int(time.monotonic() - self.started)
        if seconds >= self.limit:
            self.finish(send=False)
            return False
        self.show("audio-input-microphone",
                  f"● {self.keys[self.target]['label']}  {seconds // 60}:{seconds % 60:02}")
        return True

    def stop(self):
        recorder, self.recorder = self.recorder, None
        recorder.send_signal(signal.SIGINT)
        try:
            recorder.wait(timeout=5)
        except subprocess.TimeoutExpired:
            recorder.kill()  # or it would keep listening, and write into the next recording
            recorder.wait()

    def finish(self, send=True):
        self.stop()
        self.busy = True
        self.show("view-refresh", f"{self.keys[self.target]['label']}: writing it down")
        threading.Thread(target=self.deliver, args=(self.target, send), daemon=True).start()

    def deliver(self, target, send):
        key = self.keys[target]
        text = ""
        try:
            text = self.model.recognize(str(WAV)).strip()
            if not text:
                result = ("dialog-warning", "Heard nothing, nothing sent")
            elif not send:
                raise RuntimeError(f"stopped after {self.limit} seconds")
            else:
                SEND[key["type"]](key, text)
                print(f"sent to {target}: {len(text)} characters", flush=True)
                result = ("dialog-ok", f"{key['label']} ✓  {text if len(text) <= 80 else text[:79] + '…'}")
        except Exception as error:  # noqa: BLE001 - whatever failed, the words are kept and shown
            print(f"not sent to {target}: {error}", flush=True)
            result = ("dialog-error", f"{key['label']}: NOT sent, {str(error)[:80]}")
            if text:
                UNSENT.parent.mkdir(parents=True, exist_ok=True)
                UNSENT.touch(mode=0o600)  # never readable by others, not even briefly
                UNSENT.chmod(0o600)
                with UNSENT.open("a") as file:
                    file.write(f"{time.strftime('%F %T')} {target}\n{text}\n\n")
        finally:
            # Also when saving fails, or the keys would stay busy until a restart.
            WAV.unlink(missing_ok=True)
            GLib.idle_add(self.done, result)

    def done(self, result):
        self.busy = False
        self.show(*result)
        return False


def register(bus, keys):
    def call(method, signature, *args, path="/kglobalaccel", interface="org.kde.KGlobalAccel"):
        return bus.call_sync("org.kde.kglobalaccel", path, interface, method,
                             GLib.Variant(signature, args) if args else None, None,
                             Gio.DBusCallFlags.NONE, 5000, None).unpack()

    def action_id(name):
        return [COMPONENT, name, "Voice keys", keys[name]["label"]]

    for name in keys:
        call("doRegister", "(as)", action_id(name))
    path = call("getComponent", "(s)", COMPONENT)[0]
    # An action dropped from the config would otherwise keep its key.
    for old in call("shortcutNames", "()", path=path, interface="org.kde.kglobalaccel.Component")[0]:
        if old not in keys:
            call("unregister", "(ss)", COMPONENT, old)
    for name, key in keys.items():
        code = QT_KEYS[key["key"]]
        # setShortcutKeys reports success even for a key another program holds, so look first.
        taken = [owner[3] for owner in call("getGlobalShortcutsByKey", "(i)", code)[0] if owner[2] != COMPONENT]
        taken += [other for other in keys if other != name and keys[other]["key"] == key["key"]]
        if taken:
            print(f"{key['key']} {name}: ALREADY TAKEN by {taken[0]}", flush=True)
            call("unregister", "(ss)", COMPONENT, name)  # or a key from an earlier config stays live
            continue
        # SetPresent | NoAutoloading: the config file decides, not an earlier registration.
        call("setShortcutKeys", "(asa(ai)u)", action_id(name), [([code, 0, 0, 0],)], 0x2 | 0x4)
        print(f"{key['key']} {name}: ok", flush=True)
    return path


def load_model(config):
    import onnx_asr
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = config.get("threads", 4)
    return onnx_asr.load_model(config.get("model", "nemo-parakeet-tdt-0.6b-v2"), quantization="int8",
                               sess_options=options, providers=["CPUExecutionProvider"])


def main():
    config = tomllib.loads(CONFIG.read_text())
    model = load_model(config)
    if sys.argv[1:] == ["--fetch-model"]:
        return
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    keys = VoiceKeys(bus, model, config)
    path = register(bus, config["keys"])
    bus.signal_subscribe("org.kde.kglobalaccel", "org.kde.kglobalaccel.Component", None, path, None,
                         Gio.DBusSignalFlags.NONE, keys.on_signal)
    print("ready", flush=True)
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
