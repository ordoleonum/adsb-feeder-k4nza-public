"""Pi health readings for the top bar: SD card space, SD card errors, SkyStats
data size and power supply. (The CPU temperature has its own, older endpoint.)

Everything here is cheap except the SkyStats size, which walks the database
folder; it is cached for 10 minutes. A small daily size history is kept so
the growth per month can be shown.
"""

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

SIZE_CACHE_SECONDS = 600
GROWTH_MIN_DAYS = 7  # don't guess a monthly growth from less than a week
HISTORY_DAYS = 60

# vcgencmd get_throttled bits
UNDER_VOLTAGE_NOW = 1 << 0
THROTTLED_NOW = 1 << 2
UNDER_VOLTAGE_SINCE_BOOT = 1 << 16
THROTTLED_SINCE_BOOT = 1 << 18

_size_lock = threading.Lock()
_size_cache: dict = {"t": 0.0, "bytes": None}


def sd_usage(path: str = "/") -> dict:
    try:
        u = shutil.disk_usage(path)
    except OSError:
        return {"free_bytes": None, "total_bytes": None, "state": "unknown"}
    return {"free_bytes": u.free, "total_bytes": u.total, "state": sd_state(u.free, u.total)}


def sd_state(free: int, total: int) -> str:
    gb = 1024**3
    if total <= 0:
        return "unknown"
    pct = free * 100 / total
    if free < 1 * gb or pct < 5:
        return "bad"
    if free < 2 * gb or pct < 10:
        return "warn"
    return "ok"


def _root_block_name(path: str = "/") -> Optional[str]:
    """Kernel name of the partition holding path, for example 'mmcblk0p2'."""
    try:
        dev = os.stat(path).st_dev
        link = Path(f"/sys/dev/block/{os.major(dev)}:{os.minor(dev)}")
        return link.resolve().name if link.exists() else None
    except OSError:
        return None


def _read_int(path: Path) -> Optional[int]:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def disk_errors(path: str = "/", sys_ext4: Path = Path("/sys/fs/ext4")) -> dict:
    """Filesystem errors the kernel has recorded on the card (ext4 keeps the count
    on the card itself until a disk check repairs it). Errors here mean the card is
    returning damaged data: a failing SD card gives this warning before the Pi
    stops booting."""
    unknown = {"count": None, "first_epoch": None, "last_epoch": None, "state": "unknown"}
    name = _root_block_name(path)
    if not name:
        return unknown
    base = sys_ext4 / name
    count = _read_int(base / "errors_count")
    if count is None:
        return unknown
    first = _read_int(base / "first_error_time") or None
    last = _read_int(base / "last_error_time") or None
    return {"count": count, "first_epoch": first, "last_epoch": last, "state": "bad" if count > 0 else "ok"}


FILECHECK_RESULT = Path("/var/lib/k4nza/filecheck.json")  # written by scripts/k4nza-filecheck.sh
DPKG_STATUS = Path("/var/lib/dpkg/status")  # changes with every package install


def file_check(result: Path = FILECHECK_RESULT, dpkg_status: Path = DPKG_STATUS) -> Optional[dict]:
    """The last weekly check of the system's program files against their install
    checksums: damaged files are an earlier sign of a failing card than the
    filesystem errors above (the card can hand back wrong data without the
    filesystem noticing). None until the first check has run, and None again
    after packages are installed (they may have replaced the files; the check
    runs again by itself once the install is done)."""
    try:
        d = json.loads(result.read_text())
        epoch = int(d["epoch"])
        try:
            if dpkg_status.stat().st_mtime > epoch:
                return None
        except OSError:
            pass
        return {"count": int(d["count"]), "files": [str(f) for f in d.get("files", [])][:50], "epoch": epoch}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def card_health(
    path: str = "/", sys_ext4: Path = Path("/sys/fs/ext4"), result: Path = FILECHECK_RESULT, dpkg_status: Path = DPKG_STATUS
) -> dict:
    """Filesystem errors plus the weekly file check, for the SD card tile."""
    r = disk_errors(path, sys_ext4)
    fc = file_check(result, dpkg_status)
    r["damaged_files"] = fc["count"] if fc else None
    r["damaged_list"] = fc["files"] if fc else []
    r["files_checked_epoch"] = fc["epoch"] if fc else None
    if fc and fc["count"] > 0:
        r["state"] = "bad"
    return r


WRITES_WINDOW = 24 * 3600  # measure over the last day when the app has run that long
WRITES_MIN_SECONDS = 3600  # under an hour of data says little
WRITES_SAMPLE_SECONDS = 300
WRITES_WARN_PER_DAY = 4 * 1024**3  # far above normal: something is writing a lot
_writes_lock = threading.Lock()
_write_samples: list = []  # (monotonic seconds, bytes written); in memory only, never on the card


def _disk_stat_file(path: str = "/") -> Optional[Path]:
    """/sys/.../stat of the whole drive holding path (mmcblk0, sda, nvme0n1)."""
    name = _root_block_name(path)
    if not name:
        return None
    dev = Path("/sys/class/block") / name
    try:
        real = dev.resolve()
    except OSError:
        return None
    if (real / "partition").exists():
        real = real.parent
    return real / "stat"


def read_bytes_written(stat_file: Optional[Path]) -> Optional[int]:
    """Bytes written to the drive since boot (field 7 of the block stat file
    counts 512-byte sectors, whatever the drive's real sector size)."""
    if stat_file is None:
        return None
    try:
        return int(stat_file.read_text().split()[6]) * 512
    except (OSError, ValueError, IndexError):
        return None


def _uptime() -> Optional[float]:
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def disk_writes(
    path: str = "/",
    written: Optional[int] = None,
    now: Optional[float] = None,
    uptime: Optional[float] = None,
    device: Optional[str] = None,
) -> dict:
    """How much the feeder writes to its boot drive per day: over the last day
    (or as long as this app has been running), else the average since boot.
    Reading the counter costs nothing and nothing is saved to the card."""
    stat_file = None
    if written is None or device is None:
        stat_file = _disk_stat_file(path)
    if device is None:
        device = stat_file.parent.name if stat_file is not None else ""
    if written is None:
        written = read_bytes_written(stat_file)
    now = time.monotonic() if now is None else now
    unknown = {"device": device, "bytes_per_day": None, "hours": None, "state": "unknown"}
    if written is None:
        return unknown
    with _writes_lock:
        # a smaller counter means a new boot: start over
        if _write_samples and written < _write_samples[-1][1]:
            _write_samples.clear()
        if not _write_samples or now - _write_samples[-1][0] >= WRITES_SAMPLE_SECONDS:
            _write_samples.append((now, written))
        # keep the newest sample that is at least a day old as the starting point
        while len(_write_samples) > 1 and _write_samples[1][0] <= now - WRITES_WINDOW:
            del _write_samples[0]
        t0, w0 = _write_samples[0]
    span = now - t0
    if span >= WRITES_MIN_SECONDS:
        per_day = (written - w0) * 86400 / span
    else:
        uptime = _uptime() if uptime is None else uptime
        if not uptime or uptime < WRITES_MIN_SECONDS:
            return dict(unknown, state="measuring")
        span = uptime
        per_day = written * 86400 / uptime
    return {
        "device": device,
        "bytes_per_day": int(per_day),
        "hours": round(min(span, WRITES_WINDOW) / 3600, 1),
        "state": "warn" if per_day > WRITES_WARN_PER_DAY else "ok",
    }


def folder_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path, onerror=lambda e: None):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def _load_history(history_file: Path) -> dict:
    try:
        data = json.loads(history_file.read_text())
        return {k: int(v) for k, v in data.items()}
    except (OSError, ValueError, AttributeError):
        return {}


def record_size(history_file: Path, size: int, today: str) -> dict:
    """Remember one size per day (the newest), keeping about two months."""
    history = _load_history(history_file)
    history[today] = size
    for day in sorted(history)[:-HISTORY_DAYS]:
        del history[day]
    try:
        tmp = history_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(history))
        os.replace(tmp, history_file)
    except OSError:
        pass
    return history


def growth_per_month(history: dict, today: str):
    """Bytes per 30 days from the oldest sample in the last two months, or None."""
    if not history:
        return None
    days = sorted(history)
    oldest = days[0]
    try:
        span = (time.mktime(time.strptime(today, "%Y-%m-%d")) - time.mktime(time.strptime(oldest, "%Y-%m-%d"))) / 86400
    except ValueError:
        return None
    if span < GROWTH_MIN_DAYS or today not in history:
        return None
    return int((history[today] - history[oldest]) * 30 / span)


def skystats_size(data_path: str, history_file: Path, now: Optional[float] = None) -> dict:
    now = time.time() if now is None else now
    with _size_lock:
        if _size_cache["bytes"] is None or now - _size_cache["t"] > SIZE_CACHE_SECONDS:
            p = Path(data_path) if data_path else None
            size = folder_size(p) if p and p.is_dir() else None
            _size_cache.update(t=now, bytes=size)
            if size is not None:
                _size_cache["history"] = record_size(history_file, size, time.strftime("%Y-%m-%d", time.localtime(now)))
        size = _size_cache["bytes"]
        history = _size_cache.get("history", {})
    if size is None:
        return {"bytes": None, "growth_per_month_bytes": None}
    return {
        "bytes": size,
        "growth_per_month_bytes": growth_per_month(history, time.strftime("%Y-%m-%d", time.localtime(now))),
    }


def parse_throttled(text: str):
    """'throttled=0x50005' -> 0x50005, or None."""
    try:
        return int(text.strip().split("=", 1)[1], 16)
    except (IndexError, ValueError):
        return None


def read_throttled():
    try:
        out = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return parse_throttled(out.stdout)


POWER_WARN_SECONDS = 24 * 3600


def power_status(throttled, undervoltage_seen: bool, undervoltage_epoch: float, now_ts: Optional[float] = None) -> dict:
    """bad: low voltage right now; warn: low voltage in the last day (or at an
    unknown time since boot); ok; unknown: not a Raspberry Pi (nothing to read)."""
    now_ts = time.time() if now_ts is None else now_ts
    last = undervoltage_epoch if undervoltage_epoch and undervoltage_epoch > 0 else None
    if throttled is None:
        if undervoltage_seen:
            return {"state": "warn", "now": False, "since_boot": True, "last_epoch": last, "throttled": False}
        return {"state": "unknown", "now": False, "since_boot": False, "last_epoch": last, "throttled": False}
    now = bool(throttled & UNDER_VOLTAGE_NOW)
    since_boot = bool(throttled & UNDER_VOLTAGE_SINCE_BOOT) or undervoltage_seen
    # the "since boot" flag never clears until a restart; after a quiet day
    # the reading goes back to OK (the tooltip still mentions it)
    recent = since_boot and (last is None or now_ts - last < POWER_WARN_SECONDS)
    state = "bad" if now else ("warn" if recent else "ok")
    return {
        "state": state,
        "now": now,
        "since_boot": since_boot,
        "last_epoch": last,
        "throttled": bool(throttled & (THROTTLED_NOW | THROTTLED_SINCE_BOOT)),
    }
