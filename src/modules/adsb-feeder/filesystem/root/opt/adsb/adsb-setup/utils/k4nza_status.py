"""The station at a glance: the status card at the bottom of the menu, in the
feeder and in SkyStats. One summary of reception, storage, power and updates,
worded here so both show the same text."""

import re
from typing import Optional

_ORDER = {"good": 0, "warn": 1, "bad": 2}


def _rate(mps) -> str:
    if isinstance(mps, float) and mps < 10:
        return f"{mps:.1f}"
    return f"{int(round(mps)):,}"


def _release(tag: str) -> str:
    """The release number of a tag: k4nza-v3.0.15-48 -> -48."""
    m = re.search(r"-(\d+)$", tag or "")
    return f"-{m.group(1)}" if m else tag


def newer(tag: str, installed: str) -> bool:
    """True when release tag is a later K4NZA build than the installed one
    (a test build ahead of the newest release is not "behind")."""
    a, b = re.search(r"-(\d+)$", tag or ""), re.search(r"-(\d+)$", installed or "")
    if not a:
        return False
    if not b:
        return tag != installed
    return int(a.group(1)) > int(b.group(1))


def summary(
    rx: Optional[dict],
    receiving_expected: bool,
    sd: dict,
    sd_errors: dict,
    power: dict,
    update_tag: str = "",
    os_count: int = 0,
    reboot_needed: bool = False,
) -> dict:
    """rx: the station's entry from /api/stage2_stats (None when not known yet).
    Returns {"state", "headline", "line", "update"}; state is good / warn / bad."""
    issues = []  # (state, text), worst first after sorting
    line = ""
    if receiving_expected:
        if not rx:
            issues.append(("bad", "No data from the radio"))
        elif rx.get("nosdr"):
            issues.append(("bad", "No radio set up"))
        elif rx.get("pps", 0) > 0:
            line = f"Receiving {_rate(rx.get('mps', 0))} msg/s"
        elif rx.get("uptime", 0) > 60:
            issues.append(("warn", "No aircraft positions"))
            line = f"Receiving {_rate(rx.get('mps', 0))} msg/s"
        else:
            line = "Radio starting…"

    if sd.get("state") == "bad":
        issues.append(("bad", "Disk almost full"))
    elif sd.get("state") == "warn":
        issues.append(("warn", "Disk getting full"))
    if sd_errors.get("state") == "bad":
        issues.append(("bad", "Storage errors found"))
    if power.get("state") == "bad":
        issues.append(("bad", "Power too low right now"))
    elif power.get("state") == "warn":
        issues.append(("warn", "Low power seen recently"))

    issues.sort(key=lambda i: -_ORDER[i[0]])
    if not issues:
        state, headline = "good", "All systems normal"
    else:
        state = issues[0][0]
        headline = issues[0][1] if len(issues) == 1 else f"{len(issues)} things need attention"
        if len(issues) > 1 and not line:
            line = issues[0][1]

    if update_tag:
        update = f"Update available · {_release(update_tag)}"
    elif os_count > 0:
        update = f"Pi OS updates available ({os_count})"
    elif reboot_needed:
        update = "Restart to finish updates"
    else:
        update = ""
    return {"state": state, "headline": headline, "line": line, "update": update}


def cors_origin(origin: Optional[str], host: str, skystats_port) -> Optional[str]:
    """SkyStats runs on its own port of the same host and shows this card too:
    answer its page (and only its page) across the port."""
    if not origin or not host:
        return None
    m = re.fullmatch(r"(https?)://([^/:]+|\[[0-9a-fA-F:]+\]):(\d+)", origin)
    if not m:
        return None
    hostname = re.sub(r":\d+$", "", host) if not host.endswith("]") else host
    if m.group(2).lower() != hostname.lower() or str(m.group(3)) != str(skystats_port):
        return None
    return origin
