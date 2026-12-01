# New Channel Finder: viral faceless Shorts niches

Finds **new channels** (created within the last 30 days) whose Shorts **uploaded in the last 7 days have 10M+ views
combined**, checks whether they're **faceless**, and groups them by niche.

## How it gets more results every day
The free YouTube key allows only ~100 searches a day, so the tool doesn't try to search everything at once:

1. **Every new channel it finds is saved** in `data/channels.json`, even ones that don't hit 10M yet.
2. **Each run searches the next batch** of niches × countries (66 niches × 10 countries = 660 combinations).
   It picks up where it left off, and searches that failed are retried first on the next run.
3. **Every run re-measures ALL saved channels.** That's cheap (~2 quota units per channel), so a channel with 3M today
   shows up as soon as it passes 10M.

Run it once a day and the list grows, after a week you're tracking hundreds of new channels.

## Setup (already done on this PC)
1. YouTube API key in a file named `.env`: `YT_API_KEY=...`
2. Face check: `pip install "opencv-python<5"` (OpenCV 5 removed the face detector)

## Two finders: Shorts and long videos
| | Shorts (default) | Long videos (`--format long`) |
|---|---|---|
| Counts | videos of 3 min or less | videos longer than 3 min |
| Needs in 7 days | 10M+ views | 500K+ views |
| "Rising" from | 1M | 100K |
| Niches | `niches.txt` | `niches_long.txt` (each searched for 4–20 min and 20+ min videos) |
| Saved channels | `data/channels.json` | `data/channels_long.json` |
| Page | `reports/new-channels.html` | `reports/long-channels.html` |

Both pages link to each other at the top.

**Daily task** (`run_daily.bat`, 10:00 or as soon as the PC is on): Shorts first with half of the usable quota,
then long videos with what is left. Both share the same quota counter (`data/quota.json`).

## Run it by hand
| Command | What it does | Quota |
|---|---|---|
| `python niche_finder.py` | Shorts: search + measure + report | all usable quota left |
| `python niche_finder.py --format long` | same for long videos | all usable quota left |
| `python niche_finder.py measure` (add `--format long` for long) | only re-measure saved channels | ~2 per channel |
| `python niche_finder.py report` (add `--format long` for long) | rebuild the page, no internet | 0 |

The page opens when the run finishes. It has one tab per niche, view buttons (e.g. 1M+ rising / 10M+ / 25M+ … for
Shorts, 100K+ / 500K+ / 1M+ … for long videos), channel age ≤ 7 / 14 / 30 days, and faceless only.
The `.csv` next to each page has the channels above the minimum as a spreadsheet.

Useful options: `--searches 20` (fewer searches, less quota), `--min-views 5000000`, `--max-channel-age 60`,
`--regions ,US,GB` (rotation countries; the empty first entry = worldwide).
Add niches at the **end** of `niches.txt` so the rotation keeps its place.

## Quota
10,000 units/day per key, reset at midnight Pacific time (09:00 Spain). A search costs 100; everything else costs 1.
If the quota runs out mid-run, what was found so far is kept. YouTube sometimes answers "too many requests"
(HTTP 429); the tool waits, skips, and retries those searches next run.

## How it decides
- **New channel** = the channel's creation date on YouTube is within the last 30 days.
- **10M in 7 days** = total current views of the channel's Shorts (videos of 3 minutes or less) **uploaded** in the
  last 7 days. YouTube's API has no per-day views, so views that older uploads got this week aren't counted.
- **Faceless** = faces in at most 20% of the top Shorts thumbnails → "yes", at most 50% → "maybe". It's an estimate,
  so check the channel yourself.
- **Niche** = the search that first found the channel, plus the most common words in its titles.
