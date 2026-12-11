#!/bin/bash
# K4NZA: weekly check of the system's program files. Each installed file is
# compared with the checksum recorded when it was installed (dpkg --verify).
# A file that no longer matches, and that nothing is meant to edit, has been
# damaged on the card: the early sign of a failing SD card, often weeks before
# the Pi stops starting. The result is shown on Home (SD card tile).
# Runs at low priority so the feeder isn't slowed down.

out_dir=/var/lib/k4nza
out="$out_dir/filecheck.json"
mkdir -p "$out_dir"
command -v dpkg &> /dev/null || exit 0

start=$(date +%s)
# dpkg -V prints e.g. "??5??????   /usr/lib/x.so" (5 = checksum differs) and
# "??5?????? c /etc/x.conf" for settings files, which are meant to be edited
damaged=$(nice -n 19 ionice -c 3 dpkg --verify 2> /dev/null |
    awk 'substr($1,3,1) == "5" && $2 != "c" { print $NF }' |
    grep -v -E '^/usr/lib/python3[.0-9]*/EXTERNALLY-MANAGED$|^/usr/lib/modprobe\.d/g_ether\.conf$|^/etc/' |
    head -50)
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
