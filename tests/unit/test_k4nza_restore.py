"""K4NZA: restoring a backup only touches the files the restore page offered."""

from unittest.mock import MagicMock, patch

import app as app_module
import pytest


@pytest.mark.parametrize(
    "name",
    [".env", "config.json", "custom_aggregators.csv", "ultrafeeder/globe_history/", "ultrafeeder/graphs1090/"],
)
def test_offered_names_allowed(name):
    assert app_module.restorable_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "../victim",
        "../../home",
        "/etc",
        "ultrafeeder/../../victim/",
        "ultrafeeder/../",
        "ultrafeeder/./",
        "ultrafeeder/",
        "ultrafeeder/a/b/",
        "skystats/",
        "config.json/../x",
    ],
)
def test_other_names_refused(name):
    assert not app_module.restorable_name(name)


def _restore(tmp_path, form):
    me = MagicMock()  # the steps after the file moves (restart etc.) are not under test
    me._d._env = []
    with (
        patch.object(app_module, "get_adsb_base_dir", return_value=str(tmp_path / "adsb")),
        patch.object(app_module.subprocess, "call"),
    ):
        app_module.AdsbIm.restore_post(me, form)


def _setup(tmp_path):
    config = tmp_path / "adsb" / "config"
    (config / "restore" / "ultrafeeder" / "globe_history").mkdir(parents=True)
    (config / "restore" / "ultrafeeder" / "globe_history" / "new").write_text("new")
    (config / "restore" / "custom_aggregators.csv").write_text("new csv")
    (config / "ultrafeeder" / "globe_history").mkdir(parents=True)
    (config / "ultrafeeder" / "globe_history" / "old").write_text("old")
    (config / "custom_aggregators.csv").write_text("old csv")
    victim = tmp_path / "adsb" / "victim"
    victim.mkdir()
    (victim / "keep").write_text("keep")
    return config, victim


def test_path_breakout_does_not_delete(tmp_path):
    config, victim = _setup(tmp_path)
    _restore(tmp_path, {"../victim": "1", "../../adsb/victim": "1", str(victim): "1"})
    assert (victim / "keep").read_text() == "keep"


def test_offered_files_are_restored(tmp_path):
    config, victim = _setup(tmp_path)
    _restore(tmp_path, {"custom_aggregators.csv": "1", "ultrafeeder/globe_history/": "1"})
    assert (config / "custom_aggregators.csv").read_text() == "new csv"
    assert (config / "custom_aggregators.csv.dist").read_text() == "old csv"
    assert (config / "ultrafeeder" / "globe_history" / "new").read_text() == "new"
    assert not (config / "ultrafeeder" / "globe_history" / "old").exists()
    assert (victim / "keep").exists()


def test_name_not_in_the_backup_is_skipped(tmp_path):
    config, _ = _setup(tmp_path)
    # offered names that the uploaded zip didn't contain leave the current files alone
    _restore(tmp_path, {"ultrafeeder/graphs1090/": "1"})
    assert (config / "ultrafeeder" / "globe_history" / "old").exists()
