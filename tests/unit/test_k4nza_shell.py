"""K4NZA: the shell helpers in feeder-update (and other scripts), run in bash with
stand-ins for curl and df. Needs bash; the jq ones also need jq (both are on
GitHub's Ubuntu runners)."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ADSB = Path(__file__).parents[2] / "src/modules/adsb-feeder/filesystem/root/opt/adsb"
BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(BASH is None, reason="needs bash")
needs_jq = pytest.mark.skipif(BASH is None or shutil.which("jq") is None, reason="needs bash and jq")


def function(script, name):
    """The text of one shell function from a script."""
    text = (ADSB / script).read_text()
    m = re.search(rf"^{name}\(\) \{{(?: [^\n]*\}}\n|\n.*?^\}}\n)", text, re.S | re.M)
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
