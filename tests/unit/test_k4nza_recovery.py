"""K4NZA: the recovery page on port 1089 knows K4NZA releases and never goes
online just to show the page."""

import importlib.util
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

APP = Path(__file__).parents[2] / "src/modules/adsb-feeder/filesystem/root/opt/adsb/adsb-setup/recovery-app.py"


@pytest.fixture
def rec(tmp_path):
    spec = importlib.util.spec_from_file_location("k4nza_recovery_app", APP)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # Flask finds the templates next to the module
    spec.loader.exec_module(mod)
    mod.BASE_DIR = str(tmp_path)
    mod.auth.is_authenticated = lambda: True
    mod.app.config["TESTING"] = True
    return mod


def _versions(tmp_path, current="k4nza-v3.0.15-44", prev="k4nza-v3.0.15-43"):
    (tmp_path / "k4nza.version").write_text(current + "\n")
    if prev is not None:
        (tmp_path / "k4nza.version.prev").write_text(prev + "\n")


def test_versions_from_the_k4nza_files(rec, tmp_path):
    _versions(tmp_path)
    assert rec.get_current_version() == "k4nza-v3.0.15-44"
    assert rec.get_previous_version() == "k4nza-v3.0.15-43"


@pytest.mark.parametrize("prev", ["k4nza-v3.0.15-44", "k4nza-v3.0.15-20", "v3.0.15", "", None])
def test_no_previous_when_it_cannot_go_back(rec, tmp_path, prev):
    # same as installed, before the kept tags (-33), not a K4NZA tag, or missing
    _versions(tmp_path, prev=prev)
    assert rec.get_previous_version() is None


def test_page_load_stays_offline(rec, tmp_path):
    _versions(tmp_path)
    with (
        patch.object(rec.subprocess, "run", side_effect=AssertionError("went online")),
        patch.object(rec.subprocess, "Popen", side_effect=AssertionError("started something")),
    ):
        for path in ("/", "/anything/else"):
            resp = rec.app.test_client().get(path)
            assert resp.status_code == 200
            body = resp.get_data(as_text=True)
            assert "Go back to k4nza-v3.0.15-43" in body and "Reinstall k4nza-v3.0.15-44" in body


def _start(rec, path):
    with patch.object(rec.subprocess, "Popen", return_value=MagicMock()) as popen, patch.object(rec.time, "sleep"):
        resp = rec.app.test_client().get(path)
    return resp, popen


def test_go_back_asks_feeder_update_for_the_previous_release(rec, tmp_path):
    _versions(tmp_path)
    resp, popen = _start(rec, "/rollback")
    assert resp.status_code == 302
    assert (tmp_path / "k4nza-update-target").read_text().strip() == "k4nza-v3.0.15-43"
    popen.assert_called_once()
    assert popen.call_args[0][0] == ["/opt/adsb/feeder-update"]


def test_reinstall_current_release(rec, tmp_path):
    _versions(tmp_path)
    resp, popen = _start(rec, "/recover-to/k4nza-v3.0.15-44")
    assert resp.status_code == 302
    assert (tmp_path / "k4nza-update-target").read_text().strip() == "k4nza-v3.0.15-44"


def test_newest_release_clears_an_old_request(rec, tmp_path):
    _versions(tmp_path)
    (tmp_path / "k4nza-update-target").write_text("k4nza-v3.0.15-40\n")
    resp, popen = _start(rec, "/recover-to/latest")
    assert resp.status_code == 302
    assert not (tmp_path / "k4nza-update-target").exists()
    popen.assert_called_once()


@pytest.mark.parametrize("target", ["main", "v3.0.15", "k4nza-v3.0.15-44;reboot", "..%2F..%2Fetc"])
def test_only_k4nza_releases(rec, tmp_path, target):
    _versions(tmp_path)
    resp, popen = _start(rec, f"/recover-to/{target}")
    assert resp.status_code != 302  # refused (or just the page), nothing started
    popen.assert_not_called()
    assert not (tmp_path / "k4nza-update-target").exists()
