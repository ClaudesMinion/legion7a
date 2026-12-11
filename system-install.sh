#!/bin/sh
# Root part of the Legion 7a install: permission rules + tuned profiles. Run with sudo.
#
#   sudo ./system-install.sh               udev rules, tuned profiles, and passwordless
#                                          settings changes for the admin group:
#                                          /etc/sudoers.d/legion7a (ryzenadj, cpupower,
#                                          scxctl, the key remap, Windows restart,
#                                          fan and Wi-Fi helpers) and a polkit
#                                          rule for the CPU scheduler
#   sudo ./system-install.sh --no-sudoers  the same without the sudoers and polkit rules
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"

# The admin group: wheel on Arch / Fedora / openSUSE, sudo on Debian / Ubuntu.
if getent group wheel >/dev/null; then GROUP=wheel
elif getent group sudo >/dev/null; then GROUP=sudo
else echo "No wheel or sudo group found" >&2; exit 1; fi

rm -f /etc/udev/rules.d/72-legion7a-custom.rules  # its old name
for r in 70-kbdlight.rules 71-legion7a-extreme.rules 72-legion7a-settings.rules; do
    sed "s/wheel/$GROUP/g" "$DIR/$r" > "/etc/udev/rules.d/$r"
    chmod 644 "/etc/udev/rules.d/$r"
done
udevadm control --reload
udevadm trigger --subsystem-match=hidraw --subsystem-match=platform-profile --subsystem-match=firmware-attributes --subsystem-match=hwmon --subsystem-match=drm --subsystem-match=platform --subsystem-match=power_supply --action=add
udevadm settle
sh "$DIR/tuned/install.sh"
# Root helpers for the key remap, Restart into Windows, the right fan and Wi-Fi power saving: root-owned copies,
# since sudo runs them.
install -Dm755 "$DIR/legion7a-keymap" /usr/local/lib/legion7a/legion7a-keymap
install -Dm755 "$DIR/legion7a-bootnext" /usr/local/lib/legion7a/legion7a-bootnext
install -Dm755 "$DIR/legion7a-fan" /usr/local/lib/legion7a/legion7a-fan
install -Dm755 "$DIR/legion7a-wifi" /usr/local/lib/legion7a/legion7a-wifi

if [ "$1" != "--no-sudoers" ]; then
    find_tool() {
        for d in /usr/bin /usr/sbin /usr/local/bin /usr/local/sbin; do
            [ -x "$d/$1" ] && { echo "$d/$1"; return 0; }
        done
        echo "$1 not found; install it first" >&2; return 1
    }
    TOOLS="$(find_tool ryzenadj), $(find_tool cpupower), /usr/local/lib/legion7a/legion7a-keymap, /usr/local/lib/legion7a/legion7a-bootnext, /usr/local/lib/legion7a/legion7a-fan, /usr/local/lib/legion7a/legion7a-wifi"
    SCXCTL=$(find_tool scxctl 2>/dev/null) && TOOLS="$TOOLS, $SCXCTL"
    TMP=$(mktemp)
    sed -e "s#^%wheel ALL=(root) NOPASSWD: .*#%$GROUP ALL=(root) NOPASSWD: $TOOLS#" \
        -e "s/members of wheel/members of $GROUP/" "$DIR/packaging/sudoers.example" > "$TMP"
    if visudo -cf "$TMP" >/dev/null; then
        install -m440 "$TMP" /etc/sudoers.d/legion7a
        echo "Wrote /etc/sudoers.d/legion7a: %$GROUP may run $TOOLS without a password"
    else
        echo "The sudoers rule did not validate; nothing written" >&2
    fi
    rm -f "$TMP"
    if [ -d /etc/polkit-1/rules.d ]; then
        sed "s/\"wheel\"/\"$GROUP\"/" "$DIR/packaging/50-legion7a.rules" > /etc/polkit-1/rules.d/50-legion7a.rules
        chmod 644 /etc/polkit-1/rules.d/50-legion7a.rules
        echo "Wrote /etc/polkit-1/rules.d/50-legion7a.rules: %$GROUP may switch the CPU scheduler without a password"
    fi
fi
echo "Done. Now run (as yourself): systemctl --user restart kbdlightd"
