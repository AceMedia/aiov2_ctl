"""Passive room/car sweep evidence assembled from Everything's existing receivers."""
import math

from ops_agent import macmakers
from . import bt_memory, bt_trackers, survey

# Example listening windows, not an exhaustive list of surveillance frequencies.
BANDS = ((315, 316), (433, 435), (863, 870), (902, 928), (1200, 1300))
CAMERA_MAKERS = ('hikvision', 'dahua', 'reolink', 'wyze', 'axis communications', 'amcrest', 'arlo technologies')
MAX_ROWS = 100
GUIDE = ('Sweep: walk around the room or car, then move away and check again. Keep Wi-Fi and Bluetooth listening '
         'and use the SDR tab to listen near 315, 433, 868, 915 and 1200–1300 MHz where supported. '
         'Hold each frequency for at least 10 seconds, then return here and Stop for the report. Only already enabled radios are used.')


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def fresh(row, now):
    last = row.get('last')
    return number(last) and 0 <= now - last <= survey.HEARD_NOW


def rows(snapshot, key, now):
    if not isinstance(snapshot, dict) or not fresh({'last': snapshot.get('t')}, now):
        return None
    values = snapshot.get(key)
    if not isinstance(values, list):
        return None
    return [r for r in values if isinstance(r, dict) and fresh(r, now)][:MAX_ROWS]


def observe(now, wifi, bluetooth, metrics, mine=lambda _addr: False):
    """Keep only fresh metadata; no packet bodies, network names or advertisement payloads."""
    out = {}
    aps, stations = rows(wifi, 'aps', now), rows(wifi, 'stations', now)
    if aps is not None and stations is not None:
        devices = {}
        for row in aps + stations:
            addr = bt_memory.normalise(row.get('mac') or row.get('bssid'))
            if not addr:
                continue
            maker = macmakers.lookup(addr)
            camera = any(name in maker.lower() for name in CAMERA_MAKERS)
            frames = row.get('frames')
            if camera or type(frames) is int and frames >= 0:
                devices[addr] = [addr, maker[:100] if camera else '', frames if type(frames) is int else None]
        out['wifi'] = list(devices.values())
    bt = rows(bluetooth, 'devices', now)
    if bt is not None:
        out['bt'] = []
        for row in bt:
            addr = bt_memory.normalise(row.get('addr'))
            if addr and not mine(addr):
                tracker = bt_trackers.identify(row)
                out['bt'].append([addr, tracker['label'] if tracker else ''])
    mhz, floor, stations = (metrics.get(k) for k in ('mhz', 'noise_db', 'stations'))
    if number(mhz) and number(floor) and type(stations) is int and stations >= 0:
        out['rf'] = [mhz, floor, stations]
    return out


def report(session):
    """Rebuild the report from recorded observations, including after reopening a session."""
    wifi, bt, rf, coverage = {}, {}, {}, set()
    for sample in sorted(session.samples, key=lambda s: s['ts']):
        obs = sample.get('sweep')
        if not isinstance(obs, dict):
            continue
        now = sample['ts']
        for kind, dest, size in (('wifi', wifi, 3), ('bt', bt, 2)):
            values = obs.get(kind)
            if not isinstance(values, list):
                continue
            coverage.add(kind)
            for row in values[:MAX_ROWS * 2]:
                if not isinstance(row, list) or len(row) != size or not bt_memory.normalise(row[0]) or not isinstance(row[1], str):
                    continue
                dest.setdefault(row[0], []).append((now, row[1], row[2] if kind == 'wifi' else sample))
        reading = obs.get('rf')
        if isinstance(reading, list) and len(reading) == 3 and all(number(x) for x in reading):
            coverage.add('rf')
            mhz, floor, count = reading
            for band in BANDS:
                if band[0] <= mhz <= band[1]:
                    entry = rf.setdefault(band, [0, 0, floor, floor])
                    entry[0] += 1
                    entry[1] = max(entry[1], count)
                    entry[2] = min(entry[2], floor)
                    entry[3] = max(entry[3], floor)
    lines = ['Counter-surveillance sweep', 'Hints for inspection only. Ordinary devices and radio signals can produce these readings.']
    findings = []
    for addr, hits in wifi.items():
        maker = next((h[1] for h in hits if h[1]), '')
        bursts = sum(0 < b[0] - a[0] <= 15 and type(a[2]) is int and type(b[2]) is int
                     and b[2] - a[2] >= 10 for a, b in zip(hits, hits[1:]))
        if maker or bursts >= 3:
            why = ([f'camera-associated registered maker {maker}'] if maker else [])
            if bursts >= 3:
                why.append(f'data-frame count rose by at least 10 in {bursts} short intervals (both directions)')
            findings.append(f'Wi-Fi {addr}: ' + '; '.join(why))
    for addr, hits in bt.items():
        if hits[-1][0] - hits[0][0] < 30 or len(hits) < 4:
            continue
        places = []
        for _, _, s in hits:
            lat, lon = s.get('lat'), s.get('lon')
            if number(lat) and number(lon) and -90 <= lat <= 90 and -180 <= lon <= 180:
                bt_memory.add_place(places, lat, lon, metres=100)
        label = next((h[1] for h in hits if h[1]), 'Bluetooth address')
        findings.append(f'Bluetooth {addr}: {label}, heard {len(hits)} times over '
                        f'{int(hits[-1][0] - hits[0][0])} s; {len(places)} separated GPS places (100 m).')
    lines.extend(findings[:30] or ['No Wi-Fi or Bluetooth hints met the rules in the available readings.'])
    if len(findings) > 30:
        lines.append(f'{len(findings) - 30} further address hints omitted from this short report.')
    for band in BANDS:
        label = f'RF {band[0]}–{band[1]} MHz'
        if band in rf:
            n, peak, low, high = rf[band]
            lines.append(f'{label}: {n} tuned readings, up to {peak:g} station candidates; relative floor {low:g} to {high:g} dB.')
        else:
            lines.append(f'{label}: no current tuned reading recorded.')
    lines.append('Sources with fresh observations: ' + (', '.join(sorted(coverage)) or 'none') + '.')
    lines.append('Channel hopping misses traffic; frame counts do not identify video. Bluetooth addresses can rotate. '
                 'Repeated sightings alone do not establish movement or ownership. RF readings cover only tuned windows, '
                 'and ordinary transmissions are expected. A clear report cannot rule out a hidden device.')
    return lines
