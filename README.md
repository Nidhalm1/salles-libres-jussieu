# Salles libres Jussieu

A small web page for your phone. Open it and it shows the rooms on the Jussieu campus
that are free **now** and stay free for **at least 30 minutes** (you can pick 1 h or 2 h).

## How it works

- `planning.upmc.fr` has no "rooms" page, only one schedule per group (about 260 groups).
- `scrape.py` downloads all these schedules and writes `data.json`:
  for each day and each room, the times when the room is busy.
- `index.html` reads `data.json` and finds the rooms with no class right now.
- A GitHub Action (`.github/workflows/update.yml`) runs `scrape.py` 5 times per day
  (Monday to Saturday), saves the new `data.json` and publishes the site on GitHub Pages (free).

## Second source: the UFR info master calendar (optional)

`ufr_calendar.py` reads the UFR info master calendar (cal.ufr-info-p6.jussieu.fr) and adds:

- **Warnings ⚠**: a class in the calendar that the planning does not have (same room, same time).
  The room is still shown as free, with the warning. It is never hidden.
- **Computer rooms** (14.15.4xx, 14.15.5xx, 24.25.3xx…): they are not in the planning, so their
  free times come from this calendar only. Licence lab classes (TME) are not in it, so these
  rooms are shown in a separate, "less sure" section.

The calendar needs a login. Add two repository secrets on GitHub
(Settings → Secrets and variables → Actions): `CAL_USER` and `CAL_PASS`.
Without them, this step does nothing and the site works with the planning only.

## Third source: the PPTI TME planning (computer rooms)

The PPTI runs the 25 UFR info computer rooms and publishes a TME planning per semester
("Occupation des salles TME" on www-ppti.ufr-info-p6.jussieu.fr). Its website blocks robots,
so the "Planning par U.E" sheet is copied **by hand, once per semester**, into
`ppti/<years>-S<n>.txt` (cells separated by ` | `). `ppti_tme.py` reads the newest file and adds
the TME times (licence and master) to the computer-room section. A computer room is busy if the
PPTI planning **or** the master calendar has a class there.

New semester: open the PPTI page "Occupation des salles TME", open the newest
"L1-L2-L3-M1" planning, go to the "Planning par U.E" sheet, copy its lines into a new file like
`ppti/2026-2027-S2.txt` (same format as the S1 file), and push it.

## Use it on your phone

1. Open the GitHub Pages address in your phone browser.
2. Android (Chrome): menu ⋮ → "Add to Home screen".
   iPhone (Safari): Share button → "Add to Home Screen".
3. Now it opens like an app.

## Run it on your computer

```
python scrape.py data.json
python ufr_calendar.py data.json   # optional, needs CAL_USER / CAL_PASS and the pip packages
python -m http.server 8000
```

Then open http://localhost:8000.

## Limits

- "Free" means: no class in the planning. A room can still be locked, or used for a meeting.
- Only rooms that appeared in at least one schedule are known (the list is kept between runs,
  so a room with no class stays in the list as free).
- A few bookings are linked to no student group, so they are not in any group schedule.
  A room with such a booking can be shown as free by mistake (about 2–3 % of classes in a test
  against the UFR info master calendar). The ⚠ warnings catch these for master classes.
- Computer rooms: the PPTI planning is a fixed copy (it can miss a TME added or moved later),
  and 6 of its lines have no room or no day, so they cannot be used.
- The planning only covers about 2 weeks ahead.
- GitHub stops scheduled Actions after 60 days with no change in the repository
  (for example in summer). Run the workflow by hand in the "Actions" tab to restart it.
