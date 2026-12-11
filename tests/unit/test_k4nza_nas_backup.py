"""Tests for the nightly NAS backup (scheduling, settings, pruning, the backup run itself)."""

import os
import stat
from datetime import datetime
from unittest.mock import patch

import pytest
from utils import k4nza_nas_backup as nas

GOOD = {
    "enabled": True,
    "host": "192.168.1.50",
    "share": "k4nza-backup",
    "folder": "",
    "user": "k4nza",
    "password": "p@ss, word=1",
    "time": "03:00",
    "frequency": "daily",
    "weekday": 6,
    "keep": 3,
}


def test_validate_accepts_good_settings():
    assert nas.validate(GOOD) == []
    assert nas.validate(dict(GOOD, host="DS1522.local", folder="Pi 5 feeder")) == []


@pytest.mark.parametrize(
    "change",
    [
        {"host": ""},
        {"host": "nas;rm -rf /"},
        {"share": "a/b"},
        {"share": "a,b"},
        {"folder": ".."},
        {"folder": "a/b"},
        {"user": ""},
        {"user": "a,uid=0"},
        {"password": ""},
        {"password": "a\nusername=x"},
        {"time": "3am"},
        {"time": "24:00"},
        {"keep": 0},
        {"keep": "x"},
    ],
)
def test_validate_rejects_bad_settings(change):
    assert nas.validate(dict(GOOD, **change))


def test_settings_round_trip_and_password_file_is_private(tmp_path):
    nas.save_settings(tmp_path, GOOD)
    assert nas.load_settings(tmp_path) == GOOD
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(tmp_path / nas.SETTINGS_NAME).st_mode) == 0o600
    shown = nas.public_settings(GOOD)
    assert "password" not in shown and shown["has_password"] is True


def test_load_settings_defaults_when_missing_or_broken(tmp_path):
    assert nas.load_settings(tmp_path) == nas.DEFAULTS
    (tmp_path / nas.SETTINGS_NAME).write_text("not json")
    assert nas.load_settings(tmp_path) == nas.DEFAULTS


def test_due_only_inside_the_window_and_once_per_night():
    at = datetime(2026, 11, 14, 3, 0, 30)
    assert nas.due(GOOD, {}, datetime(2026, 11, 14, 2, 59)) is None
    slot = nas.due(GOOD, {}, at)
    assert slot == "2026-11-14 03:00"
    assert nas.due(GOOD, {"done_slot": slot}, at) is None
    # Pi was off at 3 am: still runs later that morning, but not 13 hours later
    assert nas.due(GOOD, {}, datetime(2026, 11, 14, 9, 0)) == slot
    assert nas.due(GOOD, {}, datetime(2026, 11, 14, 16, 0)) is None
    assert nas.due(dict(GOOD, enabled=False), {}, at) is None


def test_due_handles_a_late_evening_time_after_midnight():
    late = dict(GOOD, time="23:30")
    assert nas.due(late, {}, datetime(2026, 11, 15, 1, 0)) == "2026-11-14 23:30"


def test_failed_run_retries_after_an_hour():
    at = datetime(2026, 11, 14, 3, 0)
    status = {"attempt_slot": "2026-11-14 03:00", "next_retry": at.timestamp() + 3600}
    assert nas.due(GOOD, status, at) is None
    assert nas.due(GOOD, status, datetime(2026, 11, 14, 4, 1)) == "2026-11-14 03:00"


def test_record_result_marks_slot_done_or_schedules_retry(tmp_path):
    s = nas.record_result(tmp_path, False, "NAS off", 0, "2026-11-14 03:00")
    assert s["ok"] is False and "done_slot" not in s and s["next_retry"] > s["last_attempt"]
    s = nas.record_result(tmp_path, True, "Saved", 123, "2026-11-14 03:00")
    assert s["ok"] and s["done_slot"] == "2026-11-14 03:00" and s["last_bytes"] == 123


def test_prune_keeps_newest_and_never_touches_other_folders(tmp_path):
    for name in ["2026-11-10_030000", "2026-11-11_030000", "2026-11-12_030000", "2026-11-13_030000"]:
        (tmp_path / name).mkdir()
    (tmp_path / "2026-11-09_030000.partial").mkdir()
    (tmp_path / "my photos").mkdir()
    (tmp_path / "2026-11-01").mkdir()
    removed = nas.prune(tmp_path, 2)
    assert sorted(removed) == ["2026-11-09_030000.partial", "2026-11-10_030000", "2026-11-11_030000"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "2026-11-01",
        "2026-11-12_030000",
        "2026-11-13_030000",
        "my photos",
    ]


def test_mount_errors_are_explained_in_plain_english():
    assert "login" in nas._explain_mount_error("mount error(13): Permission denied", "nas")
    assert "share name" in nas._explain_mount_error("mount error(2): No such file or directory", "nas")
    assert "switched on" in nas._explain_mount_error("mount error(112): Host is down", "nas")


def _fake_mount(tmp_path):
    return (
        patch.object(nas, "MOUNT_POINT", tmp_path),
        patch.object(nas, "mount", return_value=(True, "")),
        patch.object(nas, "unmount"),
    )


def test_run_backup_writes_a_dated_folder_and_prunes(tmp_path):
    p1, p2, p3 = _fake_mount(tmp_path)
    with p1, p2, p3 as unmount:
        base = tmp_path / "k4nza"
        base.mkdir()
        for name in ["2026-01-01_030000", "2026-01-02_030000", "2026-01-03_030000"]:
            (base / name).mkdir()

        def dump(path):
            path.write_bytes(b"PGDMP" + b"x" * 100)
            return True, ""

        ok, message, total = nas.run_backup(GOOD, "k4nza", lambda f: f.write(b"zip"), dump)
        assert ok, message
        assert total == 108
        runs = sorted(p.name for p in base.iterdir())
        assert len(runs) == 3 and "2026-01-01_030000" not in runs
        newest = base / runs[-1]
        assert sorted(p.name.split("-")[0] for p in newest.iterdir()) == ["adsb", "skystats"]
        unmount.assert_called()
    assert nas.progress()["running"] is False


def test_run_backup_cleans_up_when_the_database_dump_fails(tmp_path):
    p1, p2, p3 = _fake_mount(tmp_path)
    with p1, p2, p3 as unmount:
        ok, message, _ = nas.run_backup(GOOD, "k4nza", lambda f: f.write(b"zip"), lambda path: (False, "db down"))
        assert not ok and "db down" in message
        assert list((tmp_path / "k4nza").iterdir()) == []
        unmount.assert_called()


def test_run_backup_without_skystats_saves_settings_only(tmp_path):
    p1, p2, p3 = _fake_mount(tmp_path)
    with p1, p2, p3:
        ok, message, _ = nas.run_backup(dict(GOOD, folder="pi5"), "k4nza", lambda f: f.write(b"zip"), None)
        assert ok and "SkyStats is off" in message
        (run,) = (tmp_path / "pi5").iterdir()
        assert [p.suffix for p in run.iterdir()] == [".backup"]


def test_run_backup_reports_an_unreachable_nas(tmp_path):
    with patch.object(nas, "mount", return_value=(False, "Could not reach the NAS")):
        ok, message, _ = nas.run_backup(GOOD, "k4nza", lambda f: None, None)
    assert not ok and "reach" in message
    assert nas.progress()["running"] is False


def test_only_one_backup_at_a_time(tmp_path):
    nas._lock.acquire()
    try:
        assert nas.run_backup(GOOD, "k4nza", lambda f: None, None)[0] is False
        assert nas.test_connection(GOOD, "k4nza")[0] is False
    finally:
        nas._lock.release()


# ---------------------------------------------------------------- the Backup page form


def _post(tmp_path, form):
    from types import SimpleNamespace

    import app as app_module
    from flask import Flask

    flask_app = Flask(__name__)
    flask_app.secret_key = "test"
    flask_app.add_url_rule("/backup", "backup", lambda: "")
    fake = SimpleNamespace(_d=SimpleNamespace(config_path=tmp_path), _nas_site_name=lambda: "k4nza")
    with flask_app.test_request_context("/k4nza/nas-backup", method="POST", data=form):
        resp = app_module.AdsbIm.k4nza_nas_backup_post(fake)
        from flask import get_flashed_messages

        return resp, get_flashed_messages()


def _form(**change):
    form = {
        "nas_enabled": "on",
        "nas_host": GOOD["host"],
        "nas_share": GOOD["share"],
        "nas_folder": "",
        "nas_user": GOOD["user"],
        "nas_password": GOOD["password"],
        "nas_time": "03:00",
        "nas_keep": "3",
        "action": "save",
    }
    form.update(change)
    return {k: v for k, v in form.items() if v is not None}


def test_page_save_and_keep_password_when_left_empty(tmp_path):
    resp, messages = _post(tmp_path, _form())
    assert resp.status_code == 302 and resp.location.endswith("/backup#nas")
    assert nas.load_settings(tmp_path) == GOOD
    assert "every night at 03:00" in messages[0]
    _post(tmp_path, _form(nas_password="", nas_keep="7"))
    saved = nas.load_settings(tmp_path)
    assert saved["password"] == GOOD["password"] and saved["keep"] == 7


def test_page_typo_never_overwrites_working_settings(tmp_path):
    nas.save_settings(tmp_path, GOOD)
    _, messages = _post(tmp_path, _form(nas_host="", nas_password=""))
    assert nas.load_settings(tmp_path) == GOOD
    assert any("NAS address" in m for m in messages)


def test_page_test_button_does_not_switch_backup_on(tmp_path):
    with patch.object(nas, "test_connection", return_value=(True, "Connected")):
        _, messages = _post(tmp_path, _form(action="test"))
    assert messages == ["✓ Connected"]
    saved = nas.load_settings(tmp_path)
    assert saved["enabled"] is False and saved["host"] == GOOD["host"]


def test_page_first_save_waits_for_the_chosen_time(tmp_path):
    with patch.object(nas, "current_slot", return_value="2026-11-14 03:00"):
        _post(tmp_path, _form())
    assert nas.load_status(tmp_path)["done_slot"] == "2026-11-14 03:00"


def test_mount_refuses_a_share_that_is_not_really_mounted(tmp_path):
    # mount says OK, but nothing is mounted: never write into /run (memory)
    ok_run = __import__("subprocess").CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    with (
        patch.object(nas, "MOUNT_POINT", tmp_path / "mnt"),
        patch.object(nas, "CRED_FILE", tmp_path / "cred"),
        patch.object(nas, "ensure_cifs", return_value=(True, "")),
        patch.object(nas, "unmount"),
        patch.object(nas, "_run", return_value=ok_run),
        patch.object(nas.os.path, "ismount", return_value=False),
    ):
        ok, message = nas.mount(GOOD, log=lambda *a: None)
    assert not ok
    assert "did not stay connected" in message
    assert not (tmp_path / "cred").exists()


# ---------------------------------------------------------------- how often


@pytest.mark.parametrize("change", [{"frequency": "hourly"}, {"weekday": 7}, {"weekday": "x"}])
def test_validate_rejects_bad_schedule(change):
    assert nas.validate(dict(GOOD, **change))


def test_old_settings_file_gets_nightly_default(tmp_path):
    old = {k: v for k, v in GOOD.items() if k not in ("frequency", "weekday")}
    nas._write_json(tmp_path / nas.SETTINGS_NAME, old)
    s = nas.load_settings(tmp_path)
    assert s["frequency"] == "daily" and s["weekday"] == 6 and nas.validate(s) == []


def test_every_6_hours_slots_and_window():
    s = dict(GOOD, frequency="6h", time="03:00")
    assert nas.due(s, {}, datetime(2026, 12, 1, 9, 30)) == "2026-12-01 09:00"
    assert nas.due(s, {}, datetime(2026, 12, 1, 2, 0)) == "2026-11-30 21:00"
    assert nas.due(s, {}, datetime(2026, 12, 1, 23, 59)) == "2026-12-01 21:00"
    # the window closes an hour before the next slot
    assert nas.due(s, {}, datetime(2026, 12, 1, 14, 30)) is None
    assert nas.due(s, {"done_slot": "2026-12-01 09:00"}, datetime(2026, 12, 1, 10, 0)) is None


def test_every_12_hours():
    s = dict(GOOD, frequency="12h", time="06:30")
    assert nas.due(s, {}, datetime(2026, 12, 1, 18, 31)) == "2026-12-01 18:30"
    assert nas.due(s, {}, datetime(2026, 12, 1, 7, 0)) == "2026-12-01 06:30"


def test_weekly_only_on_the_chosen_day():
    s = dict(GOOD, frequency="weekly", weekday=6, time="03:00")  # Sunday
    assert nas.due(s, {}, datetime(2026, 12, 6, 4, 0)) == "2026-12-06 03:00"  # a Sunday
    assert nas.due(s, {}, datetime(2026, 12, 7, 4, 0)) is None  # Monday
    assert nas.due(s, {}, datetime(2026, 12, 6, 2, 0)) is None  # Sunday, before the time


def test_describe_schedule():
    assert nas.describe(GOOD) == "every night at 03:00"
    assert nas.describe(dict(GOOD, frequency="6h")) == "every 6 hours (starting 03:00)"
    assert nas.describe(dict(GOOD, frequency="weekly", weekday=0)) == "every Monday at 03:00"


def test_page_saves_frequency_and_day(tmp_path):
    _, messages = _post(tmp_path, _form(nas_frequency="weekly", nas_weekday="2"))
    saved = nas.load_settings(tmp_path)
    assert saved["frequency"] == "weekly" and saved["weekday"] == 2
    assert "every Wednesday at 03:00 and before every update" in messages[0]


# ---------------------------------------------------------------- backup before an update


def test_update_anyway_is_one_time_and_per_kind(tmp_path):
    with patch.object(nas, "UPDATE_ANYWAY_FILE", tmp_path / "anyway"):
        nas.allow_update_anyway("os")
        assert nas.take_update_anyway("feeder") is False  # wrong kind uses it up
        nas.allow_update_anyway("os")
        assert nas.take_update_anyway("os") is True
        assert nas.take_update_anyway("os") is False


def _pre_update(tmp_path, kind="os", remote="127.0.0.1", headers=None, run=None):
    from types import SimpleNamespace

    import app as app_module
    from flask import Flask

    fake = SimpleNamespace(
        _d=SimpleNamespace(config_path=tmp_path),
        _nas_site_name=lambda: "k4nza",
        _nas_dump_skystats=lambda: None,
        _replay_path=lambda: None,
        write_backup_zip=lambda f, include_graphs: None,
    )
    with (
        patch.object(nas, "PRE_UPDATE_FILE", tmp_path / "pre.json"),
        patch.object(nas, "UPDATE_ANYWAY_FILE", tmp_path / "anyway"),
        patch.object(nas, "run_backup", run or (lambda *a, **k: (True, "Saved 1 MB", 1))),
        Flask(__name__).test_request_context(
            "/api/k4nza/pre_update_backup",
            method="POST",
            data={"kind": kind},
            headers=headers or {},
            environ_base={"REMOTE_ADDR": remote},
        ),
    ):
        return app_module.AdsbIm.k4nza_pre_update_backup(fake), nas.load_pre_update()


def test_pre_update_only_from_the_pi_itself(tmp_path):
    resp, _ = _pre_update(tmp_path, remote="192.168.0.92")
    assert resp.status_code == 403
    resp, _ = _pre_update(tmp_path, headers={"X-Forwarded-For": "192.168.0.92"})
    assert resp.status_code == 403


def test_pre_update_without_nas_lets_the_update_run(tmp_path):
    result, saved = _pre_update(tmp_path)
    assert result["ok"] is True and result["skipped"] is True
    assert "not set up" in saved["message"]


def test_pre_update_backup_failure_blocks_then_update_anyway(tmp_path):
    nas.save_settings(tmp_path, GOOD)
    fail = lambda *a, **k: (False, "Could not reach the NAS", 0)  # noqa: E731
    result, saved = _pre_update(tmp_path, run=fail)
    assert result["ok"] is False and saved["kind"] == "os"
    assert "did not run" in saved["message"] and "Could not reach the NAS" in saved["message"]
    assert nas.load_status(tmp_path)["ok"] is False
    (tmp_path / "anyway").write_text("os\n")
    result, _ = _pre_update(tmp_path, run=fail)
    assert result["ok"] is True and "Update anyway" in result["message"]


def test_pre_update_backup_success(tmp_path):
    nas.save_settings(tmp_path, GOOD)
    result, _ = _pre_update(tmp_path, kind="feeder")
    assert result["ok"] is True and result["skipped"] is False
    assert "before the feeder update" in result["message"]


# ---------------------------------------------------------------- -47: hourly schedules, replay history, restore


def test_every_hour_and_every_3_hours():
    s = dict(GOOD, frequency="1h", time="00:15")
    assert nas.due(s, {}, datetime(2026, 12, 11, 9, 20)) == "2026-12-11 09:15"
    assert nas.due(s, {}, datetime(2026, 12, 11, 9, 55)) == "2026-12-11 09:15"
    assert nas.due(s, {}, datetime(2026, 12, 11, 10, 10)) is None  # 55 min: window (45 min) closed
    assert nas.retry_seconds(s) == 900
    s3 = dict(GOOD, frequency="3h", time="03:00")
    assert nas.due(s3, {}, datetime(2026, 12, 11, 7, 30)) == "2026-12-11 06:00"
    assert nas.due(s3, {}, datetime(2026, 12, 11, 8, 30)) is None
    assert nas.retry_seconds(s3) == 3600
    assert nas.describe(s) == "every hour (at minute 15)"
    assert nas.describe(s3) == "every 3 hours (starting 03:00)"
    assert nas.validate(s) == [] and nas.validate(s3) == []


def _gh(root, days, today_files=("t.json",)):
    for day in days:
        y, m, d = day.split("-")
        p = root / y / m / d / "traces" / "ab"
        p.mkdir(parents=True)
        for name in today_files:
            (p / name).write_text(day)
        (root / y / m / d / "heatmap").mkdir()
        (root / y / m / d / "heatmap" / "00.bin.ttf").write_bytes(b"h" * 10)
    (root / "internal_state").mkdir(exist_ok=True)
    (root / "internal_state" / "blob").write_text("x")
    (root / "autogain").mkdir(exist_ok=True)
    (root / "autogain" / "gain").write_text("49.6")


def test_mirror_replay_copies_only_new_files_and_marks_finished_days(tmp_path):
    src, dest = tmp_path / "gh", tmp_path / "nas" / "replay-history"
    _gh(src, ["2026-12-08", "2026-12-10", "2026-12-11"])
    today = datetime(2026, 12, 11, 15, 0)
    files, size = nas.mirror_replay(src, dest, today=today)
    assert files == 7 and size > 0  # 3 days x 2 files + autogain, never internal_state
    assert not (dest / "internal_state").exists()
    assert (dest / "2026" / "12" / "08" / "heatmap" / "00.bin.ttf").read_bytes() == b"h" * 10
    # only the day before yesterday is finished
    assert sorted(p.name for p in (dest / nas.REPLAY_DONE_DIR).iterdir()) == ["2026-12-08"]
    # second run: nothing new
    assert nas.mirror_replay(src, dest, today=today) == (0, 0)
    # a finished day is not even looked at again; today's changed file is copied
    (src / "2026" / "12" / "08" / "heatmap" / "00.bin.ttf").write_bytes(b"changed!!!!")
    (src / "2026" / "12" / "11" / "heatmap" / "00.bin.ttf").write_bytes(b"more data now")
    files, _ = nas.mirror_replay(src, dest, today=today)
    assert files == 1
    assert (dest / "2026" / "12" / "11" / "heatmap" / "00.bin.ttf").read_bytes() == b"more data now"
    assert nas.replay_days(dest) == ["2026-12-08", "2026-12-10", "2026-12-11"]


def test_restore_replay_only_adds_missing_files(tmp_path):
    nas_copy, pi = tmp_path / "nas", tmp_path / "pi"
    _gh(nas_copy, ["2026-12-01", "2026-12-11"])
    (nas_copy / nas.REPLAY_DONE_DIR).mkdir()
    (nas_copy / nas.REPLAY_DONE_DIR / "2026-12-01").touch()
    pi.mkdir()
    (pi / "2026" / "12" / "11" / "heatmap").mkdir(parents=True)
    (pi / "2026" / "12" / "11" / "heatmap" / "00.bin.ttf").write_bytes(b"live, newer")
    files, _ = nas.restore_replay(nas_copy, pi)
    assert (pi / "2026" / "12" / "01" / "heatmap" / "00.bin.ttf").exists()
    assert (pi / "2026" / "12" / "11" / "heatmap" / "00.bin.ttf").read_bytes() == b"live, newer"
    assert not (pi / nas.REPLAY_DONE_DIR).exists() and not (pi / "internal_state").exists()
    assert files == 4  # 12-01 trace + heatmap, 12-11 trace, autogain
    if os.name != "nt":
        assert stat.S_IMODE((pi / "2026" / "12" / "01" / "heatmap" / "00.bin.ttf").stat().st_mode) == 0o644


def test_run_backup_also_brings_replay_history_up_to_date(tmp_path):
    src = tmp_path / "gh"
    _gh(src, ["2026-12-10"])
    share = tmp_path / "share"
    share.mkdir()
    p1, p2, p3 = _fake_mount(share)
    with p1, p2, p3:
        ok, message, _ = nas.run_backup(GOOD, "k4nza", lambda f: f.write(b"zip"), None, replay_src=src)
        assert ok and "Replay history: 3 new or changed files" in message, message
        assert (share / "k4nza" / "replay-history" / "2026" / "12" / "10" / "heatmap" / "00.bin.ttf").exists()
        import time

        time.sleep(1.1)  # a new dated folder name
        ok, message, _ = nas.run_backup(GOOD, "k4nza", lambda f: f.write(b"zip"), None, replay_src=src)
        assert ok and "already up to date" in message, message
        # the replay folder is never pruned as an old backup
        nas.prune(share / "k4nza", 1)
        assert (share / "k4nza" / "replay-history").is_dir()


def test_list_and_fetch_from_the_nas(tmp_path):
    share = tmp_path / "share"
    base = share / "k4nza"
    run = base / "2026-12-10_030000"
    run.mkdir(parents=True)
    (run / "adsb-feeder-config-k4nza-2026-12-10_030000.backup").write_bytes(b"zip")
    (run / "skystats-db-k4nza-2026-12-10_030000.dump").write_bytes(b"PGDMP")
    _gh(base / "replay-history", ["2026-12-09"])
    p1, p2, p3 = _fake_mount(share)
    with p1, p2, p3:
        ok, _, info = nas.list_backups(GOOD, "k4nza")
        assert ok and info["runs"][0]["name"] == "2026-12-10_030000" and info["runs"][0]["skystats"]
        assert info["replay_days"] == ["2026-12-09"]
        restore_dir, replay_dest = tmp_path / "restore", tmp_path / "pi-gh"
        ok, message, got = nas.fetch_from_nas(GOOD, "k4nza", "2026-12-10_030000", True, False, True, restore_dir, replay_dest)
        assert ok, message
        assert got["settings"].read_bytes() == b"zip" and got["skystats"] is None
        assert (replay_dest / "2026" / "12" / "09" / "heatmap" / "00.bin.ttf").exists()
        # made-up names are refused
        assert nas.fetch_from_nas(GOOD, "k4nza", "../etc", True, False, False, restore_dir, replay_dest)[0] is False
    assert nas.restore_progress()["running"] is False
