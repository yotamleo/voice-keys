#!/bin/sh
# Makes the secret and tells Chrome where the bridge is. No root, safe to run again.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
umask 077

[ -s "$here/secret" ] || python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$here/secret"
printf 'http://127.0.0.1:47392/gemini\n' > "$here/url"
printf 'http://127.0.0.1:47392/dots\n' > "$here/url-dots"
chmod 700 "$here/bridge.py"

# Arguments: browser profile directories. Default: Chrome and Chromium.
[ $# -gt 0 ] || set -- "$HOME/.config/google-chrome" "$HOME/.config/chromium"
for profile; do
    [ -d "$profile" ] || continue
    mkdir -p "$profile/NativeMessagingHosts"
    cat > "$profile/NativeMessagingHosts/voice_keys_browser.json" <<EOF
{
  "name": "voice_keys_browser",
  "description": "voice-keys to browser chats",
  "path": "$here/bridge.py",
  "type": "stdio",
  "allowed_origins": ["chrome-extension://ddbofgdakbhbapljnmaalapbgmjhoipf/"]
}
EOF
    echo "installed for $profile"
done
