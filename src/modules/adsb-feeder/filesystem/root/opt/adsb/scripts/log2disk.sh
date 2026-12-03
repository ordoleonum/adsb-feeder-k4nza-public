#!/bin/bash
# Save the setup app's log (kept in RAM under /run) to the SD card, compressed.
#
# --on-stop: called each time adsb-setup stops (ExecStopPost). If the app keeps
# crashing and restarting, that would write a file to the card every few
# seconds, so then a small log is only saved when none was saved in the last
# 10 minutes; the rest stays in RAM and goes into the next save. When the Pi
# is shutting down, the log is always saved (RAM is about to be lost).

LOG=/run/adsb-feeder-image.log
LOGDIR=/opt/adsb/logs

[[ -s "$LOG" ]] || exit 0

if [[ "$1" == "--on-stop" && "$(systemctl is-system-running 2> /dev/null)" != "stopping" ]]; then
    if (( $(wc -l < "$LOG") < 2000 )) && [[ -n "$(find "$LOGDIR" -maxdepth 1 -name 'adsb-setup.log.*.zst' -mmin -10 2> /dev/null | head -1)" ]]; then
        exit 0
    fi
fi

TIMESTAMP=$(date +%Y-%m-%d+%H:%M:%S)
mkdir -p "$LOGDIR"
zstd -q "$LOG" -o "$LOGDIR"/adsb-setup.log."$TIMESTAMP".zst
truncate -s 0 "$LOG"
find "$LOGDIR" -name adsb-setup.log.\* -ctime +7 | xargs rm -f
