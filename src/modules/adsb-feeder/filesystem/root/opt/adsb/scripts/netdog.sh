#!/bin/bash

VERBOSE=0

function test_network() {
    gateway="$(ip route get 1.2.3.4 | awk '/via/ { print $3 }')"
    if ping -i 0 -c2 -w5 "${gateway}" &>/dev/null; then
        (( VERBOSE )) && echo "gateway reachable via ping: ${gateway}"
        return 0
    fi
    if ping -c2 -w5 8.8.8.8 &>/dev/null; then
        (( VERBOSE )) && echo "8.8.8.8 reachable via ping, ${gateway} not reachable via ping"
        return 0
    fi
    if curl --max-time 5 akamai.com &>/dev/null; then
        (( VERBOSE )) && echo "akamai.com reachable via curl, 8.8.8.8 not reachable via ping, ${gateway} not reachable via ping"
        return 0
    fi
    return 1
}

# K4NZA: a reboot fixes a stuck WiFi chip, but not a router that is down. While
# the router stays down, reboot at most this many times a day; after that only
# restart networking (no reboot loop every 12 minutes all through an outage).
MAX_REBOOTS_PER_DAY=3
REBOOTS_FILE=/opt/adsb/state/netdog-reboots

# reboots recorded in the last 24 hours (one epoch time per line)
function recent_reboots() {
    local since=$(( $(date +%s) - 86400 ))
    awk -v since="$since" '$1 > since' "$REBOOTS_FILE" 2> /dev/null | wc -l
}

function record_reboot() {
    local since=$(( $(date +%s) - 86400 ))
    mkdir -p "$(dirname "$REBOOTS_FILE")"
    { awk -v since="$since" '$1 > since' "$REBOOTS_FILE" 2> /dev/null ; date +%s ; } > "$REBOOTS_FILE.new"
    mv "$REBOOTS_FILE.new" "$REBOOTS_FILE"
}

function restart_network() {
    if systemctl is-enabled NetworkManager &>/dev/null; then
        echo "Restarting NetworkManager"
        systemctl restart NetworkManager
    else
        echo "Restarting networking"
        systemctl restart networking
    fi
}

FAILS=0
# the reboot reasons below go here (only log2disk.sh created this folder before)
mkdir -p /opt/adsb/logs

while sleep 120; do
    # don't check when adsb-hotspot is running
    HOTSPOT=$(systemctl is-active adsb-hotspot)
    if [[ "$HOTSPOT" == "activating" ]]; then
        continue
    fi

    if test_network; then
        # network is working, reset failure count
        FAILS=0
        continue
    fi

    # network is down!

    FAILS=$(( FAILS + 1 ))

    echo "Network doesn't seem to be working! Successive Failures: $FAILS"
    if (( FAILS >= 6 )) && (( $(recent_reboots) >= MAX_REBOOTS_PER_DAY )); then
        echo "Not rebooting: already rebooted ${MAX_REBOOTS_PER_DAY} times in 24 hours for this"
        echo "$(date --rfc-3339=seconds): network still down, reboot limit reached, restarting networking" >> /opt/adsb/logs/netdog.log
        restart_network
        FAILS=0
    elif (( FAILS >= 6 )); then
        echo "Rebooting"
        echo "$(date --rfc-3339=seconds): Rebooting after ${FAILS} failed attempts" >> /opt/adsb/logs/netdog.log
        record_reboot
        reboot
    elif (( FAILS == 3 )); then
        restart_network
    fi
done
