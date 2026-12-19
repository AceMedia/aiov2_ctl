import json
from types import SimpleNamespace

from ops_gui import flock_view, notify, walkmap


def _win(on):
    told = []
    return SimpleNamespace(settings={"flock_watch": on}, notify_user=lambda *a: told.append(a)), told


def test_off_means_nothing_is_scored():
    win, told = _win(False)
    assert flock_view.check_wifi(win, [{"ssid": "Flock-a1b2c3", "bssid": "b4:1e:52:00:00:01"}]) == {}
    assert flock_view.check_ble(win, [{"addr": "b4:1e:52:00:00:01", "name": "FS-1234"}]) == {}
    assert told == [] and not hasattr(win, "flock_watch")


def test_on_marks_and_alerts_once_through_one_shared_watch():
    win, told = _win(True)
    aps = [{"ssid": "Flock-a1b2c3", "bssid": "b4:1e:52:00:00:01", "rssi": -60},
           {"ssid": "Home", "bssid": "00:11:22:33:44:55", "rssi": -50}]
    hits = flock_view.check_wifi(win, aps)
    assert list(hits) == ["b4:1e:52:00:00:01"]
    hit = hits["b4:1e:52:00:00:01"]
    assert flock_view.mark(hit).startswith("Flock camera? (")
    assert "hint, not proof" in flock_view.tip(hit)
    assert told and told[0][0] == "flock"
    flock_view.check_wifi(win, aps)
    assert len(told) == 1                       # repeat alerts are held back by the Watch
    assert flock_view.shared(win) is win.flock_watch
    assert flock_view.mark(None) == "" and flock_view.tip(None) == ""


def test_flock_is_a_notification_source():
    assert "flock" in notify.DEFAULTS and "flock" in dict(notify.SOURCES)
    assert "gnss" in notify.DEFAULTS


def _fix_win(on=True, fix=True):
    win, _told = _win(on)
    tpv = {"mode": 3, "lat": 53.123456789, "lon": -1.5} if fix else {"mode": 1}
    win.snap = {"rails": {"GPS": "on"}}
    win.position = SimpleNamespace(poll=lambda: None, current=lambda: tpv, forget=lambda: None)
    return win


HIT = {"addr": "b4:1e:52:00:00:01", "name": "Flock-a1b2c3", "source": "Wi-Fi", "level": "high", "score": 90,
       "rssi": -61, "why": [["SSID starts with Flock-", 60]]}


def _lines(tmp_path):
    path = tmp_path / flock_view.SIGHTINGS_NAME
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def test_sighting_written_with_fix_and_read_back_by_walkmap(tmp_path):
    rec = flock_view.record_sighting(_fix_win(), HIT, now=1000.0, directory=str(tmp_path))
    assert rec and _lines(tmp_path) == [rec]
    assert rec["lat"] == 53.123457 and rec["level"] == "high" and rec["why"] == [["SSID starts with Flock-", 60]]
    rows = walkmap.read_flock(999, 1001, str(tmp_path))
    assert [r["addr"] for r in rows] == ["b4:1e:52:00:00:01"] and rows[0]["rssi"] == -61


def test_no_sighting_without_fix_or_with_watch_off(tmp_path):
    assert flock_view.record_sighting(_fix_win(fix=False), HIT, 1000.0, str(tmp_path)) is None
    assert flock_view.record_sighting(_fix_win(on=False), HIT, 1000.0, str(tmp_path)) is None
    win, _ = _win(True)                                          # no GPS rail at all
    assert flock_view.record_sighting(win, HIT, 1000.0, str(tmp_path)) is None
    assert _lines(tmp_path) == []


def test_sightings_are_deduped_per_camera(tmp_path):
    win, d = _fix_win(), str(tmp_path)
    assert flock_view.record_sighting(win, HIT, 1000.0, d)
    assert flock_view.record_sighting(win, HIT, 1010.0, d) is None
    assert flock_view.record_sighting(win, dict(HIT, addr="b4:1e:52:00:00:02"), 1010.0, d)
    assert flock_view.record_sighting(win, HIT, 1000.0 + flock_view.FLOCK_DEDUPE_SECONDS, d)
    assert len(_lines(tmp_path)) == 3


def test_sightings_file_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(flock_view, "SIGHTINGS_MAX_BYTES", 600)
    win = _fix_win()
    for i in range(10):
        flock_view.record_sighting(win, dict(HIT, addr=f"b4:1e:52:00:00:{i:02x}"), 1000.0 + i, str(tmp_path))
    assert (tmp_path / flock_view.SIGHTINGS_NAME).stat().st_size <= 600
    assert (tmp_path / (flock_view.SIGHTINGS_NAME + ".1")).exists()


def test_check_wifi_records_each_hit(tmp_path, monkeypatch):
    monkeypatch.setattr(walkmap, "log_dir", lambda: str(tmp_path))
    flock_view.check_wifi(_fix_win(), [{"ssid": "Flock-a1b2c3", "bssid": "b4:1e:52:00:00:01", "rssi": -60}])
    assert [r["addr"] for r in _lines(tmp_path)] == ["b4:1e:52:00:00:01"]
