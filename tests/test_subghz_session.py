# Portions copyright (c) 2026 Stephen Paul, from Spectral (github.com/stephenbuildsstuff/spectral), used under the MIT licence.
"""Sub-GHz survey session (#503): presses grouped into remotes, verdicts with confidence, store and report."""
import json
import os
import time

from ops_agent import subghz_survey as sg
from tests.test_subghz_survey import BLOCK, _ev

GATE = format(0xABCDE, '020b') + '0101'
DOOR = format(0x12345, '020b') + '0001'


def _recs(*chips):
    return sg.analyse_text(''.join(_ev(c) for c in chips))


def test_presses_group_by_serial():
    groups = sg.group_presses(_recs(GATE, GATE, DOOR))
    assert [len(p) for _, p in groups] == [2, 1]
    assert groups[0][0] == 'ev1527:ABCDE'


def test_noise_is_not_a_remote():
    noise = sg.analyse_text(BLOCK % (3, 'a0'))
    assert sg.group_presses(noise) == []


def test_session_saves_judges_and_reports(tmp_path):
    got = sg.survey_session(_recs(GATE, GATE, DOOR), d=str(tmp_path), when=time.time())
    vs = got['verdicts']
    assert len(vs) == 2
    gate = vs[0]                                       # two identical presses: confirmed fixed, sorted first
    assert gate['repeats'] == 'fixed' and gate['basis'] == 'presses' and gate['replayable']
    assert gate['decoded']['serial'] == 'ABCDE' and gate['decoded']['button'] == '5'
    line = sg.verdict_line(gate)
    assert line.startswith('[FIXED 95%] serial ABCDE button 5, 2 presses')
    assert vs[1]['basis'] == 'timing' and vs[1]['presses'] == 1
    # every press kept, even two in the same second
    assert len(got['saved']) == 3 and len(set(got['saved'])) == 3
    assert len(sg.list_captures(d=str(tmp_path))) == 3
    with open(got['report']) as fh:
        rep = json.load(fh)
    assert rep['kind'] == 'subghz_survey'
    assert [r['serial'] for r in rep['remotes']] == ['ABCDE', '12345']
    assert os.path.dirname(got['report']).endswith(sg.REPORT_DIRNAME)


def test_session_with_nothing_writes_no_report(tmp_path):
    got = sg.survey_session([], d=str(tmp_path))
    assert got == {'verdicts': [], 'saved': [], 'report': '', 'noise': 0}


def test_unknown_verdict_badge():
    v = {'repeats': 'unknown', 'confidence_score': 0.3, 'presses': 1, 'summary': 'x', 'decoded': {}}
    assert sg.verdict_line(v).startswith('[UNSURE 30%], 1 press:')


def test_adapter_shows_verdicts_first(tmp_path):
    from ops_gui import decoders_panel as dp
    recs = _recs(GATE, GATE)
    a = dp.SubghzAdapter(survey=lambda: (True, '2 packages heard on 433.92 MHz', recs),
                         session=lambda r: sg.survey_session(r, d=str(tmp_path)))
    events = []
    a.on_event = events.append
    a.start()
    for _ in range(200):
        if not a.running():
            break
        time.sleep(0.01)
    assert a.lines()[0].startswith('[FIXED 95%] serial ABCDE')
    assert events[0]['fields']['serial'] == 'ABCDE' and events[0]['fields']['replayable']
    assert '1 remote, 1 fixed, report saved' in a.status


def test_adapter_fails_closed_when_busy():
    from ops_gui import decoders_panel as dp
    a = dp.SubghzAdapter(survey=lambda: (False, 'Busy: another screen has the dongle', []),
                         session=lambda r: 1 / 0)
    a.start()
    for _ in range(200):
        if not a.running():
            break
        time.sleep(0.01)
    assert a.status.startswith('Busy') and a.lines() == []
