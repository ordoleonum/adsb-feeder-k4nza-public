"""Tests for the top-bar Pi health readings."""

import os
import time

from utils import k4nza_health

GB = 1024**3


def test_sd_state_thresholds():
    assert k4nza_health.sd_state(20 * GB, 29 * GB) == "ok"
    assert k4nza_health.sd_state(int(1.5 * GB), 29 * GB) == "warn"  # under 2 GB
    assert k4nza_health.sd_state(int(0.8 * GB), 29 * GB) == "bad"  # under 1 GB
    assert k4nza_health.sd_state(int(2.5 * GB), 64 * GB) == "bad"  # under 5 %
    assert k4nza_health.sd_state(1, 0) == "unknown"


def test_parse_throttled():
    assert k4nza_health.parse_throttled("throttled=0x50005\n") == 0x50005
    assert k4nza_health.parse_throttled("throttled=0x0") == 0
    assert k4nza_health.parse_throttled("garbage") is None


def test_power_status():
    now = 1_800_000_000.0
    # not a Pi (no vcgencmd) and nothing seen: hide the reading
    assert k4nza_health.power_status(None, False, 0, now)["state"] == "unknown"
    assert k4nza_health.power_status(0, False, 0, now)["state"] == "ok"
    # low voltage right now
    p = k4nza_health.power_status(0x50005, False, 0, now)
    assert p["state"] == "bad" and p["now"] and p["throttled"]
    # earlier since boot, time unknown -> warn
    assert k4nza_health.power_status(0x50000, False, 0, now)["state"] == "warn"
    # seen an hour ago -> warn, with the time
    p = k4nza_health.power_status(0x50000, True, now - 3600, now)
    assert p["state"] == "warn" and p["last_epoch"] == now - 3600
    # quiet for more than a day -> back to OK, but still remembered
    p = k4nza_health.power_status(0x50000, True, now - 2 * 86400, now)
    assert p["state"] == "ok" and p["since_boot"]


def test_growth_per_month(tmp_path):
    f = tmp_path / "sizes.json"
    k4nza_health.record_size(f, 1000 * 1024**2, "2026-10-01")
    h = k4nza_health.record_size(f, 1060 * 1024**2, "2026-10-04")
    assert k4nza_health.growth_per_month(h, "2026-10-04") is None  # less than a week
    h = k4nza_health.record_size(f, 1300 * 1024**2, "2026-10-31")
    assert k4nza_health.growth_per_month(h, "2026-10-31") == 300 * 1024**2
    # the history is trimmed to about two months
    for d in range(70):
        h = k4nza_health.record_size(f, d, time.strftime("%Y-%m-%d", time.gmtime(1_800_000_000 + d * 86400)))
    assert len(h) == k4nza_health.HISTORY_DAYS


def test_skystats_size_missing_folder(tmp_path):
    k4nza_health._size_cache.update(t=0.0, bytes=None)
    r = k4nza_health.skystats_size(str(tmp_path / "nope"), tmp_path / "h.json")
    assert r == {"bytes": None, "growth_per_month_bytes": None}
    (tmp_path / "db").mkdir()
    (tmp_path / "db" / "a").write_bytes(b"x" * 1000)
    k4nza_health._size_cache.update(t=0.0, bytes=None)
    r = k4nza_health.skystats_size(str(tmp_path / "db"), tmp_path / "h.json")
    assert r["bytes"] == 1000


# ---------------------------------------------------------------- SD card errors


def _ext4(tmp_path, name="mmcblk0p2", count="0", first="0", last="0"):
    d = tmp_path / name
    d.mkdir(parents=True)
    (d / "errors_count").write_text(count + "\n")
    (d / "first_error_time").write_text(first + "\n")
    (d / "last_error_time").write_text(last + "\n")
    return tmp_path


def test_disk_errors_none(tmp_path, monkeypatch):
    monkeypatch.setattr(k4nza_health, "_root_block_name", lambda path="/": "mmcblk0p2")
    r = k4nza_health.disk_errors("/", _ext4(tmp_path))
    assert r == {"count": 0, "first_epoch": None, "last_epoch": None, "state": "ok"}


def test_disk_errors_failing_card(tmp_path, monkeypatch):
    monkeypatch.setattr(k4nza_health, "_root_block_name", lambda path="/": "mmcblk0p2")
    r = k4nza_health.disk_errors("/", _ext4(tmp_path, count="57", first="1796170000", last="1796175000"))
    assert r["state"] == "bad" and r["count"] == 57
    assert r["first_epoch"] == 1796170000 and r["last_epoch"] == 1796175000


def test_disk_errors_unknown_when_not_ext4(tmp_path, monkeypatch):
    monkeypatch.setattr(k4nza_health, "_root_block_name", lambda path="/": "sda1")
    assert k4nza_health.disk_errors("/", tmp_path)["state"] == "unknown"
    monkeypatch.setattr(k4nza_health, "_root_block_name", lambda path="/": None)
    assert k4nza_health.disk_errors("/", tmp_path)["state"] == "unknown"


def test_card_health_without_file_check(tmp_path, monkeypatch):
    monkeypatch.setattr(k4nza_health, "_root_block_name", lambda path="/": "mmcblk0p2")
    r = k4nza_health.card_health("/", _ext4(tmp_path), tmp_path / "none.json", tmp_path / "status")
    assert r["state"] == "ok" and r["damaged_files"] is None and r["files_checked_epoch"] is None


def test_card_health_damaged_files_mark_the_card_bad(tmp_path, monkeypatch):
    monkeypatch.setattr(k4nza_health, "_root_block_name", lambda path="/": "mmcblk0p2")
    res = tmp_path / "filecheck.json"
    res.write_text('{"epoch": 1796170000, "seconds": 400, "count": 2, "files": ["/usr/lib/a.ko.xz", "/usr/lib/b.ko.xz"]}')
    r = k4nza_health.card_health("/", _ext4(tmp_path), res, tmp_path / "status")
    assert r["state"] == "bad" and r["count"] == 0
    assert r["damaged_files"] == 2 and r["damaged_list"][0] == "/usr/lib/a.ko.xz"
    assert r["files_checked_epoch"] == 1796170000


def test_card_health_clean_check_stays_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(k4nza_health, "_root_block_name", lambda path="/": "mmcblk0p2")
    res = tmp_path / "filecheck.json"
    res.write_text('{"epoch": 1796170000, "seconds": 400, "count": 0, "files": []}')
    ext4 = _ext4(tmp_path)
    r = k4nza_health.card_health("/", ext4, res, tmp_path / "status")
    assert r["state"] == "ok" and r["damaged_files"] == 0
    res.write_text("not json")
    assert k4nza_health.card_health("/", ext4, res, tmp_path / "status")["damaged_files"] is None


def test_card_health_ignores_a_check_older_than_the_last_install(tmp_path, monkeypatch):
    # a check that ran before (or during) an update may have caught files being replaced
    monkeypatch.setattr(k4nza_health, "_root_block_name", lambda path="/": "mmcblk0p2")
    res = tmp_path / "filecheck.json"
    res.write_text('{"epoch": 1796170000, "seconds": 400, "count": 1, "files": ["/usr/bin/x"]}')
    status = tmp_path / "status"
    status.write_text("")
    os.utime(status, (1796170100, 1796170100))
    r = k4nza_health.card_health("/", _ext4(tmp_path), res, status)
    assert r["state"] == "ok" and r["damaged_files"] is None
    os.utime(status, (1796169000, 1796169000))
    assert k4nza_health.card_health("/", tmp_path, res, status)["state"] == "bad"


MB = 1024**2


def _writes(written, now, uptime=None):
    return k4nza_health.disk_writes(written=written, now=now, uptime=uptime, device="mmcblk0")


def test_disk_writes_since_boot_until_an_hour_of_samples():
    k4nza_health._write_samples.clear()
    # just started: nothing to say yet
    assert _writes(10 * MB, now=100.0, uptime=600)["state"] == "measuring"
    k4nza_health._write_samples.clear()
    # app just started but the Pi has been up 2 days: average since boot
    w = _writes(600 * MB, now=100.0, uptime=2 * 86400)
    assert w["bytes_per_day"] == 300 * MB and w["hours"] == 24 and w["state"] == "ok"


def test_disk_writes_over_the_last_day():
    k4nza_health._write_samples.clear()
    t = 1000.0
    for hour in range(0, 31):
        # 10 MB an hour for the first 6 hours, then 2 MB an hour
        written = 60 * MB + (hour - 6) * 2 * MB if hour > 6 else hour * 10 * MB
        w = _writes(written, now=t + hour * 3600, uptime=10 * 86400)
    # only the last 24 hours count: 2 MB/h -> 48 MB a day
    assert abs(w["bytes_per_day"] - 48 * MB) < MB
    assert w["hours"] == 24
    # samples stay few (one per 5 minutes at most, about a day's worth)
    assert len(k4nza_health._write_samples) <= 30


def test_disk_writes_warn_and_reboot():
    k4nza_health._write_samples.clear()
    _writes(0, now=0.0, uptime=7200)
    w = _writes(int(0.5 * 1024**3), now=3600.0)  # 0.5 GB in an hour = 12 GB a day
    assert w["state"] == "warn"
    # counter went down: the Pi restarted, measuring starts over
    assert _writes(5 * MB, now=7200.0, uptime=300)["state"] == "measuring"


def test_bytes_written_from_the_stat_file(tmp_path):
    stat = tmp_path / "stat"
    stat.write_text("  4785  1010  311838  1503   9120  8200  1048576  31470  0  9030  33020\n")
    assert k4nza_health.read_bytes_written(stat) == 1048576 * 512
    assert k4nza_health.read_bytes_written(tmp_path / "missing") is None
    assert k4nza_health.read_bytes_written(None) is None
