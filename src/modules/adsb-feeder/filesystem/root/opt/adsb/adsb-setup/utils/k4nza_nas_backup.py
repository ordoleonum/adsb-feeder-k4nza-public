"""Scheduled backup to a network share (a NAS) over SMB.

Runs every hour, every 3, 6 or 12 hours, every night or once a week, and also
right before every feeder or Pi OS update (see pre_update_* below).

Each run connects to the share, writes one dated folder with the same files the
Backup page offers for download (configuration + graphs zip, and the SkyStats
database when SkyStats is on), deletes the oldest folders beyond the "keep"
count, brings the replay history folder on the NAS up to date, and
disconnects again.

Replay history (the live map's globe_history: replay + heatmap, often GBs) is
not copied into every dated folder. It goes to one "replay-history" folder
next to them and only new or changed files are copied. Finished days (older
than yesterday, UTC) never change again, so once a day is complete a small
marker file is written and later runs skip that day without looking inside.
Nothing is ever deleted from it: it is the copy that survives a dead SD card.

Design rules:
- The share is only mounted while a backup (or a connection test) runs, so a
  NAS that is switched off can never slow down or block the feeder.
- Everything is written straight to the share; nothing extra lands on the SD card.
- Settings live in their own file (mode 0600), not in config.json: the NAS
  password never reaches the docker .env file, the logs, or the backup zip.
- Only folders this code created (YYYY-MM-DD_HHMMSS) are ever deleted.
"""

import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

MOUNT_POINT = Path("/run/k4nza-nas-backup")
CRED_FILE = Path("/run/k4nza-nas-backup.cred")
SETTINGS_NAME = "k4nza-nas-backup.json"
STATUS_NAME = "k4nza-nas-backup-status.json"

RUN_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}$")
PARTIAL_SUFFIX = ".partial"
RETRY_SECONDS = 3600  # after a failed scheduled run, try again an hour later ...
WINDOW_HOURS = 12  # ... for up to 12 hours after the scheduled time (less for short intervals)

# how often: hours between scheduled backups
FREQUENCIES = {"1h": 1, "3h": 3, "6h": 6, "12h": 12, "daily": 24, "weekly": 168}

# replay history on the NAS
REPLAY_DIR_NAME = "replay-history"
REPLAY_DONE_DIR = ".days-complete"  # one empty marker file per finished day, e.g. 2026-12-09
REPLAY_SKIP = {"internal_state", "tar1090-update"}  # readsb's working state, not history
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# backup right before an update (written by the app, read by the Updates page)
PRE_UPDATE_FILE = Path("/run/k4nza-pre-update-backup.json")
# "Update anyway" on the Updates page: the next update skips the backup once
UPDATE_ANYWAY_FILE = Path("/run/k4nza-update-anyway")
UPDATE_ANYWAY_SECONDS = 1800

DEFAULTS: Dict[str, Any] = {
    "enabled": False,
    "host": "",
    "share": "",
    "folder": "",
    "user": "",
    "password": "",
    "time": "03:00",
    "frequency": "daily",
    "weekday": 6,  # Sunday (Monday is 0)
    "keep": 14,
}

_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,252})$")
_SHARE_RE = re.compile(r"^[^/\\,\x00-\x1f]{1,80}$")
_FOLDER_RE = re.compile(r"^[A-Za-z0-9._ -]{1,64}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

_lock = threading.Lock()
_progress = {"running": False, "step": "", "started": 0.0}


# ---------------------------------------------------------------- settings / status


def _read_json(path: Path) -> dict:
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, data: dict, mode: int = 0o644) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def load_settings(config_dir) -> dict:
    settings = dict(DEFAULTS)
    stored = _read_json(Path(config_dir) / SETTINGS_NAME)
    for key in DEFAULTS:
        if key in stored:
            settings[key] = stored[key]
    try:
        settings["keep"] = int(settings["keep"])
    except (TypeError, ValueError):
        settings["keep"] = DEFAULTS["keep"]
    try:
        settings["weekday"] = int(settings["weekday"])
    except (TypeError, ValueError):
        settings["weekday"] = DEFAULTS["weekday"]
    if settings["frequency"] not in FREQUENCIES:
        settings["frequency"] = DEFAULTS["frequency"]
    settings["enabled"] = bool(settings["enabled"])
    return settings


def save_settings(config_dir, settings: dict) -> None:
    clean = {key: settings.get(key, DEFAULTS[key]) for key in DEFAULTS}
    _write_json(Path(config_dir) / SETTINGS_NAME, clean, mode=0o600)


def public_settings(settings: dict) -> dict:
    """Settings safe to show on a page: the password is replaced by a flag."""
    shown = {key: value for key, value in settings.items() if key != "password"}
    shown["has_password"] = bool(settings.get("password"))
    return shown


def load_status(config_dir) -> dict:
    return _read_json(Path(config_dir) / STATUS_NAME)


def save_status(config_dir, status: dict) -> None:
    _write_json(Path(config_dir) / STATUS_NAME, status)


def progress() -> dict:
    return dict(_progress)


def validate(settings: dict) -> list:
    """Return a list of problems (empty when the settings are usable)."""
    errors = []
    if not _HOST_RE.match(settings.get("host", "")):
        errors.append("Enter the NAS address, for example 192.168.1.50 or DS1522.local.")
    if not _SHARE_RE.match(settings.get("share", "")):
        errors.append("Enter the name of the shared folder on the NAS (no slashes or commas).")
    folder = settings.get("folder", "")
    if folder and (not _FOLDER_RE.match(folder) or folder.strip(" .") == ""):
        errors.append("The sub-folder name can only use letters, numbers, spaces, dots, dashes and underscores.")
    user = settings.get("user", "")
    if not user or len(user) > 64 or any(c in user for c in "\r\n,"):
        errors.append("Enter the NAS username.")
    password = settings.get("password", "")
    if not password or any(c in password for c in "\r\n"):
        errors.append("Enter the NAS password.")
    if not _TIME_RE.match(settings.get("time", "")):
        errors.append("Enter the backup time as HH:MM, for example 03:00.")
    if settings.get("frequency") not in FREQUENCIES:
        errors.append("Choose how often to back up.")
    try:
        weekday = int(settings.get("weekday", -1))
    except (TypeError, ValueError):
        weekday = -1
    if not 0 <= weekday <= 6:
        errors.append("Choose the day of the week for the weekly backup.")
    try:
        keep = int(settings.get("keep", 0))
    except (TypeError, ValueError):
        keep = 0
    if not 1 <= keep <= 365:
        errors.append("Keep between 1 and 365 backups.")
    return errors


# ---------------------------------------------------------------- scheduling


def describe(settings: dict) -> str:
    """The schedule in words, for example 'every night at 03:00'."""
    freq = settings.get("frequency", "daily")
    at = settings.get("time", DEFAULTS["time"])
    if freq == "1h":
        return f"every hour (at minute {at[-2:]})"
    if freq in ("3h", "6h", "12h"):
        return f"every {FREQUENCIES[freq]} hours (starting {at})"
    if freq == "weekly":
        try:
            day = WEEKDAYS[int(settings.get("weekday", DEFAULTS["weekday"]))]
        except (TypeError, ValueError, IndexError):
            day = WEEKDAYS[DEFAULTS["weekday"]]
        return f"every {day} at {at}"
    return f"every night at {at}"


def _last_slot(settings: dict, now: datetime) -> Optional[datetime]:
    """The most recent scheduled time at or before now."""
    m = _TIME_RE.match(settings.get("time", ""))
    if not m:
        return None
    anchor = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
    freq = settings.get("frequency", "daily")
    if freq == "weekly":
        try:
            weekday = int(settings.get("weekday", DEFAULTS["weekday"]))
        except (TypeError, ValueError):
            weekday = DEFAULTS["weekday"]
        slot = anchor - timedelta(days=(now.weekday() - weekday) % 7)
        if slot > now:
            slot -= timedelta(days=7)
        return slot
    # 1 / 3 / 6 / 12 h and daily: count forward from yesterday's anchor time
    step = timedelta(hours=FREQUENCIES.get(freq, 24))
    slot = anchor - timedelta(days=1)
    while slot + step <= now:
        slot += step
    return slot


def due(settings: dict, status: dict, now: datetime) -> Optional[str]:
    """If a scheduled backup should run now, return the key of that slot.

    A slot opens at its scheduled time and stays open for WINDOW_HOURS (one hour
    less than the gap between backups when that is shorter), so a Pi that was
    off (or a NAS that was asleep) still gets its backup.
    A failed attempt is retried every RETRY_SECONDS while the slot is open.
    """
    if not settings.get("enabled"):
        return None
    slot = _last_slot(settings, now)
    if slot is None:
        return None
    if now - slot > _window(settings):
        return None
    key = slot.strftime("%Y-%m-%d %H:%M")
    if status.get("done_slot") == key:
        return None
    if status.get("attempt_slot") == key and now.timestamp() < float(status.get("next_retry", 0)):
        return None
    return key


def _step_hours(settings: dict) -> int:
    return FREQUENCIES.get(settings.get("frequency", "daily"), 24)


def _window(settings: dict) -> timedelta:
    """How long a slot stays open: up to 12 hours, but closed well before the next slot."""
    step = _step_hours(settings)
    if step == 1:
        return timedelta(minutes=45)
    return timedelta(hours=min(WINDOW_HOURS, step - 1))


def retry_seconds(settings: dict) -> int:
    """After a failed run: try again an hour later (15 minutes for hourly backups)."""
    return 900 if _step_hours(settings) == 1 else RETRY_SECONDS


def current_slot(settings: dict, now: datetime) -> Optional[str]:
    """The slot that would be due right now, ignoring what already ran."""
    return due(dict(settings, enabled=True), {}, now)


# ---------------------------------------------------------------- SMB helpers


def _run(cmd, timeout):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def _have_mount_cifs() -> bool:
    return any(Path(p).exists() for p in ("/sbin/mount.cifs", "/usr/sbin/mount.cifs")) or bool(shutil.which("mount.cifs"))


def ensure_cifs(log=print):
    """Make sure the SMB mount helper is installed (one-time apt install)."""
    if _have_mount_cifs():
        return True, ""
    log("nas backup: installing cifs-utils (one time)")
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    cmd = ["apt-get", "install", "-y", "--no-install-recommends", "cifs-utils"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env, check=False)
        if r.returncode != 0:
            subprocess.run(["apt-get", "update"], capture_output=True, timeout=600, env=env, check=False)
            subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env, check=False)
    except Exception as e:
        log(f"nas backup: installing cifs-utils failed: {e}")
    if _have_mount_cifs():
        return True, ""
    return False, "Could not install SMB support (cifs-utils). Check that the feeder has internet access, then try again."


def _explain_mount_error(text: str, host: str) -> str:
    t = text.lower()
    if "permission denied" in t or "error(13)" in t:
        return "The NAS refused the login. Check the username and password, and that this user may use the share."
    if "no such file" in t or "error(2)" in t:
        return "The NAS has no shared folder with that name. Check the share name."
    if "unable to find suitable address" in t or "could not resolve" in t:
        return f"Could not find a NAS at {host}. Check the address (an IP address like 192.168.1.50 is most reliable)."
    if "host is down" in t or "no route" in t or "timed out" in t or "error(112)" in t or "error(113)" in t:
        return f"Could not reach the NAS at {host}. Is it switched on and on the same network?"
    if "connection refused" in t or "error(111)" in t:
        return f"The NAS at {host} is not accepting file sharing connections. Turn on SMB in its File Services."
    last = text.strip().splitlines()[-1] if text.strip() else "unknown error"
    return f"Could not connect to the NAS: {last}"


def mount(settings: dict, log=print):
    ok, message = ensure_cifs(log)
    if not ok:
        return False, message
    unmount()
    MOUNT_POINT.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(CRED_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(f"username={settings['user']}\npassword={settings['password']}\n")
    try:
        r = _run(
            [
                "mount",
                "-t",
                "cifs",
                f"//{settings['host']}/{settings['share']}",
                str(MOUNT_POINT),
                "-o",
                f"credentials={CRED_FILE},uid=0,gid=0,file_mode=0600,dir_mode=0700,soft",
            ],
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        return False, f"Could not reach the NAS at {settings['host']} (no answer within a minute)."
    finally:
        try:
            CRED_FILE.unlink()
        except FileNotFoundError:
            pass
    if r.returncode != 0:
        log(f"nas backup: mount failed: {(r.stderr or r.stdout).strip()}")
        return False, _explain_mount_error((r.stderr or "") + (r.stdout or ""), settings["host"])
    # never write unless the share really is mounted: otherwise the backup
    # would land in /run, which is the Pi's memory
    if not os.path.ismount(MOUNT_POINT):
        log("nas backup: mount reported success but the share is not mounted")
        return False, "Could not connect to the NAS: the share did not stay connected. Try again."
    return True, ""


def unmount():
    if not os.path.ismount(MOUNT_POINT):
        return
    try:
        if _run(["umount", str(MOUNT_POINT)], timeout=30).returncode == 0:
            return
    except subprocess.TimeoutExpired:
        pass
    try:
        _run(["umount", "-l", str(MOUNT_POINT)], timeout=30)
    except subprocess.TimeoutExpired:
        pass


# ---------------------------------------------------------------- backup


def _target_dir(settings: dict, site_name: str) -> Path:
    name = settings.get("folder") or site_name or "adsb-feeder"
    return MOUNT_POINT / name


def prune(base: Path, keep: int) -> list:
    """Delete our oldest backup folders beyond `keep` and any leftover partial ones."""
    removed = []
    runs = sorted(p for p in base.iterdir() if p.is_dir() and RUN_DIR_RE.match(p.name))
    for old in runs[: max(0, len(runs) - keep)]:
        shutil.rmtree(old, ignore_errors=True)
        removed.append(old.name)
    for p in base.iterdir():
        if p.is_dir() and p.name.endswith(PARTIAL_SUFFIX) and RUN_DIR_RE.match(p.name[: -len(PARTIAL_SUFFIX)]):
            shutil.rmtree(p, ignore_errors=True)
            removed.append(p.name)
    return removed


def _human(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def test_connection(settings: dict, site_name: str, log=print):
    """Connect, write and delete a small file, report the free space."""
    if not _lock.acquire(blocking=False):
        return False, "A backup is running right now. Try the test again when it is done."
    try:
        ok, message = mount(settings, log)
        if not ok:
            return False, message
        try:
            base = _target_dir(settings, site_name)
            base.mkdir(exist_ok=True)
            probe = base / ".k4nza-write-test"
            probe.write_text("ok")
            probe.unlink()
            free = shutil.disk_usage(base).free
            return True, f"Connected to the NAS. Backups will go to {settings['share']}/{base.name} ({_human(free)} free)."
        except OSError as e:
            return False, f"Connected, but could not write to the share: {e.strerror or e}"
        finally:
            unmount()
    finally:
        _lock.release()


def run_backup(
    settings: dict,
    site_name: str,
    write_config_zip: Callable,
    dump_skystats: Optional[Callable],
    log=print,
    replay_src: Optional[Path] = None,
):
    """Run one backup. Returns (ok, message, total_bytes).

    write_config_zip(fileobj) writes the configuration + graphs zip.
    dump_skystats(path) -> (ok, error) writes the SkyStats dump, or is None when SkyStats is off.
    replay_src is the live map's globe_history folder (None: no replay history).
    """
    if not _lock.acquire(blocking=False):
        return False, "A backup is already running.", 0
    _progress.update(running=True, step="Connecting to the NAS", started=time.time())
    partial = None
    try:
        ok, message = mount(settings, log)
        if not ok:
            return False, message, 0
        try:
            base = _target_dir(settings, site_name)
            base.mkdir(exist_ok=True)
            stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            partial = base / (stamp + PARTIAL_SUFFIX)
            partial.mkdir()

            _progress["step"] = "Saving settings and graphs"
            with open(partial / f"adsb-feeder-config-{site_name}-{stamp}.backup", "wb") as f:
                write_config_zip(f)

            note = ""
            if dump_skystats is not None:
                _progress["step"] = "Saving the SkyStats database"
                ok, error = dump_skystats(partial / f"skystats-db-{site_name}-{stamp}.dump")
                if not ok:
                    return False, f"The SkyStats database could not be saved: {error}", 0
            else:
                note = " SkyStats is off, so only the settings were saved."

            total = sum(p.stat().st_size for p in partial.iterdir() if p.is_file())
            final = base / stamp
            partial.rename(final)
            partial = None

            _progress["step"] = "Removing old backups"
            prune(base, int(settings.get("keep", DEFAULTS["keep"])))
            saved = f"Saved {_human(total)} to {settings['share']}/{base.name}/{final.name}."

            if replay_src is not None and Path(replay_src).is_dir():
                _progress["step"] = "Copying new replay history"
                try:
                    files, size = mirror_replay(Path(replay_src), base / REPLAY_DIR_NAME)
                except OSError as e:
                    return False, f"{saved} But copying the replay history failed: {e.strerror or e}", total
                total += size
                if files:
                    note = f" Replay history: {files} new or changed files ({_human(size)}).{note}"
                else:
                    note = f" Replay history was already up to date.{note}"
            return True, f"{saved}{note}", total
        except OSError as e:
            return False, f"Writing to the NAS failed: {e.strerror or e}", 0
        finally:
            if partial is not None:
                shutil.rmtree(partial, ignore_errors=True)
            unmount()
    except Exception as e:
        log(f"nas backup: unexpected error: {e}")
        return False, f"The backup failed: {e}", 0
    finally:
        _progress.update(running=False, step="")
        _lock.release()


# ---------------------------------------------------------------- replay history


_DAY_RE = re.compile(r"^\d{4}/\d{2}/\d{2}$")


def _day_dirs(root: Path) -> list:
    """The YYYY/MM/DD day folders under a globe_history folder, oldest first."""
    days = []
    for y in sorted(p for p in root.iterdir() if p.is_dir() and re.match(r"^\d{4}$", p.name)):
        for m in sorted(p for p in y.iterdir() if p.is_dir() and re.match(r"^\d{2}$", p.name)):
            days += sorted(p for p in m.iterdir() if p.is_dir() and re.match(r"^\d{2}$", p.name))
    return days


def _day_name(day: Path) -> str:
    return f"{day.parent.parent.name}-{day.parent.name}-{day.name}"


def _copy_file(src: Path, dest: Path, mode: int = 0o644) -> None:
    """Copy one file safely: a half-written copy never has the real name."""
    tmp = dest.with_name(dest.name + ".k4tmp")
    shutil.copyfile(src, tmp)
    try:
        os.utime(tmp, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns))
    except OSError:
        pass
    try:
        os.chmod(tmp, mode)
    except OSError:
        pass
    os.replace(tmp, dest)


def _same(src_stat, dest_stat) -> bool:
    # SMB keeps times to about a second (some NAS to 2 seconds)
    return src_stat.st_size == dest_stat.st_size and abs(src_stat.st_mtime - dest_stat.st_mtime) < 2.5


def _sync_tree(src: Path, dest: Path, only_missing: bool = False, skip_top=frozenset()) -> tuple:
    """Copy new and changed files from src to dest (never deletes). Returns (files, bytes)."""
    files = size = 0
    for dirpath, dirnames, filenames in os.walk(src):
        rel = Path(dirpath).relative_to(src)
        if rel == Path("."):
            dirnames[:] = [d for d in dirnames if d not in skip_top]
        dirnames.sort()
        target = dest / rel
        target.mkdir(parents=True, exist_ok=True)
        try:
            existing = {e.name: e.stat() for e in os.scandir(target) if e.is_file()}
        except OSError:
            existing = {}
        for name in filenames:
            if name.endswith(".k4tmp"):
                continue
            s = Path(dirpath) / name
            try:
                st = s.stat()
            except FileNotFoundError:
                continue  # readsb replaced it meanwhile
            have = existing.get(name)
            if have is not None and (only_missing or _same(st, have)):
                continue
            try:
                _copy_file(s, target / name)
            except FileNotFoundError:
                continue
            files += 1
            size += st.st_size
    return files, size


def mirror_replay(src: Path, dest: Path, today: Optional[datetime] = None) -> tuple:
    """Bring the replay history copy on the NAS up to date. Returns (files, bytes) copied."""
    today = today or datetime.now(timezone.utc).replace(tzinfo=None)
    finished_before = (today - timedelta(days=1)).strftime("%Y-%m-%d")  # yesterday may still get its last files
    done_dir = dest / REPLAY_DONE_DIR
    done_dir.mkdir(parents=True, exist_ok=True)
    done = {p.name for p in done_dir.iterdir()}
    files = size = 0
    day_rel = set()
    for day in _day_dirs(src):
        name = _day_name(day)
        rel = day.relative_to(src)
        day_rel.add(rel.parts[0])
        if name in done:
            continue
        f, b = _sync_tree(day, dest / rel)
        files, size = files + f, size + b
        if name < finished_before:
            (done_dir / name).touch()
    # everything that is not a day folder (autogain state, ...)
    for top in sorted(src.iterdir()):
        if top.name in REPLAY_SKIP or top.name in day_rel or top.name.startswith("."):
            continue
        if top.is_dir():
            f, b = _sync_tree(top, dest / top.name)
        else:
            try:
                have = (dest / top.name).stat()
            except FileNotFoundError:
                have = None
            f, b = 0, 0
            if have is None or not _same(top.stat(), have):
                _copy_file(top, dest / top.name)
                f, b = 1, top.stat().st_size
        files, size = files + f, size + b
    return files, size


def replay_days(path: Path) -> list:
    """The days ("YYYY-MM-DD") a globe_history folder (here or on the NAS) has."""
    try:
        return [_day_name(d) for d in _day_dirs(path)]
    except OSError:
        return []


def restore_replay(src: Path, dest: Path) -> tuple:
    """Copy replay history from the NAS back to the Pi: only files the Pi doesn't have,
    so nothing readsb is writing right now is ever overwritten. Returns (files, bytes)."""
    return _sync_tree(src, dest, only_missing=True, skip_top=frozenset(REPLAY_SKIP | {REPLAY_DONE_DIR}))


# ---------------------------------------------------------------- restore from the NAS

_restore_progress: Dict[str, Any] = {"running": False, "step": "", "started": 0.0, "finished": 0.0, "ok": None}


def restore_progress() -> dict:
    return dict(_restore_progress)


def list_backups(settings: dict, site_name: str, log=print):
    """Connect and list what the NAS has. Returns (ok, message, info) where info is
    {"runs": [{"name", "settings", "skystats", "bytes"}...] newest first, "replay_days": [...]}."""
    if not _lock.acquire(blocking=False):
        return False, "A backup is running right now. Try again when it is done.", {}
    try:
        ok, message = mount(settings, log)
        if not ok:
            return False, message, {}
        try:
            base = _target_dir(settings, site_name)
            if not base.is_dir():
                return False, f"There are no backups in {settings['share']}/{base.name} yet.", {}
            runs = []
            for run in sorted((p for p in base.iterdir() if p.is_dir() and RUN_DIR_RE.match(p.name)), reverse=True):
                names = [p for p in run.iterdir() if p.is_file()]
                runs.append(
                    {
                        "name": run.name,
                        "settings": next((p.name for p in names if p.suffix == ".backup"), ""),
                        "skystats": next((p.name for p in names if p.suffix == ".dump"), ""),
                        "bytes": sum(p.stat().st_size for p in names),
                    }
                )
            return True, "", {"runs": runs, "replay_days": replay_days(base / REPLAY_DIR_NAME)}
        except OSError as e:
            return False, f"Could not read the backups on the NAS: {e.strerror or e}", {}
        finally:
            unmount()
    finally:
        _lock.release()


def fetch_from_nas(
    settings: dict,
    site_name: str,
    run_name: str,
    want_settings: bool,
    want_skystats: bool,
    want_replay: bool,
    restore_dir: Path,
    replay_dest: Path,
    log=print,
):
    """Copy the chosen parts of one NAS backup back to the Pi.
    Returns (ok, message, {"settings": path or None, "skystats": path or None})."""
    got: Dict[str, Optional[Path]] = {"settings": None, "skystats": None}
    if not RUN_DIR_RE.match(run_name or ""):
        return False, "Choose a backup from the list.", got
    if not _lock.acquire(blocking=False):
        return False, "A backup is running right now. Try again when it is done.", got
    _restore_progress.update(running=True, step="Connecting to the NAS", started=time.time(), finished=0.0, ok=None)
    try:
        ok, message = mount(settings, log)
        if not ok:
            return False, message, got
        try:
            base = _target_dir(settings, site_name)
            run = base / run_name
            if not run.is_dir():
                return False, "That backup is no longer on the NAS.", got
            restore_dir.mkdir(parents=True, exist_ok=True)
            done = []
            if want_settings:
                src = next((p for p in run.iterdir() if p.suffix == ".backup"), None)
                if src is None:
                    return False, "This backup has no settings file.", got
                _restore_progress["step"] = "Copying the settings and graphs"
                dest = restore_dir / "nas-restore.backup"
                _copy_file(src, dest, 0o600)
                got["settings"] = dest
                done.append("settings and graphs")
            if want_skystats:
                src = next((p for p in run.iterdir() if p.suffix == ".dump"), None)
                if src is None:
                    return False, "This backup has no SkyStats data.", got
                need = src.stat().st_size + 1024**3
                if shutil.disk_usage(restore_dir).free < need:
                    return False, "Not enough free space on the SD card to copy the SkyStats data.", got
                _restore_progress["step"] = "Copying the SkyStats data"
                dest = restore_dir / "nas-restore-skystats.dump"
                _copy_file(src, dest, 0o600)
                got["skystats"] = dest
                done.append("SkyStats data")
            if want_replay:
                src = base / REPLAY_DIR_NAME
                if not src.is_dir():
                    return False, "There is no replay history on the NAS yet.", got
                _restore_progress["step"] = "Copying the replay history (this can take a long time)"
                files, size = restore_replay(src, replay_dest)
                done.append(f"replay history ({files} files, {_human(size)})")
            return True, "Copied " + ", ".join(done) + " from the NAS." if done else "Nothing was chosen.", got
        except OSError as e:
            return False, f"Copying from the NAS failed: {e.strerror or e}", got
        finally:
            unmount()
    except Exception as e:
        log(f"nas restore: unexpected error: {e}")
        return False, f"Restoring from the NAS failed: {e}", got
    finally:
        _restore_progress.update(running=False, step="", finished=time.time())
        _lock.release()


# ---------------------------------------------------------------- backup before an update


def is_set_up(settings: dict) -> bool:
    """True when NAS backup is switched on with usable settings."""
    return bool(settings.get("enabled")) and not validate(settings)


def load_pre_update() -> dict:
    return _read_json(PRE_UPDATE_FILE)


def save_pre_update(kind: str, ok: bool, message: str, skipped: bool = False) -> dict:
    state = {"kind": kind, "ok": ok, "skipped": skipped, "message": message, "time": time.time()}
    try:
        _write_json(PRE_UPDATE_FILE, state)
    except OSError:
        pass
    return state


def allow_update_anyway(kind: str) -> None:
    """The next update of this kind runs even if its backup fails (one time)."""
    UPDATE_ANYWAY_FILE.write_text(kind + "\n")


def take_update_anyway(kind: str) -> bool:
    """Use up a fresh 'Update anyway' for this kind of update."""
    try:
        fresh = time.time() - UPDATE_ANYWAY_FILE.stat().st_mtime < UPDATE_ANYWAY_SECONDS
        wanted = UPDATE_ANYWAY_FILE.read_text().strip()
    except OSError:
        return False
    try:
        UPDATE_ANYWAY_FILE.unlink()
    except OSError:
        pass
    return fresh and wanted == kind


def record_result(config_dir, ok: bool, message: str, total: int, slot: Optional[str] = None, retry: int = RETRY_SECONDS) -> dict:
    """Store the result of a run in the status file and return the new status."""
    status = load_status(config_dir)
    now = time.time()
    status.update(last_attempt=now, ok=ok, message=message)
    if ok:
        status.update(last_ok=now, last_bytes=total)
    if slot:
        status["attempt_slot"] = slot
        if ok:
            status["done_slot"] = slot
        else:
            status["next_retry"] = now + retry
    save_status(config_dir, status)
    return status
