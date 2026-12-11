#!/bin/bash
# K4NZA: weekly check of the system's program files. Each installed file is
# compared with the checksum recorded when it was installed (dpkg --verify).
# A file that no longer matches, and that nothing is meant to edit, has been
# damaged on the card: the early sign of a failing SD card, often weeks before
# the Pi stops starting. The result is shown on Home (SD card tile).
# Runs at low priority so the feeder isn't slowed down. Never runs while
# packages are being installed (files are being replaced then), and every file
# it flags is checked a second time before it is reported.

out_dir=/var/lib/k4nza
out="$out_dir/filecheck.json"
status=/var/lib/dpkg/status
mkdir -p "$out_dir"
command -v dpkg &> /dev/null || exit 0

installing() {
    pgrep -x 'apt|apt-get|dpkg|unattended-upgr|aptitude' &> /dev/null
}

wait_for_installs() {
    # wait up to 2 hours for an install or update to finish, then 2 quiet minutes
    for _ in $(seq 1 240); do
        if ! installing; then
            sleep 120
            installing || return 0
        fi
        sleep 30
    done
    echo "file check: packages still being installed after 2 hours, skipping"
    exit 0
}

# files that changed: "??5??????   /usr/lib/x.so" (5 = checksum differs);
# settings files ("c") and /etc are meant to be edited
changed_files() {
    nice -n 19 ionice -c 3 dpkg --verify "$@" 2> /dev/null |
        awk 'substr($1,3,1) == "5" && $2 != "c" { print $NF }' |
        grep -v -E '^/usr/lib/python3[.0-9]*/EXTERNALLY-MANAGED$|^/usr/lib/modprobe\.d/g_ether\.conf$|^/etc/'
}

start=$(date +%s)
damaged=""
for _ in 1 2 3; do
    wait_for_installs
    before=$(stat -c %Y "$status")
    damaged=$(changed_files)
    # an install during the check: start over
    [[ $(stat -c %Y "$status") == "$before" ]] && ! installing && break
    damaged=""
    echo "file check: packages changed during the check, starting over"
done

# check every flagged file again, a few minutes later, against its own package
if [[ -n "$damaged" ]]; then
    sleep 300
    wait_for_installs
    confirmed=""
    while IFS= read -r f; do
        pkg=$(dpkg -S "$f" 2> /dev/null | head -1 | cut -d: -f1)
        [[ -z "$pkg" ]] && continue
        if changed_files "$pkg" | grep -qxF "$f"; then
            confirmed+="$f"$'\n'
        fi
    done <<< "$damaged"
    damaged=$(printf '%s' "$confirmed" | head -50)
fi
count=0
[[ -n "$damaged" ]] && count=$(printf '%s\n' "$damaged" | wc -l)

python3 - "$out" "$start" "$count" "$damaged" << 'PY'
import json, os, sys, time
out, start, count, damaged = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
data = {"epoch": int(time.time()), "seconds": int(time.time()) - start, "count": count,
        "files": [f for f in damaged.splitlines() if f]}
tmp = out + ".tmp"
with open(tmp, "w") as f:
    json.dump(data, f)
os.replace(tmp, out)
PY
echo "file check: $count damaged file(s)"
[[ $count -gt 0 ]] && printf '%s\n' "$damaged"
exit 0
