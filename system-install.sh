#!/bin/sh
# Root part of the Legion 7a install: permission rules + tuned profiles. Run with sudo.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
install -m644 "$DIR/70-kbdlight.rules" "$DIR/71-legion7a-extreme.rules" "$DIR/72-legion7a-custom.rules" /etc/udev/rules.d/
udevadm control --reload
udevadm trigger --subsystem-match=hidraw --subsystem-match=platform-profile --subsystem-match=firmware-attributes --subsystem-match=hwmon --action=add
udevadm settle
sh "$DIR/tuned/install.sh"
echo "Done. Now run (as yourself): systemctl --user restart kbdlightd"
