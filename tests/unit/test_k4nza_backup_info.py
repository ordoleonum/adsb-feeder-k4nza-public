"""Tests for the Backup page sizes and the "keep replay history" choice."""

from utils import k4nza_backup_info as info


def test_sizes_count_each_part_and_are_cached(tmp_path):
    (tmp_path / "config.json").write_text("{}" * 50)
    rrd = tmp_path / "ultrafeeder" / "graphs1090" / "rrd"
    rrd.mkdir(parents=True)
    (rrd / "localhost.tar.gz").write_bytes(b"g" * 1000)
    gh = tmp_path / "ultrafeeder" / "globe_history"
    (gh / "2026" / "12" / "10" / "heatmap").mkdir(parents=True)
    (gh / "2026" / "12" / "10" / "heatmap" / "00.bin.ttf").write_bytes(b"r" * 5000)
    (gh / "internal_state").mkdir()
    (gh / "internal_state" / "big").write_bytes(b"x" * 99999)
    sky = tmp_path / "sky"
    sky.mkdir()
    (sky / "base").write_bytes(b"s" * 300)
    info.forget()
    d = info.sizes(tmp_path, str(sky), now=1000.0)
    assert d == {"settings": 100, "graphs": 1000, "replay": 5000, "replay_since": "2026-12-10", "skystats": 300}
    (sky / "more").write_bytes(b"s" * 300)
    assert info.sizes(tmp_path, str(sky), now=1100.0)["skystats"] == 300  # cached
    assert info.sizes(tmp_path, str(sky), now=2000.0)["skystats"] == 600


def test_replay_keep_line_and_the_expert_page_wins():
    assert info.replay_keep_env_line("", "") == ""
    assert info.replay_keep_env_line("365", "READSB_X=1") == "MAX_GLOBE_HISTORY=365"
    assert info.replay_keep_env_line("365", "A=1\r\nMAX_GLOBE_HISTORY=30") == ""
    assert info.replay_keep_env_line("12345", "") == ""  # not a choice
    assert info.expert_keep_days("A=1\r\n MAX_GLOBE_HISTORY=30") == "30"
    assert info.expert_keep_days("A=1") == ""
