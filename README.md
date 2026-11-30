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

## Use it on your phone

1. Open the GitHub Pages address in your phone browser.
2. Android (Chrome): menu ⋮ → "Add to Home screen".
   iPhone (Safari): Share button → "Add to Home Screen".
3. Now it opens like an app.

## Run it on your computer

```
python scrape.py data.json
python -m http.server 8000
```

Then open http://localhost:8000.

## Limits

- "Free" means: no class in the planning. A room can still be locked, or used for a meeting.
- Only rooms that appear in at least one schedule (in the next ~2 weeks) are known.
- The planning only covers about 2 weeks ahead.
- GitHub stops scheduled Actions after 60 days with no change in the repository
  (for example in summer). Run the workflow by hand in the "Actions" tab to restart it.
