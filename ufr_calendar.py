#!/usr/bin/env python3
"""Add data from the UFR info master calendar to data.json.

planning.upmc.fr stays the main source. This script reads the UFR info master
calendar (cal.ufr-info-p6.jussieu.fr) and adds two things in data["cal"]:

- "warnings": classes in planning rooms that the planning does NOT have
  (same room, same time). The page shows them as "maybe busy"; the room is never hidden.
- "rooms" / "busy": rooms that are only in this calendar (UFR info computer rooms,
  14.15.4xx, 24.25.3xx...), with their busy times. Only master classes are known.

The calendar needs a login: set CAL_USER and CAL_PASS (GitHub secrets).
Without them, the script does nothing.

Needs:  pip install icalendar recurring-ical-events tzdata
Usage:  python ufr_calendar.py data.json      (run it after scrape.py)
"""
import base64
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

CAL = os.environ.get("CAL_BASE", "https://cal.ufr-info-p6.jussieu.fr").rstrip("/")
CONFIG_URL = CAL + "/master/config.js"     # public file that lists the calendars
USER_AGENT = "salles-libres-jussieu/1.0 (student project)"
PARIS = ZoneInfo("Europe/Paris")
MIN_GAP = 20   # minutes; smaller differences between the two sources are ignored
TIMEOUT = 120

ROOM_RE = re.compile(r"(\d\d\.\d\d\.\d{3}[A-Z]*|ATRIUM\s*\.?\s*\d{3}|AMPHI\s*\.?\s*[A-Z0-9]+)", re.I)
UE_RE = re.compile(r"\b(U[A-Z]\d[A-Z]{2}[A-Z0-9]{3,4})\b")   # course code, e.g. UM4IN010
DAV, CALDAV = "{DAV:}", "{urn:ietf:params:xml:ns:caldav}"
PROPFIND_BODY = ('<?xml version="1.0" encoding="utf-8"?>'
                 '<D:propfind xmlns:D="DAV:"><D:prop><D:resourcetype/></D:prop></D:propfind>')
REPORT_BODY = ('<?xml version="1.0" encoding="utf-8"?>'
               '<C:calendar-query xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
               '<D:prop><C:calendar-data/></D:prop>'
               '<C:filter><C:comp-filter name="VCALENDAR"><C:comp-filter name="VEVENT"/>'
               '</C:comp-filter></C:filter></C:calendar-query>')


def request(method, url, auth=None, body=None, headers=None):
    # Never send the login to another host than the calendar server.
    if auth and urllib.parse.urlsplit(url).netloc != urllib.parse.urlsplit(CAL).netloc:
        raise ValueError("refusing to send the login to " + url)
    h = {"User-Agent": USER_AGENT}
    if auth:
        h["Authorization"] = auth
    h.update(headers or {})
    req = urllib.request.Request(url, data=body.encode() if body else None, method=method, headers=h)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read().decode("utf-8", errors="replace")


def account_urls():
    """Calendar accounts listed in the public config.js (Master STL, SAR, ...)."""
    js = request("GET", CONFIG_URL)
    js = re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    urls = set()
    for href in re.findall(r"href:\s*'([^']*/caldav\.php/[^']+)'", js):
        parts = urllib.parse.urlsplit(href)
        netloc = parts.netloc
        if (parts.scheme, parts.port) in (("https", 443), ("http", 80)):
            netloc = parts.hostname          # "host:443" -> "host"
        url = f"{parts.scheme}://{netloc}{parts.path}"
        if urllib.parse.urlsplit(url).netloc == urllib.parse.urlsplit(CAL).netloc:
            urls.add(url if url.endswith("/") else url + "/")
    return sorted(urls)


def calendar_urls(account, auth):
    xml = request("PROPFIND", account, auth, PROPFIND_BODY,
                  {"Depth": "1", "Content-Type": "application/xml; charset=utf-8"})
    out = []
    for resp in ET.fromstring(xml).iter(DAV + "response"):
        href = resp.findtext(DAV + "href")
        rtype = resp.find(".//" + DAV + "resourcetype")
        if href and rtype is not None and rtype.find(CALDAV + "calendar") is not None:
            out.append(urllib.parse.urljoin(CAL + "/", href))
    return out


def calendar_texts(url, auth):
    """Whole calendar as iCalendar text (GET), or with a REPORT if GET does not work."""
    try:
        text = request("GET", url, auth)
        if "BEGIN:VCALENDAR" in text[:500]:
            return [text]
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise
    xml = request("REPORT", url, auth, REPORT_BODY,
                  {"Depth": "1", "Content-Type": "application/xml; charset=utf-8"})
    return [e.text for e in ET.fromstring(xml).iter(CALDAV + "calendar-data") if e.text]


def merge(intervals):
    out = []
    for start, end in sorted(intervals):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def paris(dt):
    if dt.tzinfo is None:            # "floating" time: already Paris local time
        return dt.replace(tzinfo=PARIS)
    return dt.astimezone(PARIS)


def room_events(texts, first, last):
    """Yield (room, start, end, course code) for every class between first and last (dates)."""
    start = datetime.datetime.combine(first, datetime.time(0), PARIS)
    end = datetime.datetime.combine(last + datetime.timedelta(days=1), datetime.time(0), PARIS)
    for text in texts:
        for cal in icalendar.Calendar.from_ical(text, multiple=True):
            for ev in recurring_ical_events.of(cal).between(start, end):
                if ev.name != "VEVENT" or str(ev.get("STATUS", "")).upper() == "CANCELLED":
                    continue
                m = ROOM_RE.search(str(ev.get("LOCATION", "")))
                dtstart = ev.get("DTSTART")
                if not m or dtstart is None or not isinstance(dtstart.dt, datetime.datetime):
                    continue                 # no room, or all-day event
                s = paris(dtstart.dt)
                if ev.get("DTEND") is not None:
                    e = paris(ev.get("DTEND").dt)
                elif ev.get("DURATION") is not None:
                    e = s + ev.get("DURATION").dt
                else:
                    e = s + datetime.timedelta(hours=1)
                room = re.sub(r"\s+", "", m.group(1).upper())
                room = re.sub(r"^(ATRIUM|AMPHI)\.?", r"\1.", room)
                code = UE_RE.search(str(ev.get("SUMMARY", "")))
                yield room, s, e, code.group(1) if code else ""


def clean(name):
    """Read a secret and remove spaces, new lines and quotes around it (common copy mistakes).
    Never prints the value."""
    raw = os.environ.get(name, "")
    value = raw.strip().strip("'\"").strip()
    if value != raw:
        print(f"note: removed spaces / new lines / quotes around {name}")
    return value


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data.json"
    user, password = clean("CAL_USER"), clean("CAL_PASS")
    if not user or not password:
        print("CAL_USER / CAL_PASS not set: no calendar warnings.")
        return
    auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()

    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data.pop("cal", None)
    first = datetime.date.fromisoformat(data["from"])
    last = datetime.date.fromisoformat(data["to"])

    calendars = []
    for account in account_urls():
        try:
            calendars += calendar_urls(account, auth)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                sys.exit("Calendar login refused (401). CAL_USER must be the guest user name of the "
                         "master calendar (not 'admin') and CAL_PASS its password, without quotes.")
            print(f"  FAILED {account}: {e}")
        except Exception as e:
            print(f"  FAILED {account}: {e}")
    calendars = sorted(set(calendars))
    print(f"{len(calendars)} calendars found")

    def work(url):
        try:
            return url, list(room_events(calendar_texts(url, auth), first, last)), None
        except Exception as e:
            return url, None, e

    found, failed = [], []
    with ThreadPoolExecutor(4) as pool:
        for url, events, error in pool.map(work, calendars):
            if error is None:
                found += events
            else:
                failed.append(url)
                print(f"  FAILED {url}: {error}")
    if not calendars or len(failed) == len(calendars):
        sys.exit("No calendar could be read: no warnings this time.")

    # Rooms that are only in this calendar, remembered between runs (like scrape.py does).
    rooms_file = os.path.join(os.path.dirname(os.path.abspath(path)), "ufr_rooms.json")
    try:
        with open(rooms_file, encoding="utf-8") as f:
            ufr_rooms = set(json.load(f))
    except (OSError, ValueError):
        ufr_rooms = set()

    known, warn, ufr_busy, checked = set(data["rooms"]), {}, {}, 0
    for room, s, e, code in found:
        day = s.date().isoformat()
        inside = data["from"] <= day <= data["to"]
        S = s.hour * 60 + s.minute
        E = e.hour * 60 + e.minute if e.date() == s.date() else 24 * 60
        if room not in known:             # computer room: this calendar is the only source
            ufr_rooms.add(room)
            if inside and E > S:
                ufr_busy.setdefault(day, {}).setdefault(room, []).append((S, E))
            continue
        if not inside:
            continue
        checked += 1
        planning = data["busy"].get(day, {}).get(room, [])
        covered = sum(max(0, min(b, E) - max(a, S)) for a, b in planning)
        if E - S - covered >= MIN_GAP:     # the planning does not have this class
            warn.setdefault(day, {}).setdefault(room, set()).add((S, E, code))
    ufr_rooms -= known                    # a room now in the planning uses the planning

    data["cal"] = {
        "updated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "calendars": len(calendars) - len(failed),
        "failed": len(failed),
        "warnings": {d: {r: [list(x) for x in sorted(v)] for r, v in sorted(rs.items())}
                     for d, rs in sorted(warn.items())},
        "rooms": sorted(ufr_rooms),
        "busy": {d: {r: merge(v) for r, v in sorted(rs.items()) if r in ufr_rooms}
                 for d, rs in sorted(ufr_busy.items())},
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
    with open(rooms_file, "w", encoding="utf-8") as f:
        json.dump(sorted(ufr_rooms), f, indent=0)
    n = sum(len(v) for rs in warn.values() for v in rs.values())
    print(f"OK: {checked} classes checked in planning rooms, {n} not in the planning; "
          f"{len(ufr_rooms)} UFR-only rooms ({len(failed)} calendars failed)")


if __name__ == "__main__":
    main()
