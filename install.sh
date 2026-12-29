#!/usr/bin/env bash
# Install or update voice-keys for this user. Safe to run again; keeps your config.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
app="$HOME/.local/share/voice-keys"
config="$HOME/.config/voice-keys/config.toml"

[ -d "$app/venv" ] || uv venv --python /usr/bin/python3 --system-site-packages "$app/venv"
uv pip install --quiet --python "$app/venv/bin/python" 'onnx-asr[cpu,hub]==0.13.0'
install -m 644 "$here/voice_keys.py" "$app/voice_keys.py"
install -D -m 644 "$here/voice-keys.service" "$HOME/.config/systemd/user/voice-keys.service"
[ -e "$config" ] || install -D -m 600 "$here/config.example.toml" "$config"

# Download the speech model once; the service itself loads it offline.
"$app/venv/bin/python" "$app/voice_keys.py" --fetch-model

systemctl --user daemon-reload
systemctl --user enable voice-keys.service
systemctl --user restart voice-keys.service
echo "Installed. Your keys: $config"
