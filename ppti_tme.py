#!/usr/bin/env python3
"""Add the PPTI TME planning (UFR info computer rooms) to data.json.

The PPTI publishes one "Planning par U.E" sheet per semester (day, course,
time, group, room, and sometimes weeks). Its website blocks robots, so the
sheet is copied by hand into ppti/<years>-S<n>.txt once per semester
(see README). This script reads the newest file in ppti/, turns each line
into a rule, and writes in data["tme"] the busy times of each computer room
for the days covered by data.json.

No network, no extra package.
Usage:  python ppti_tme.py data.json [ppti/2026-2027-S1.txt]
"""
import datetime
import glob
import json
import os
import re
import sys

DAYS = {"LUNDI": 0, "MARDI": 1, "MERCREDI": 2, "JEUDI": 3, "VENDREDI": 4, "SAMEDI": 5}
TIME_RE = re.compile(r"(\d{1,2})\s*[hH]\s*(\d{2})?\s*-\s*(\d{1,2})\s*[hH]\s*(\d{2})?")
ROOM_RE = re.compile(r"\b(\d\d)-?(\d\d)-(\d{3})((?:/\d{3})*)")
CODE_RE = re.compile(r"\b((?:UL|LU|UM|MU)\d[A-Z0-9]{3,6}|UM?5I\d{2,3})\b")
DATE = r"(\d{1,2})/(\d{1,2})"
ODD_RANGE_RE = re.compile(r"(\d{1,2})-(\d{1,2})/\d*-" + DATE)          # 21-09/25-29/01
RANGE_RE = re.compile(DATE + r"\s*/?\s*-\s*" + DATE)                     # 22/09-20/10, 22/09/-20/10
START_RE = re.compile(r"d[ée]b(?:ut)?\.?\s*sem\.?\s*" + DATE, re.I)      # debut sem.19/10
# PPTI opening hours (news of 27/10/2025), by JavaScript weekday (0 = Sunday).
HOURS = [None, [510, 1200], [510, 1200], [510, 1200], [510, 1200], [510, 1170], [720, 1080]]


def room_name(a, b, num):
    return f"{a}.{b}.{num}"


class Sheet:
    def __init__(self, path):
        self.path = path
        years = re.search(r"(\d{4})-(\d{4})", os.path.basename(path))
        self.y1, self.y2 = int(years.group(1)), int(years.group(2))
        self.version, self.rooms, self.rules, self.skipped = "", set(), [], []
        lines = open(path, encoding="utf-8").read().splitlines()
        for line in lines:
            if line.startswith("# version:"):
                self.version = line.split(":", 1)[1].strip()
            elif line.startswith("# rooms:"):
                for m in ROOM_RE.finditer(line):
                    self.rooms.add(room_name(*m.group(1, 2, 3)))
        all_dates = []
        parsed = []
        for n, line in enumerate(lines, 1):
            if not line.strip() or line.startswith("#"):
                continue
            rule = self.parse(line)
            if isinstance(rule, str):
                if rule != "header":
                    self.skipped.append((n, rule, line))
                continue
            parsed.append(rule)
            for a, b in rule["ranges"]:
                all_dates += [a, b]
            all_dates += rule["singles"]
        # Default period for lines without weeks: first date of the sheet to the
        # last date of the first year (licence TMEs stop before the holidays).
        self.first = min(all_dates)
        self.last = max(all_dates)
        self.default_end = max(d for d in all_dates if d.year == self.y1)
        for rule in parsed:
            if rule["start_date"]:                       # "debut sem.19/10": from that week on
                rule["ranges"].append((rule["start_date"], self.default_end))
            if not rule["ranges"] and not rule["singles"]:
                rule["ranges"].append((self.first, self.default_end))
            self.rules.append(rule)
            self.rooms.update(rule["rooms"])

    def date(self, d, m):
        d, m = int(d), int(m)
        try:
            return datetime.date(self.y1 if m >= 8 else self.y2, m, d)
        except ValueError:
            return None

    def dates_in(self, text):
        """(ranges, singles, start) found in a piece of text."""
        ranges, singles, start = [], [], None
        m = START_RE.search(text)
        if m:
            start = self.date(*m.group(1, 2))
            text = text[:m.start()] + " " + text[m.end():]
        for regex in (ODD_RANGE_RE, RANGE_RE):
            for m in regex.finditer(text):
                a, b = self.date(*m.group(1, 2)), self.date(*m.group(3, 4))
                if a and b:
                    ranges.append((min(a, b), max(a, b)))
            text = regex.sub(" ", text)
        for m in re.finditer(DATE, text):
            d = self.date(*m.group(1, 2))
            if d:
                singles.append(d)
        return ranges, singles, start

    def parse(self, line):
        cells = [c.strip() for c in line.split(" | ") if c.strip()]
        first = cells[0].upper()
        days = sorted({DAYS[w] for w in re.findall(r"[A-ZÉ]+", first) if w in DAYS})
        if not days:
            return "header" if len(cells) < 3 or "HORAIRE" in line.upper() else "no day"
        rest = " | ".join(cells[1:])
        t = TIME_RE.search(rest)
        if not t:
            return "no time"
        start = int(t.group(1)) * 60 + int(t.group(2) or 0)
        end = int(t.group(3)) * 60 + int(t.group(4) or 0)
        rooms = []
        for m in ROOM_RE.finditer(rest):
            rooms.append(room_name(*m.group(1, 2, 3)))
            rooms += [room_name(m.group(1), m.group(2), x) for x in m.group(4).split("/") if x]
        if not rooms:
            return "no room"
        code = CODE_RE.search(rest)
        label = code.group(1) if code else cells[1][:12]
        # The weeks are written in the day cell: "VENDREDI (06/11-04/12) SAUF le 06/11;20/11"
        main, _, exc = first.partition("SAUF")
        ranges, singles, start_date = self.dates_in(main)
        except_dates = self.dates_in(exc)[1] if exc else []
        return {"days": days, "time": (start, end), "rooms": sorted(set(rooms)), "label": label,
                "ranges": ranges, "singles": singles, "except": except_dates, "start_date": start_date}

    def busy(self, first, last):
        out = {}
        day = first
        while day <= last:
            for r in self.rules:
                if day.weekday() not in r["days"] or day in r["except"]:
                    continue
                if day in r["singles"] or any(a <= day <= b for a, b in r["ranges"]):
                    s, e = r["time"]
                    for room in r["rooms"]:
                        out.setdefault(day.isoformat(), {}).setdefault(room, []).append([s, e, r["label"]])
            day += datetime.timedelta(days=1)
        for rooms in out.values():
            for room, items in rooms.items():
                items.sort()
                # drop exact duplicates (same class written twice)
                rooms[room] = [x for i, x in enumerate(items) if i == 0 or x != items[i - 1]]
        return out


def newest_sheet(folder):
    files = sorted(glob.glob(os.path.join(folder, "*-S*.txt")))
    return files[-1] if files else None


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "data.json"
    here = os.path.dirname(os.path.abspath(__file__))
    sheet_path = sys.argv[2] if len(sys.argv) > 2 else newest_sheet(os.path.join(here, "ppti"))
    if not sheet_path:
        print("No PPTI sheet in ppti/: nothing to do.")
        return
    sheet = Sheet(sheet_path)
    for n, why, line in sheet.skipped:
        print(f"  skipped line {n} ({why}): {line}")

    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    first = datetime.date.fromisoformat(data["from"])
    last = datetime.date.fromisoformat(data["to"])
    data["tme"] = {
        "source": "PPTI, planning des salles TME",
        "version": sheet.version,
        "file": os.path.relpath(sheet_path, here).replace("\\", "/"),
        "first": sheet.first.isoformat(),
        "last": sheet.last.isoformat(),
        "rooms": sorted(sheet.rooms),
        "hours": HOURS,
        "busy": sheet.busy(first, last),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"), ensure_ascii=False)
    n = sum(len(v) for rooms in data["tme"]["busy"].values() for v in rooms.values())
    print(f"OK: {len(sheet.rules)} rules, {len(sheet.skipped)} lines skipped, "
          f"{len(sheet.rooms)} rooms, {n} TME slots between {first} and {last}")


if __name__ == "__main__":
    main()
