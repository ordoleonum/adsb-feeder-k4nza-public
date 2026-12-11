"""Tests for the streamed SkyStats database download."""

import io
from unittest.mock import patch

import pytest
from utils import k4nza_skystats_db as db


class _Proc:
    def __init__(self, data, code, err=b""):
        self.stdout = io.BytesIO(data)
        self.returncode = code
        self._err = err
        self.stderr_file = None

    def wait(self, timeout=None):
        if self.stderr_file is not None:
            self.stderr_file.write(self._err)
        return self.returncode

    def kill(self):
        pass


def _run(proc):
    calls = {}

    def fake_popen(cmd, stdout=None, stderr=None, env=None):
        calls.update(cmd=cmd, env=env)
        proc.stderr_file = stderr
        return proc

    with patch.object(db.subprocess, "Popen", side_effect=fake_popen):
        return calls, b"".join(db.stream_dump("user", "s3cret", "skystats_db"))


def test_a_good_dump_streams_everything():
    calls, data = _run(_Proc(b"PGDMP" + b"x" * 3000000, 0))
    assert data.startswith(b"PGDMP") and len(data) == 3000005


def test_the_password_is_not_on_the_command_line():
    calls, _ = _run(_Proc(b"PGDMP", 0))
    assert not any("s3cret" in part for part in calls["cmd"])
    assert "PGPASSWORD" in calls["cmd"]
    assert calls["env"]["PGPASSWORD"] == "s3cret"


def test_a_failed_dump_raises_so_the_download_is_cut_off():
    with pytest.raises(db.DumpFailed, match="connection lost"):
        _run(_Proc(b"PGDMP" + b"x" * 10, 1, b"pg_dump: error: connection lost\n"))


GB = 1024**3


def test_upload_needs_room_for_the_file_plus_spare():
    assert db.upload_space_problem(10 * GB, 2 * GB) == ""
    assert "Not enough free space" in db.upload_space_problem(2 * GB, 2 * GB)
    assert db.upload_space_problem(1, None) == ""  # size unknown: checked after the upload


def test_restore_needs_room_for_the_new_database_next_to_the_old(tmp_path):
    dump = tmp_path / "x.dump"
    dump.write_bytes(b"PGDMP" + b"\0" * 1000)
    sql = tmp_path / "x.sql"
    sql.write_bytes(b"-- sql\n" * 100)
    # compressed .dump: about 5x its size, or the current database if that is bigger
    assert db.restore_space_problem(2 * GB, dump, 0) == ""
    assert "Not enough free space" in db.restore_space_problem(2 * GB, dump, 3 * GB)
    assert db.restore_space_problem(5 * GB, sql, 3 * GB) == ""


def test_restore_runs_in_the_background_one_at_a_time(tmp_path):
    import threading

    up = tmp_path / "up.dump"
    up.write_bytes(b"PGDMP")
    gate = threading.Event()

    def fake_restore(path, user, pw, name, log=print, step=lambda s: None):
        step("Loading the backup")
        gate.wait(5)
        return True, "restored"

    with patch.object(db, "restore", side_effect=fake_restore):
        assert db.start_restore(up, "u", "p", "n", log=lambda m: None)
        assert db.restore_status()["running"]
        assert not db.start_restore(up, "u", "p", "n", log=lambda m: None)
        gate.set()
        for _ in range(100):
            if not db.restore_status()["running"]:
                break
            threading.Event().wait(0.05)
    s = db.restore_status()
    assert s["ok"] is True and s["message"] == "restored" and s["finished"] > 0
    assert not up.exists()  # the upload is removed afterwards
