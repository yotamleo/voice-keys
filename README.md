# voice-keys

One keyboard key per chat. Press it, talk, and your words are sent to that chat in the
background. The window you are in, a game or a video, keeps the focus.

- **Tap** to start, tap again to stop and send.
- **Hold** to talk, let go to send.
- **Cancel key** throws the recording away.

It is a one-way drop: the answer appears in the chat, not here. No AI agent sits in
between. Speech becomes text on your own processor, and one command or web request
delivers it. Audio never leaves the computer and is deleted after each dictation.

## You need

- Linux with KDE Plasma 6.8 or newer on Wayland, and PipeWire. Older versions can report a held
  key as released when you press cancel, which would send the recording.
- Python 3.11 or newer with PyGObject, and [uv](https://docs.astral.sh/uv/)
- [T3 Code](https://github.com/pingdotgg/t3code) for the thread targets
- Keys that send F14 to F19, for example remapped in Keychron Launcher or VIA

Built and used on CachyOS. The service keeps about 1 GB of memory in use
so that the speech model is ready at once.

## Install

    git clone https://github.com/yotamleo/voice-keys
    cd voice-keys
    ./install.sh

This needs no root and does not read your keyboard: KDE reports the presses. Then put your
project's folder in `~/.config/voice-keys/config.toml` and restart:

    systemctl --user restart voice-keys

From then on F14 sends to the thread you pinned in that project, F16 starts a new thread
and F19 cancels. Run `./install.sh` again to update. It keeps your config.

## Choose where a key sends

Each `[keys.<name>]` table is one key. [config.example.toml](config.example.toml) shows
all of them.

| `type` | Sends to | Settings |
|---|---|---|
| `t3-new-thread` | A new T3 Code thread every time | `project`, optional `provider` and `model` |
| `t3-thread` | An existing T3 Code thread | `project`, `thread` or `himmel_chief` |
| `webhook` | Grok Bot, Gemini or Dots in your browser, or any service that takes the same request | `url_file`, `key_file` |
| `cancel` | Nothing, drops the recording | |

### The pinned thread, or a fixed one

With `project`, the key sends to the thread you have pinned in that T3 Code project. To
send somewhere else, pin another thread instead; nothing needs a restart. Pin exactly one:
with none or several, nothing is sent and your words are kept.

To always send to the same thread, replace the `project` line with its id:

    thread = "00000000-0000-0000-0000-000000000000"

`t3 thread list --project <path>` prints the ids.

### Only for Himmel users: the chief

[Himmel](https://github.com/yotamleo-org/Himmel) keeps a list of its running chiefs, and
a chief's thread changes over time. This key looks the thread up on every dictation. It replaces the
`[keys.pinned]` table, since a key can have only one target:

    [keys.chief]
    key = "F14"
    label = "Chief"
    type = "t3-thread"
    himmel_chief = "primary"

To send to another registered chief, use its name instead of `primary`. The names are in
the list:

    jq '.chiefs | keys' ~/.himmel/state/cp/chief-target.json

### Grok Bot

1. Ask your Grok Bot for a routine with a webhook trigger, with an instruction such as
   "Treat the message in the webhook as something I just said to you."
2. Open the routine. Its Webhook section shows a URL and a key.
3. Save each in its own file, readable only by you:

       install -m 600 /dev/null ~/.config/voice-keys/grok-url
       install -m 600 /dev/null ~/.config/voice-keys/grok-key

   Then paste the URL and the key into them with an editor.
4. Add the `[keys.grok]` table from the example.

The key sends `{"message": "<your words>"}` with an `Authorization: Bearer` header. A ✓
means Grok accepted the message, not that the routine has finished.

### Gemini and Dots

These have no direct way in, so a small Chrome extension puts your words into the chat tab
you have pinned, in the background. Setup and how to change the conversation are in
[browser-chats](browser-chats/README.md).

## Good to know

- **F13** is not offered: Linux reports it as "Tools", KDE's key for System Settings.
- **The config decides the keys.** A key changed in System Settings is set back at the next start.
- **Languages:** the default model is English. The `-v3` model covers 25 European languages.
  After changing `model`, run `./install.sh` again: the service itself never downloads.
- **Words that could not be sent**, or that ran past the time limit, are kept in `~/.local/state/voice-keys/unsent.txt`.
- **Problems:** `journalctl --user -u voice-keys`. A key that says "ALREADY TAKEN" belongs to another shortcut.

## Remove

    systemctl --user disable --now voice-keys
    rm -r ~/.local/share/voice-keys ~/.config/voice-keys ~/.config/systemd/user/voice-keys.service

## Test

    python3 -m unittest

The browser part has [its own test](browser-chats/README.md#test).

MIT licence.
