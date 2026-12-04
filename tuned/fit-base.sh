#!/bin/sh
# The legion-* tuned profiles build on CachyOS's tuned profiles (include=cachyos-*).
# Where those aren't installed, point each at the stock tuned profile on its
# "# fallback:" line (the first one that exists).
#
#   fit-base.sh DIR   fix the profiles in DIR in place (used by system-install.sh)
#   fit-base.sh       packaged install: if needed, write fixed copies of
#                     /usr/lib/tuned/profiles/legion-* to /etc/tuned/profiles
#                     (tuned prefers /etc), or remove copies no longer needed
set -e
MARK="# legion7a: base profile fitted to this system by fit-base.sh"

have() {
    for d in /etc/tuned/profiles /usr/lib/tuned/profiles /etc/tuned /usr/lib/tuned; do
        [ -f "$d/$1/tuned.conf" ] && return 0
    done
    return 1
}

# Print the profile $1 should include on this system (empty: keep what it has).
pick() {
    base=$(sed -n 's/^include=//p' "$1")
    have "$base" && return 0
    for fb in $(sed -n 's/^# fallback: *\([^(]*\).*/\1/p' "$1"); do
        if have "$fb"; then echo "$fb"; return 0; fi
    done
    echo "warning: $(basename "$(dirname "$1")"): neither $base nor a fallback is installed" >&2
}

fit() {  # $1 = tuned.conf to fix in place
    fb=$(pick "$1")
    [ -n "$fb" ] || return 0
    sed -i "s/^include=.*/include=$fb/" "$1"
    grep -qF "$MARK" "$1" || sed -i "1i $MARK" "$1"
    echo "$(basename "$(dirname "$1")"): using stock tuned profile '$fb'"
}

if [ -n "$1" ]; then
    for f in "$1"/legion-*/tuned.conf; do [ -f "$f" ] && fit "$f"; done
    exit 0
fi

for src in /usr/lib/tuned/profiles/legion-*/tuned.conf; do
    [ -f "$src" ] || continue
    p=$(basename "$(dirname "$src")")
    dst=/etc/tuned/profiles/$p/tuned.conf
    if [ -n "$(pick "$src" 2>/dev/null)" ]; then
        install -Dm644 "$src" "$dst"
        fit "$dst"
    elif [ -f "$dst" ] && grep -qF "$MARK" "$dst"; then
        rm -f "$dst"; rmdir "$(dirname "$dst")" 2>/dev/null || true
    fi
done
