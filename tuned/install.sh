#!/bin/sh
# Install the Legion 7a tuned profiles and point power-profiles at them. Run with sudo.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
for p in legion-powersave legion-balanced legion-balanced-battery legion-performance; do
    install -Dm644 "$DIR/$p/tuned.conf" "/etc/tuned/profiles/$p/tuned.conf"
done
sh "$DIR/fit-base.sh" /etc/tuned/profiles  # stock tuned bases where CachyOS's aren't installed
[ -f /etc/tuned/ppd.conf.orig ] || cp /etc/tuned/ppd.conf /etc/tuned/ppd.conf.orig
install -m644 "$DIR/ppd.conf" /etc/tuned/ppd.conf
systemctl restart tuned tuned-ppd
echo "Installed. Original ppd.conf saved as /etc/tuned/ppd.conf.orig"
