"""Sizes shown on the Backup page, and the "keep replay history" choice.

The Backup page shows how big each download will be on this feeder. Counting
the replay history means walking many thousands of small files, so the answer
is kept for 10 minutes and the page asks for it after it has loaded.
"""

import os
import re
import threading
import time
from pathlib import Path
from typing import Optional

CACHE_SECONDS = 600
REPLAY_KEEP_CHOICES = {"": "Forever", "730": "2 years", "365": "1 year", "180": "6 months", "90": "90 days"}

_cache: dict = {"time": 0.0, "data": None}
_lock = threading.Lock()


def _folder_bytes(path: Path) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(dirpath, name)).st_size
            except OSError:
                pass
    return total


def _file_bytes(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _first_replay_day(gh: Path) -> str:
    """The oldest YYYY-MM-DD the replay history has ('' when none)."""
    try:
        for y in sorted(p for p in gh.iterdir() if p.is_dir() and re.match(r"^\d{4}$", p.name)):
            for m in sorted(p for p in y.iterdir() if p.is_dir() and re.match(r"^\d{2}$", p.name)):
                for d in sorted(p for p in m.iterdir() if p.is_dir() and re.match(r"^\d{2}$", p.name)):
                    return f"{y.name}-{m.name}-{d.name}"
    except OSError:
        pass
    return ""


def sizes(config_dir, skystats_data: Optional[str] = None, now: Optional[float] = None) -> dict:
    """Bytes in each part of a backup (estimates: the zip compresses a little)."""
    now = time.time() if now is None else now
    with _lock:
        if _cache["data"] is not None and now - _cache["time"] < CACHE_SECONDS:
            return dict(_cache["data"])
        config_dir = Path(config_dir)
        uf = config_dir / "ultrafeeder"
        gh = uf / "globe_history"
        settings = sum(_file_bytes(config_dir / n) for n in ("config.json", "custom_aggregators.csv"))
        graphs = _file_bytes(uf / "graphs1090" / "rrd" / "localhost.tar.gz")
        replay = 0
        if gh.is_dir():
            replay = sum(
                _folder_bytes(p) if p.is_dir() else _file_bytes(p)
                for p in gh.iterdir()
                if p.name not in ("internal_state", "tar1090-update")
            )
        skystats = _folder_bytes(Path(skystats_data)) if skystats_data and os.path.isdir(skystats_data) else 0
        data = {
            "settings": settings,
            "graphs": graphs,
            "replay": replay,
            "replay_since": _first_replay_day(gh) if gh.is_dir() else "",
            "skystats": skystats,
        }
        _cache.update(time=now, data=data)
        return dict(data)


def forget() -> None:
    _cache["data"] = None


def replay_keep_env_line(days, user_env: str) -> str:
    """The MAX_GLOBE_HISTORY line for the map container ('' for forever, or when the
    user set it themselves on the Expert page: their own line wins)."""
    days = str(days or "").strip()
    if days not in REPLAY_KEEP_CHOICES or not days:
        return ""
    if re.search(r"(^|\n)\s*MAX_GLOBE_HISTORY\s*=", (user_env or "").replace("\r\n", "\n")):
        return ""
    return f"MAX_GLOBE_HISTORY={days}"


def expert_keep_days(user_env: str) -> str:
    """MAX_GLOBE_HISTORY as set on the Expert page ('' when not set there)."""
    m = re.search(r"(?:^|\n)\s*MAX_GLOBE_HISTORY\s*=\s*(\S*)", (user_env or "").replace("\r\n", "\n"))
    return m.group(1) if m else ""
