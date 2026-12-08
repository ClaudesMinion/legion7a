#!/bin/sh
# Install kbdlight for the current user. Re-run any time; it's safe.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"

mkdir -p "$HOME/.local/bin" "$HOME/.config/systemd/user" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps"
for f in kbdlight kbdlight-gui kbdlightd; do
    chmod +x "$DIR/$f"
    ln -sf "$DIR/$f" "$HOME/.local/bin/$f"
done
sed "s#ExecStart=/usr/bin/kbdlightd#ExecStart=%h/.local/bin/kbdlightd#" "$DIR/kbdlightd.service" > "$HOME/.config/systemd/user/kbdlightd.service"
rm -f "$HOME/.local/share/applications/kbdlight.desktop"
cp "$DIR/legion7a.desktop" "$HOME/.local/share/applications/"
# Your own legion7a.png (kept out of Git) if present, otherwise the bundled SVG.
if [ -f "$DIR/legion7a.png" ]; then
    rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/legion7a.svg"
    for n in 16 22 24 32 48 64 128 256 512; do
        mkdir -p "$HOME/.local/share/icons/hicolor/${n}x${n}/apps"
        python3 -c "from PIL import Image; Image.open('$DIR/legion7a.png').resize(($n,$n), Image.LANCZOS).save('$HOME/.local/share/icons/hicolor/${n}x${n}/apps/legion7a.png')"
    done
else
    cp "$DIR/legion7a.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/"
fi
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable --now kbdlightd.service

if [ ! -f /etc/udev/rules.d/72-legion7a-settings.rules ] && [ ! -f /usr/lib/udev/rules.d/72-legion7a-settings.rules ]; then
    echo
    echo "The system parts (udev rules, tuned profiles) need root. Run:"
    echo "  sudo \"$DIR/system-install.sh\""
    echo "then: systemctl --user restart kbdlightd"
fi
