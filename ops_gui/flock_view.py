"""
Flock camera watch on the Bluetooth and Survey pages.

One flock.Watch is shared through the window, so a Wi-Fi sign on the Survey page can add the cross-radio bonus to a
Bluetooth sign on the Bluetooth page. Off by default (Settings > Wi-Fi > Flock camera watch); while it is off nothing
is scored and both pages look as they did. Pure helpers, no Qt, so they are tested without a screen.
Receive only: this reads what the scans already heard and sends nothing.
"""
import json
import os
import time

from ops_agent import flock

# How long the same camera stays quiet after it has been announced once (seconds).
FLOCK_DEDUPE_SECONDS = 300.0
# Where each sighting is kept (with the uConsole's position) so the walk map can show it later.
SIGHTINGS_NAME = "flock-sightings.jsonl"
SIGHTINGS_MAX_BYTES = 1024 * 1024


def enabled(win):
    settings = getattr(win, "settings", None)
    return bool(isinstance(settings, dict) and settings.get("flock_watch"))


def shared(win):
    """The window's Watch, made on first use."""
    watch = getattr(win, "flock_watch", None)
    if watch is None:
        watch = flock.Watch()
        win.flock_watch = watch
    return watch


def mark(hit):
    """Short text for a table cell, empty when there is no hit."""
    if not hit:
        return ""
    return f"Flock camera? ({hit['level']}, {hit['score']})"


def tip(hit):
    """Why it was flagged, for the tooltip."""
    if not hit:
        return ""
    why = "; ".join(f"{text} (+{points})" for text, points in hit.get("why") or [])
    return f"Flock camera watch, {hit.get('source', '')}: {why}. {flock.NOTE}"


def recently_told(seen, key, now, window=FLOCK_DEDUPE_SECONDS):
    """True (and records the time) when a camera key has not been announced within the window; False to hold
    back a repeat. `seen` is a dict (key -> last time) kept by the caller."""
    last = seen.get(key)
    if last is not None and (now - last) < window:
        return False
    seen[key] = now
    return True


def _tell(win, hit, now=None):
    notify_user = getattr(win, "notify_user", None)
    if not (hit and hit.get("alert") and notify_user):
        return
    name = hit.get("name") or hit.get("addr") or ""
    # Dedupe per camera (name plus source) within a window so the same camera does not spam every scan,
    # while a camera we have not announced recently still raises a notice.
    seen = getattr(win, "_flock_seen", None)
    if seen is None:
        seen = {}
        win._flock_seen = seen
    t = time.monotonic() if now is None else now
    if not recently_told(seen, (name, hit.get("source", "")), t):
        return
    notify_user("flock", "Possible Flock camera", f"{name} via {hit.get('source', '')} ({hit['level']}).",
                "hot" if hit["level"] == "high" else "warn")


def sightings_path(directory=None):
    """The file the walk map reads Flock sightings back from, beside the wardrive and Bluetooth logs."""
    from . import walkmap
    return os.path.join(directory or walkmap.log_dir(), SIGHTINGS_NAME)


def _fix(win):
    from . import position
    try:
        return position._coordinates(position.current(win))
    except Exception:
        return {}


def _append(path, line):
    """Append one line, keeping the file bounded: past the cap it is rolled to `<name>.1` (one old copy kept)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        if os.path.getsize(path) + len(line) > SIGHTINGS_MAX_BYTES:
            os.replace(path, path + ".1")
    except OSError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(line)


def record_sighting(win, hit, now=None, directory=None):
    """Keep where the uConsole was when it heard a possible Flock camera, for the walk map. Written only while the
    watch is on and the GPS has a fresh fix, and once per camera per FLOCK_DEDUPE_SECONDS. Returns the record
    written, or None. A file that cannot be written is never allowed to break a scan."""
    if not (hit and enabled(win)):
        return None
    t = time.time() if now is None else now
    seen = getattr(win, "_flock_logged", None)
    if seen is None:
        seen = {}
        win._flock_logged = seen
    key = (hit.get("addr") or hit.get("name") or "", hit.get("source", ""))
    if key in seen and (t - seen[key]) < FLOCK_DEDUPE_SECONDS:
        return None
    fix = _fix(win)
    if not fix:
        return None
    rssi = hit.get("rssi")
    record = {"ts": round(t, 3), "lat": fix["lat"], "lon": fix["lon"], "source": str(hit.get("source", "")),
              "name": str(hit.get("name") or "")[:80], "addr": str(hit.get("addr") or "")[:80],
              "level": str(hit.get("level", "")), "score": hit.get("score"),
              "rssi": rssi if isinstance(rssi, (int, float)) and not isinstance(rssi, bool) else None,
              "why": [[str(text), points] for text, points in hit.get("why") or []]}
    try:
        _append(sightings_path(directory), json.dumps(record) + "\n")
    except (OSError, TypeError, ValueError):
        return None
    seen[key] = t
    for k in [k for k, v in seen.items() if t - v >= FLOCK_DEDUPE_SECONDS]:
        del seen[k]                                      # bounded: old cameras drop out
    return record


def check_ble(win, devices):
    """Score each Bluetooth device. Returns {address: hit}; empty when the watch is off."""
    if not enabled(win):
        return {}
    watch, hits = shared(win), {}
    for dev in devices or []:
        hit = watch.ble(dev)
        if hit:
            hits[dev.get("addr")] = hit
            _tell(win, hit)
            record_sighting(win, hit)
    return hits


def check_wifi(win, aps):
    """Score each Survey access point. Returns {bssid: hit}; empty when the watch is off."""
    if not enabled(win):
        return {}
    watch, hits = shared(win), {}
    for ap in aps or []:
        hit = watch.wifi({"ssid": ap.get("ssid") or "<hidden>", "bssid": ap.get("bssid"), "rssi": ap.get("rssi")})
        if hit:
            hits[ap.get("bssid")] = hit
            _tell(win, hit)
            record_sighting(win, hit)
    return hits
