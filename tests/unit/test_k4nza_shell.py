"""K4NZA: the shell helpers in feeder-update (and other scripts), run in bash with
stand-ins for curl and df. Needs bash; the jq ones also need jq (both are on
GitHub's Ubuntu runners)."""

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ADSB = Path(__file__).parents[2] / "src/modules/adsb-feeder/filesystem/root/opt/adsb"
BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(BASH is None, reason="needs bash")
needs_jq = pytest.mark.skipif(BASH is None or shutil.which("jq") is None, reason="needs bash and jq")


def function(script, name):
    """The text of one shell function from a script."""
    text = (ADSB / script).read_text()
    m = re.search(rf"^(?:function )?{name}\(\) \{{(?: [^\n]*\}}\n|\n.*?^\}}\n)", text, re.S | re.M)
    assert m, f"{name} not found in {script}"
    return m.group(0)


def run(code, cwd=None):
    return subprocess.run([BASH, "-c", code + "\n"], capture_output=True, text=True, cwd=cwd)


def _sh(path):
    return str(path).replace("\\", "/")


TAGS = "k4nza-v3.0.15-42\nk4nza-v3.0.15-43\nk4nza-v3.0.15-44"


def _pick(curl_body):
    code = function("feeder-update", "k4nza_pick_release")
    curl = "curl() { return 22; }" if curl_body is None else f"curl() {{ printf '%s' '{curl_body}'; }}"
    return run(f"{curl}\n{code}\nk4nza_pick_release $'{TAGS.replace(chr(10), chr(92) + 'n')}'").stdout.strip()


@needs_jq
def test_installs_the_published_release_not_a_newer_tag():
    # -44 was tagged but its build (and release page) isn't finished yet
    assert _pick('{"tag_name": "k4nza-v3.0.15-43"}') == "k4nza-v3.0.15-43"


@needs_jq
def test_newest_tag_when_github_has_no_answer():
    assert _pick(None) == "k4nza-v3.0.15-44"
    assert _pick('{"message": "API rate limit exceeded"}') == "k4nza-v3.0.15-44"


@needs_jq
def test_release_must_be_one_of_the_tags():
    assert _pick('{"tag_name": "something-else"}') == "k4nza-v3.0.15-44"


@needs_jq
def test_changelog_flag_set(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text('{"a": 1, "_ADSBIM_SEEN_CHANGELOG": true}')
    run(function("feeder-update", "k4nza_mark_changelog_unseen") + f"k4nza_mark_changelog_unseen '{_sh(cfg)}'")
    assert '"_ADSBIM_SEEN_CHANGELOG": false' in cfg.read_text()
    assert not (tmp_path / "config.json.upd").exists()


@needs_jq
def test_broken_config_json_is_left_alone(tmp_path):
    # jq fails on it: the old code replaced config.json with an empty file
    cfg = tmp_path / "config.json"
    cfg.write_text('{"a": 1, broken')
    r = run(function("feeder-update", "k4nza_mark_changelog_unseen") + f"k4nza_mark_changelog_unseen '{_sh(cfg)}'")
    assert cfg.read_text() == '{"a": 1, broken'
    assert not (tmp_path / "config.json.upd").exists()
    assert "left unchanged" in r.stdout


def _free_space(free_mb):
    df = f"df() {{ echo 'Filesystem 1048576-blocks Used Available Capacity Mounted'; echo '/dev/root 30000 1000 {free_mb} 5% /'; }}"
    code = (
        "exec 3>&1\n"
        + function("feeder-update", "exit_with_message")
        + "K4NZA_MIN_FREE_MB=500\n"
        + df
        + "\n"
        + function("feeder-update", "k4nza_check_free_space")
        + "k4nza_check_free_space\necho carried-on"
    )
    return run(code)


@needs_bash
def test_update_stops_when_the_card_is_nearly_full():
    r = _free_space(320)
    assert r.returncode == 1
    assert "carried-on" not in r.stdout
    assert "320 MB free" in r.stdout and "Nothing was changed" in r.stdout


@needs_bash
def test_update_goes_on_with_enough_space():
    r = _free_space(48000)
    assert r.returncode == 0 and "carried-on" in r.stdout


def _stub(bindir, name, body):
    f = bindir / name
    f.write_text("#!/bin/bash\n" + body + "\n", newline="\n")
    f.chmod(0o755)


def _copy_script(tmp_path, script, replacements):
    text = (ADSB / script).read_text()
    for old, new in replacements.items():
        text = text.replace(old, new)
    out = tmp_path / Path(script).name
    out.write_text(text, newline="\n")
    return out


needs_flock = pytest.mark.skipif(BASH is None or shutil.which("flock") is None, reason="needs bash and flock")


@needs_flock
def test_second_os_update_waits_for_the_first(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    bindir = tmp_path / "bin"
    bindir.mkdir()
    _stub(bindir, "apt-get", '[ "$1" = update ] && sleep 3; exit 0')
    for name in ("dpkg", "systemctl"):
        _stub(bindir, name, "exit 0")
    script = _copy_script(tmp_path, "scripts/update-os", {"/run/": f"{_sh(run_dir)}/"})
    env = dict(os.environ, PATH=f"{bindir}{os.pathsep}{os.environ['PATH']}")
    marker = run_dir / "k4nza-os-update.running"

    first = subprocess.Popen([BASH, str(script)], env=env)
    for _ in range(50):
        if marker.exists():
            break
        time.sleep(0.1)
    assert marker.exists()
    second = subprocess.run([BASH, str(script)], env=env, timeout=10)
    assert second.returncode == 0
    # the second run must not remove the first one's "running" marker
    assert marker.exists() and marker.read_text().strip() == str(first.pid)
    first.wait(timeout=20)
    assert not marker.exists()
    assert "already running" in (run_dir / "adsb-feeder-image.log").read_text()


def _log2disk(tmp_path, state="running", lines=10, recent_save=False):
    log = tmp_path / "adsb-feeder-image.log"
    log.write_text("line\n" * lines)
    logdir = tmp_path / "logs"
    logdir.mkdir(exist_ok=True)
    if recent_save:
        (logdir / "adsb-setup.log.2026-12-02+10-00-00.zst").write_text("x")
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    _stub(bindir, "systemctl", f'[ "$1" = is-system-running ] && echo {state}; exit 0')
    _stub(bindir, "zstd", 'while [ $# -gt 0 ]; do case "$1" in -o) cp "$IN" "$2"; shift;; -*) ;; *) IN="$1";; esac; shift; done')
    script = _copy_script(
        tmp_path,
        "scripts/log2disk.sh",
        {"LOG=/run/adsb-feeder-image.log": f"LOG={_sh(log)}", "LOGDIR=/opt/adsb/logs": f"LOGDIR={_sh(logdir)}"},
    )
    env = dict(os.environ, PATH=f"{bindir}{os.pathsep}{os.environ['PATH']}")
    subprocess.run([BASH, str(script), "--on-stop"], env=env, timeout=10)
    return len(list(logdir.glob("*.zst"))), log.read_text()


@needs_bash
def test_log_saved_on_a_normal_stop(tmp_path):
    assert _log2disk(tmp_path) == (1, "")


@needs_bash
def test_crash_loop_does_not_write_a_file_every_restart(tmp_path):
    # saved under 10 minutes ago and the log is small: it stays in RAM for now
    saved, left = _log2disk(tmp_path, recent_save=True)
    assert saved == 1 and left.count("line") == 10


@needs_bash
def test_big_log_or_shutdown_always_saved(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert _log2disk(tmp_path / "a", lines=2500, recent_save=True)[0] == 2
    assert _log2disk(tmp_path / "b", state="stopping", recent_save=True)[0] == 2


def _reboots(tmp_path, code):
    f = tmp_path / "netdog-reboots"
    prelude = (
        f"REBOOTS_FILE={_sh(f)}\n"
        + function("scripts/netdog.sh", "recent_reboots")
        + function("scripts/netdog.sh", "record_reboot")
    )
    return run(prelude + code).stdout.strip(), f


@needs_bash
def test_netdog_counts_only_the_last_day(tmp_path):
    now = int(time.time())
    (tmp_path / "netdog-reboots").write_text(f"{now - 90000}\n{now - 3600}\n{now - 60}\n")
    out, _ = _reboots(tmp_path, "recent_reboots")
    assert out == "2"


@needs_bash
def test_netdog_record_drops_old_entries(tmp_path):
    now = int(time.time())
    (tmp_path / "netdog-reboots").write_text(f"{now - 200000}\n{now - 3600}\n")
    out, f = _reboots(tmp_path, "record_reboot; recent_reboots")
    assert out == "2"
    assert len(f.read_text().split()) == 2
