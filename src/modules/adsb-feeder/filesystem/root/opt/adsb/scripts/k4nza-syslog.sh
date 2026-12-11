#!/bin/bash
# K4NZA: keep a small system log on the card. The full system log lives in
# memory only (to spare the card) and is lost when the Pi hangs or loses power,
# which is exactly when it's needed. This saves just the warnings and errors
# from the kernel (SD card, WiFi, memory), from systemd and from the network
# services, plus a one-line status every 30 minutes, so the last minutes
# before a hang can be read later, even from the card in a PC.
# Two files of at most 1 MB each: /var/log/k4nza/system.log and system.log.1

dir=/var/log/k4nza
log="$dir/system.log"
max=$((1024 * 1024))
mkdir -p "$dir"

rotate() {
    if [[ -f "$log" ]] && (($(stat -c %s "$log") > max)); then
        mv -f "$log" "$log.1"
    fi
}

status() {
    local mem load temp
    mem=$(awk '/MemAvailable/ {a=$2} /SwapTotal/ {t=$2} /SwapFree/ {f=$2} END {printf "mem free %d MB, swap used %d MB", a/1024, (t-f)/1024}' /proc/meminfo)
    load=$(cut -d' ' -f1-3 /proc/loadavg)
    temp=$(awk '{printf "%.0f C", $1/1000}' /sys/class/thermal/thermal_zone0/temp 2> /dev/null)
    echo "$(date '+%F %T') status: up $(awk '{printf "%.1f h", $1/3600}' /proc/uptime), load $load, $mem, cpu $temp"
}

rotate
{
    echo "$(date '+%F %T') ===== started (boot $(cat /proc/sys/kernel/random/boot_id 2> /dev/null | cut -c1-8)) ====="
    status
} >> "$log"

(
    while sleep 1800; do
        rotate
        status >> "$log"
    done
) &

# warnings and errors (priority 0-4) from the kernel, systemd and the network
# (not docker: the feeder's containers log there and would fill it)
n=0
journalctl -f -n 0 -q -o short-iso -p warning \
    _TRANSPORT=kernel + _PID=1 + _SYSTEMD_UNIT=NetworkManager.service + \
    _SYSTEMD_UNIT=wpa_supplicant.service + _SYSTEMD_UNIT=systemd-journald.service |
    while IFS= read -r line; do
        printf '%s\n' "$line" >> "$log"
        n=$((n + 1))
        ((n % 200 == 0)) && rotate
    done
