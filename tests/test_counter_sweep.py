from ops_gui import counter_sweep as sweep, everything


ADDR = '00:11:22:33:44:55'
BT = '00:11:22:33:44:66'


def test_sweep_fresh_metadata_and_report(monkeypatch, tmp_path):
    monkeypatch.setattr(sweep.macmakers, 'lookup', lambda _addr: 'Hikvision')
    session = everything.Session()
    session.add({'k': 'start', 'ts': 100, 'sweep': True})
    for now in range(100, 141, 5):
        wifi = {'t': now, 'aps': [], 'stations': [{'mac': ADDR, 'last': now, 'frames': now * 5}]}
        bt = {'t': now, 'devices': [{'addr': BT, 'last': now}, {'addr': ADDR, 'last': now}]}
        evidence = sweep.observe(now, wifi, bt, {'mhz': 433.92, 'noise_db': -45, 'stations': 2},
                                 mine=lambda addr: addr == ADDR)
        assert evidence['bt'] == [[BT, '']]
        session.add({'k': 'sample', 'ts': now, 'lat': 53 + (now - 100) / 10000, 'lon': -1, 'sweep': evidence})
    path = tmp_path / 'session.jsonl'
    path.write_text(everything.bookmark_text(everything.session_records(session)))
    saved = everything.load(path)
    report = '\n'.join(sweep.report(saved))
    assert 'Hikvision' in report
    assert 'data-frame count rose' in report
    assert f'Bluetooth {BT}' in report
    assert 'up to 2 station candidates' in report
    assert '315–316 MHz: no current tuned reading' in report
    assert 'Bluetooth ' + ADDR not in report


def test_missing_and_stale_data_cannot_create_findings():
    assert sweep.observe(100, {'t': 90}, {'t': 90}, {}) == {}
    assert sweep.observe(100, {'t': 100, 'aps': [], 'stations': []},
                         {'t': 100, 'devices': [{'addr': BT, 'last': 80}]}, {}) == {'wifi': [], 'bt': []}
    session = everything.Session()
    session.add({'k': 'sample', 'ts': 100, 'sweep': {'wifi': [['invalid', 'camera', 50]], 'bt': True, 'rf': [433, None, 1]}})
    assert 'No Wi-Fi or Bluetooth hints' in '\n'.join(sweep.report(session))
