# Fixture shape adapted from Spectral by Stephen Paul, MIT (native/tests/check_readers.py, test/secplus).
"""#504: Security+ 1.0 named by rtl_433's Secplus-v1 decoder, receive only, and the remotes cards."""
import json

from ops_agent import remotes_rx as rx
from ops_gui import decoders_panel as dp

FIXED = 123456789      # remote id 4572473, id1/id0/switch from its last three trinary digits


def _event(rolling, fixed=FIXED, **kw):
    j = {"time": "2026-12-19 10:00:00", "model": "Secplus-v1", "id0": 0, "id1": 1, "fixed": str(fixed),
         "rolling": str(rolling), "rssi": -3.2}
    j.update(kw)
    return json.dumps(j)


RECORDED = "\n".join([
    "rtl_433 version 23.11 branch  at 202311281352 inputs file rtl_tcp RTL-SDR",
    '{"time" : "2026-12-19 10:00:00", "model" : "Acurite-Tower", "id" : 9, "temperature_C" : 4.1}',
    _event(1000),
    _event(1000),            # a held button repeats the same counter
    _event(1002),
    _event(1006),
    "not json {",
])


def test_listen_cmd_is_receive_only_json():
    cmd = rx.secplus_listen_cmd(390.0, 10, gain=30)
    assert cmd[:3] == ["rtl_433", "-f", "390000000"]
    assert "-F" in cmd and cmd[cmd.index("-F") + 1] == "json" and "-R" not in cmd
    assert cmd[cmd.index("-T") + 1] == "10" and cmd[-2:] == ["-g", "30"]


def test_parses_recorded_output_and_skips_the_rest():
    got = rx.secplus_from_json(RECORDED)
    assert [r["counter"] for r in got] == [1000, 1000, 1002, 1006]
    idn = got[0]["identity"]
    assert idn["remote_id"] == FIXED // 27 and got[0]["replayable"] is False


def test_rtl433_names_win_over_derived():
    r = rx.secplus_from_rtl433(json.loads(_event(4, remote_id=1234, button_id="left")))
    assert r["identity"]["remote_id"] == 1234 and r["identity"]["button"] == "left"
    assert rx.secplus_from_rtl433({"model": "Secplus-v1", "fixed": "x", "rolling": 1}) is None
    assert rx.secplus_from_rtl433({"model": "Secplus-v1", "fixed": str(3 ** 20), "rolling": 1}) is None
    assert rx.secplus_from_rtl433({"model": "Other"}) is None


def test_summary_counter_is_read_only_evidence():
    lines = rx.secplus_summary(rx.secplus_from_json(RECORDED))
    assert len(lines) == 1
    assert "read only" in lines[0] and "3 presses seen" in lines[0] and "rolling code should" in lines[0]


def test_listen_fails_closed_when_busy():
    ok, msg, got = rx.listen_secplus(lock=lambda: False, runner=lambda c, t: 1 / 0)
    assert not ok and "Busy" in msg and got == []


def test_listen_runs_each_band():
    seen = []
    ok, msg, got = rx.listen_secplus(lock=lambda: True, runner=lambda c, t: seen.append(c[2]) or RECORDED)
    assert ok and seen == ["315000000", "390000000"] and len(got) == 8 and "315 and 390" in msg


def test_cards_state_limits_plainly():
    specs = {s.key: s for s in dp.EXTRAS}
    assert "replayed or opened" in specs["remotes"].note and "KeeLoq" in specs["remotes"].note
    assert "read-only" in specs["secplus"].note and specs["secplus"].tools == ("rtl_433",)
    assert isinstance(dp.make_adapter("secplus"), dp.SecplusAdapter)
    assert "cannot be replayed or opened" in rx.KEELOQ_NOTE


def test_secplus_adapter_lists_readings():
    a = dp.SecplusAdapter(listen=lambda: (True, "4 heard", rx.secplus_from_json(RECORDED)))
    a._background = lambda job: job()
    ok, msg = a.start()
    assert ok and any("Security+ 1.0: remote" in ln for ln in a.lines())
    assert any("does not transmit" in ln for ln in a.lines())


def test_remotes_adapter_says_cannot_be_replayed_once():
    import json
    from tests.test_remotes_rx import _keeloq_bits
    from ops_gui.decoders_panel import RemotesAdapter
    from ops_agent import remotes_rx
    b = _keeloq_bits(0x1234567, 4, 9)
    sp = {"model": "Secplus-v1", "fixed": 5 * 27 + 9, "rolling": 30, "remote_id": 5}
    recs = {"a": {"rows": [{"bits": 66, "binary": b}]}, "b": {"rows": [{"bits": 66, "binary": b}]},
            "c": {"secplus": sp}}
    ad = RemotesAdapter(listing=lambda: [{"file": k} for k in recs], read=recs.get)
    ad.start()
    text = "\n".join(ad.lines())
    assert text.count(remotes_rx.KEELOQ_NOTE) == 1
    assert "cannot be replayed" in text
    assert "Security+ 1.0: remote 5" in text and remotes_rx.SECPLUS_NOTE in text
