"""Tests for the status card at the bottom of the menu."""

from types import SimpleNamespace
from unittest.mock import patch

from flask import Response

from utils import k4nza_status

from tests.unit.test_k4nza_api_access import _make

OK = {"state": "ok"}
RX = {"pps": 40, "mps": 1284, "uptime": 3600}


def test_all_good():
    s = k4nza_status.summary(RX, True, OK, OK, OK)
    assert s == {"state": "good", "headline": "All systems normal", "line": "Receiving 1,284 msg/s", "update": ""}


def test_slow_rate_keeps_a_decimal():
    s = k4nza_status.summary({"pps": 0.4, "mps": 3.4, "uptime": 3600}, True, OK, OK, OK)
    assert s["line"] == "Receiving 3.4 msg/s"


def test_radio_problems():
    assert k4nza_status.summary({"nosdr": 1}, True, OK, OK, OK)["headline"] == "No radio set up"
    assert k4nza_status.summary(None, True, OK, OK, OK)["state"] == "bad"
    quiet = k4nza_status.summary({"pps": 0, "mps": 2, "uptime": 600}, True, OK, OK, OK)
    assert quiet["state"] == "warn" and quiet["headline"] == "No aircraft positions"
    starting = k4nza_status.summary({"pps": 0, "mps": 0, "uptime": 10}, True, OK, OK, OK)
    assert starting["state"] == "good" and starting["line"] == "Radio starting…"


def test_no_radio_expected():
    # e.g. an AIS-only station: no reception line, no radio warning
    s = k4nza_status.summary(None, False, OK, OK, OK)
    assert s["state"] == "good" and s["line"] == ""


def test_worst_problem_first():
    s = k4nza_status.summary(RX, True, {"state": "warn"}, OK, {"state": "bad"})
    assert s["state"] == "bad"
    assert s["headline"] == "2 things need attention"
    assert s["line"] == "Receiving 1,284 msg/s"
    s = k4nza_status.summary(None, False, {"state": "warn"}, {"state": "bad"}, OK)
    assert s["line"] == "Storage errors found"


def test_updates():
    assert k4nza_status.summary(RX, True, OK, OK, OK, update_tag="k4nza-v3.0.15-48")["update"] == "Update available · -48"
    assert k4nza_status.summary(RX, True, OK, OK, OK, os_count=12)["update"] == "Pi OS updates available (12)"
    assert k4nza_status.summary(RX, True, OK, OK, OK, reboot_needed=True)["update"] == "Restart to finish updates"


def test_only_a_later_build_is_an_update():
    assert k4nza_status.newer("k4nza-v3.0.15-48", "k4nza-v3.0.15-47")
    assert not k4nza_status.newer("k4nza-v3.0.15-47", "k4nza-v3.0.15-47")
    assert not k4nza_status.newer("k4nza-v3.0.15-47", "k4nza-v3.0.15-48")
    assert k4nza_status.newer("k4nza-v3.0.15-48", "unknown")
    assert not k4nza_status.newer("", "k4nza-v3.0.15-47")


def test_cors_only_for_skystats_on_the_same_host():
    co = k4nza_status.cors_origin
    assert co("http://adsb-feeder.local:5173", "adsb-feeder.local", 5173) == "http://adsb-feeder.local:5173"
    assert co("http://192.168.1.20:5173", "192.168.1.20:80", "5173") == "http://192.168.1.20:5173"
    assert co("http://[fe80::1]:5173", "[fe80::1]", 5173) == "http://[fe80::1]:5173"
    assert co("http://evil.example:5173", "adsb-feeder.local", 5173) is None
    assert co("http://adsb-feeder.local:8080", "adsb-feeder.local", 5173) is None
    assert co("http://adsb-feeder.local", "adsb-feeder.local", 5173) is None
    assert co(None, "adsb-feeder.local", 5173) is None


def test_endpoint_needs_login():
    _, client = _make()
    resp = client.get("/api/k4nza/status")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


@patch("utils.k4nza_health.read_throttled", return_value=0)
@patch("utils.k4nza_health.card_health", return_value=OK)
@patch("utils.k4nza_health.sd_usage", return_value=OK)
@patch("utils.k4nza_updates.os_status", return_value={"count": 0, "reboot_needed": False})
@patch("utils.k4nza_updates.latest_release_nowait", return_value={})
def test_endpoint_answers_skystats_only(*_mocks):
    im, client = _make(logged_in=True)
    # the real stage2_stats returns a Flask Response, as the API answers
    im.stage2_stats = lambda: Response(
        '[{"pps": 5, "mps": 100, "uptime": 900, "planes": 3, "tplanes": 9}]', mimetype="application/json"
    )
    im.undervoltage_epoch = 0
    im._d.is_enabled.side_effect = lambda tag: tag == "base_config"
    values = {"aggregator_choice": "all", "skystatsport": 5173, "under_voltage": False}
    im._d.env_by_tags.side_effect = lambda tags: SimpleNamespace(value=values.get(tags, ""))
    resp = client.get("/api/k4nza/status", headers={"Origin": "http://localhost:x"})
    assert resp.status_code == 200
    assert resp.get_json()["line"] == "Receiving 100 msg/s"
    assert "Access-Control-Allow-Origin" not in resp.headers
    resp = client.get("/api/k4nza/status", headers={"Origin": "http://localhost:5173"})
    assert resp.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    assert resp.headers["Access-Control-Allow-Credentials"] == "true"
