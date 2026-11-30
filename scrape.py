#!/usr/bin/env python3
"""Download every Jussieu schedule from planning.upmc.fr and build data.json.

data.json holds, for each day and each room, the times when the room is busy.
The web page (index.html) uses it to find the rooms that are free right now.

Usage:  python scrape.py [output_file]     (default: data.json)
Only the Python standard library is needed.
"""
import datetime
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://planning.upmc.fr"
USER_AGENT = "salles-libres-jussieu/1.0 (student project)"
WORKERS = 6          # parallel downloads (stay polite with the university server)
TIMEOUT = 150        # seconds; big groups can take ~30 s to answer
TRIES = 3
MAX_FAILED_RATIO = 0.10  # if more groups than this fail, keep the old data.json

# Keep only real teaching rooms: "24.34.105", "56.66.201BIS", "AMPHI.25", "ATRIUM.245".
# This drops "ANNULE", "EN.ATTENTE.SALLE", halls, etc.
ROOM_RE = re.compile(r"^(\d\d\.\d\d\.\d{3}[A-Z]*|AMPHI\.[A-Z0-9]+|ATRIUM\.\d+)$")


def get(url):
    last_error = None
    for attempt in range(TRIES):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as e:  # network error, timeout, HTTP error...
            last_error = e
            time.sleep(5 * (attempt + 1))
    raise last_error


def list_groups():
    html = get(BASE + "/jussieu/")
    return sorted(set(re.findall(r'href="/jussieu/([^"/]+)/"', html)))


def date_window(code):
    """Read the period covered by the planning (e.g. today -> today + 12 days)."""
    html = get(f"{BASE}/jussieu/{urllib.parse.quote(code)}/")
    deb = re.search(r'debRequete\s*=\s*"(\d+)/(\d+)/(\d+)"', html)
    fin = re.search(r'finRequete\s*=\s*"(\d+)/(\d+)/(\d+)"', html)
    if not (deb and fin):
        return None
    iso = lambda m: f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    return iso(deb), iso(fin)


def group_events(code):
    url = f"{BASE}/jsoncal.aspx?code={urllib.parse.quote(code)}&groupId=&jsoncallback=cb"
    text = get(url).strip()
    if not (text.startswith("cb(") and text.endswith(")")):
        raise ValueError("unexpected answer: " + text[:80])
    return json.loads(text[3:-1])


def minutes(stamp):
    # "2026-11-30T13:45:00.000+10:00": the "+10:00" is wrong on the server side,
    # the time is really Paris local time, so we only read the clock part.
    return int(stamp[11:13]) * 60 + int(stamp[14:16])


def merge(intervals):
    out = []
    for start, end in sorted(intervals):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def main():
    output = sys.argv[1] if len(sys.argv) > 1 else "data.json"
    t0 = time.time()
    groups = list_groups()
    print(f"{len(groups)} groups found", flush=True)
    if not groups:
        sys.exit("No group found: the site may have changed.")

    results, failed = {}, []

    def work(code):
        try:
            return code, group_events(code), None
        except Exception as e:
            return code, None, e

    with ThreadPoolExecutor(WORKERS) as pool:
        for i, (code, events, error) in enumerate(pool.map(work, groups), 1):
            if error is None:
                results[code] = events
            else:
                failed.append(code)
                print(f"  FAILED {code}: {error}", flush=True)
            if i % 25 == 0:
                print(f"  {i}/{len(groups)} done", flush=True)

    if len(failed) > MAX_FAILED_RATIO * len(groups):
        sys.exit(f"{len(failed)} groups failed: data.json NOT updated.")

    busy, rooms = {}, set()
    for events in results.values():
        for e in events:
            room = (e.get("salle") or "").strip().upper()
            if not ROOM_RE.match(room):
                continue
            rooms.add(room)
            day = e["start"][:10]
            start = minutes(e["start"])
            end = minutes(e["end"]) if e["end"][:10] == day else 24 * 60
            if end > start:
                busy.setdefault(day, {}).setdefault(room, set()).add((start, end))

    # Keep every room seen in earlier runs: a room with no class in the next
    # 2 weeks is free, it must not disappear from the list.
    try:
        with open(output, encoding="utf-8") as f:
            rooms |= {r for r in json.load(f).get("rooms", []) if ROOM_RE.match(r)}
    except (OSError, ValueError):
        pass

    window = date_window(groups[0])
    days = sorted(busy)
    first, last = window if window else (days[0], days[-1])

    data = {
        "updated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "from": first,
        "to": last,
        "groups": len(groups),
        "failed": sorted(failed),
        "rooms": sorted(rooms),
        "busy": {d: {r: merge(v) for r, v in sorted(busy[d].items())} for d in days},
    }
    with open(output, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
    print(f"OK: {len(rooms)} rooms, days {first} -> {last}, "
          f"{len(failed)} failed groups, {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
