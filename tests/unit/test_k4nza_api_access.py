"""K4NZA: which /api endpoints need the login, and that the settings endpoints
can't be read by other websites (no Access-Control-Allow-Origin)."""

import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from app import AdsbIm


class _Env:
    def __init__(self, value):
        self.value = value
        self._value = value

    def list_get(self, idx):
        return self.value


def _make(choice="all", logged_in=False):
    with patch("app.Data") as data_cls, patch("app.System"), patch("app.RouteManager"):
        data = MagicMock()
        data.version_file = tempfile.mktemp(prefix="k4nza_version_")
        data.proxy_routes = []
        data.env_by_tags.return_value = MagicMock(valuestr="v3.0.15-44")
        data_cls.return_value = data
        im = AdsbIm()
    values = {"aggregator_choice": choice, "readsb_device_type": "", "base_version": "v3.0.15-44"}
    data.env_by_tags.side_effect = lambda tags: _Env(values.get(tags if isinstance(tags, str) else tags[0], "x"))
    data.is_enabled.return_value = False
    data.list_is_enabled.return_value = False
    data._env = [SimpleNamespace(tags=["lon"], _value=-94.5, list_get=lambda i: -94.5)]
    im._d = data
    im._auth = MagicMock()
    im._auth.is_authenticated.return_value = logged_in
    im.get_lat_lon_alt = lambda: (39.0, -94.5, 300)
    return im, im.app.test_client()


def _to_login(resp):
    return resp.status_code == 302 and "/login" in resp.headers.get("Location", "")


@pytest.mark.parametrize(
    "path",
    ["/api/micro_settings", "/api/base_info", "/api/scan_wifi", "/api/k4nza/nas_backup_status", "/api/ip_info"],
)
def test_private_api_needs_login(path):
    _, client = _make()
    assert _to_login(client.get(path))


@pytest.mark.parametrize("path", ["/api/get_temperatures.json", "/api/k4nza/map/map.css", "/api/status/adsblol"])
def test_public_api_stays_open(path):
    _, client = _make()
    assert not _to_login(client.get(path))


def test_pre_update_backup_open_for_the_update_script():
    # feeder-update calls it with curl (no login session); the handler itself
    # only answers 127.0.0.1
    _, client = _make()
    assert not _to_login(client.post("/api/k4nza/pre_update_backup", data={"kind": "feeder"}))


def test_micro_feeder_settings_open_for_stage2():
    _, client = _make(choice="micro")
    assert not _to_login(client.get("/api/micro_settings"))
    assert not _to_login(client.get("/api/base_info"))


@pytest.mark.parametrize("path", ["/api/micro_settings", "/api/base_info"])
def test_no_cross_site_read_header(path):
    _, client = _make(logged_in=True)
    resp = client.get(path)
    assert resp.status_code == 200
    assert "Access-Control-Allow-Origin" not in resp.headers
