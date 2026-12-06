#!/bin/sh
# Root part of the Legion 7a install: permission rules + tuned profiles. Run with sudo.
#
#   sudo ./system-install.sh             udev rules + tuned profiles
#   sudo ./system-install.sh --sudoers   also let the admin group run ryzenadj,
#                                        cpupower and the key remap helper without a password
#                                        (/etc/sudoers.d/legion7a; read it first)
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"

# The admin group: wheel on Arch / Fedora / openSUSE, sudo on Debian / Ubuntu.
if getent group wheel >/dev/null; then GROUP=wheel
elif getent group sudo >/dev/null; then GROUP=sudo
else echo "No wheel or sudo group found" >&2; exit 1; fi

for r in 70-kbdlight.rules 71-legion7a-extreme.rules 72-legion7a-custom.rules; do
    sed "s/wheel/$GROUP/g" "$DIR/$r" > "/etc/udev/rules.d/$r"
    chmod 644 "/etc/udev/rules.d/$r"
done
udevadm control --reload
udevadm trigger --subsystem-match=hidraw --subsystem-match=platform-profile --subsystem-match=firmware-attributes --subsystem-match=hwmon --subsystem-match=drm --subsystem-match=platform --subsystem-match=power_supply --action=add
udevadm settle
sh "$DIR/tuned/install.sh"
# Root helper for the key remap: a root-owned copy, since sudo runs it.
install -Dm755 "$DIR/legion7a-keymap" /usr/local/lib/legion7a/legion7a-keymap

if [ "$1" = "--sudoers" ]; then
    find_tool() {
        for d in /usr/bin /usr/sbin /usr/local/bin /usr/local/sbin; do
            [ -x "$d/$1" ] && { echo "$d/$1"; return 0; }
        done
        echo "$1 not found; install it first" >&2; return 1
    }
    RYZENADJ=$(find_tool ryzenadj)
    CPUPOWER=$(find_tool cpupower)
    TMP=$(mktemp)
    KEYMAP=/usr/local/lib/legion7a/legion7a-keymap
    sed -e "s#^%wheel ALL=(root) NOPASSWD: .*#%$GROUP ALL=(root) NOPASSWD: $RYZENADJ, $CPUPOWER, $KEYMAP#" \
        -e "s/members of wheel/members of $GROUP/" "$DIR/packaging/sudoers.example" > "$TMP"
    if visudo -cf "$TMP" >/dev/null; then
        install -m440 "$TMP" /etc/sudoers.d/legion7a
        echo "Wrote /etc/sudoers.d/legion7a: %$GROUP may run $RYZENADJ, $CPUPOWER and $KEYMAP without a password"
    else
        echo "The sudoers rule did not validate; nothing written" >&2
    fi
    rm -f "$TMP"
fi
echo "Done. Now run (as yourself): systemctl --user restart kbdlightd"
