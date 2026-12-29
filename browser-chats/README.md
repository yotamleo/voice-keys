# Gemini and Dots, in your own browser

Neither web chat has a direct way in for a dictated message, so a small Chrome extension
puts your words into the chat tab you already have open and presses send. The tab stays in
the background and no window is raised.

    key press -> voice-keys -> bridge.py (this computer only) -> extension -> your chat tab

There is no AI agent in it, and it collects no answers. It sends one message for each time you
dictate, and never on its own.

## Set up

1. Run `./install.sh` in this folder. It makes a secret and tells Chrome and Chromium
   where the bridge is. For another profile folder, pass its path.
2. Open `chrome://extensions`, turn on Developer mode, choose "Load unpacked" and pick
   the `extension` folder. Chrome runs it from there, so do not move the folder afterwards.
3. Sign in to the chat, open the conversation you want and pin its tab.
4. Add the keys to `~/.config/voice-keys/config.toml`, with the path of this folder:

       [keys.gemini]
       key = "F18"
       label = "Gemini"
       type = "webhook"
       url_file = "~/voice-keys/browser-chats/url"
       key_file = "~/voice-keys/browser-chats/secret"

       [keys.dots]
       key = "F17"
       label = "Dots"
       type = "webhook"
       url_file = "~/voice-keys/browser-chats/url-dots"
       key_file = "~/voice-keys/browser-chats/secret"

5. `systemctl --user restart voice-keys`

## Change which conversation gets the message

Messages go to the **pinned** tab, into whatever conversation it shows. Start a new chat
in that tab, or pin another one, and the next message goes there. Without a pinned tab the
first open tab of that site is used. With no tab at all, Gemini is opened in the
background; Dots is refused, because each dot has its own address.

To change the key, edit `key` in the config and restart voice-keys.

## When it does not send

The overlay shows "NOT sent" with the reason, and your words are kept in
`~/.local/state/voice-keys/unsent.txt`.

| Reason | What to do |
|---|---|
| box already holds a draft | Send or clear the text in the chat box. Your typed draft is never touched or sent. A file attached with no text goes along with your words. |
| box did not take the text | Something else changed the box at the same time, such as typing or the site's own dictation. |
| Chrome froze the tab | Click the chat tab once, then dictate again. |
| No send button | The chat is still answering, or the site changed its page. |
| Signed out, or No Dots tab is open | Sign in, or open the chat. |
| Connection refused | Chrome is closed, or the extension is off. |
| Sent, but unconfirmed | Look in the chat before you send it again. |

A redesign of either site can break this. What the extension looks for on each page is in
the `SITES` table at the top of [background.js](extension/background.js). After an edit,
click the reload arrow on the extension in `chrome://extensions`.

## What it can reach

- Only gemini.google.com and chatgpt.com. It does not read your cookies or passwords.
- The bridge listens on this computer only, needs the secret, and refuses web pages.
- If the voice-keys service runs with an HTTP proxy set, add `127.0.0.1` to its `no_proxy`.
  Otherwise your words and the secret go to the proxy.

## Remove

Remove the extension in `chrome://extensions`, delete the two tables from the config, and
delete `NativeMessagingHosts/voice_keys_browser.json` from `~/.config/google-chrome` and
`~/.config/chromium`.

## Test

    node test.mjs gemini
    node test.mjs dots

Each starts a throwaway headless Chromium against a local copy of the page's structure.
Nothing is sent to the real sites.
