#!/bin/bash
# K4NZA: turn off the Pi 5's SD card command queuing (CQE). With A2-rated cards,
# especially budget ones, the Pi 5 uses this fast mode, and it has been linked to
# data on the card going bad after it was written. A feeder doesn't need the speed.
# Takes effect at the next reboot. Run from the image build and from every
# feeder update; safe to run again.

cfg=/boot/firmware/config.txt
[[ -f "$cfg" ]] || exit 0
grep -q '^dtparam=sd_cqe=off' "$cfg" && exit 0

# own [pi5] section at the end, then back to [all] so later lines are unaffected
printf '\n# K4NZA: SD card command queuing off (avoids card corruption)\n[pi5]\ndtparam=sd_cqe=off\n[all]\n' >> "$cfg"
echo "SD card command queuing off (next reboot)"
exit 0
