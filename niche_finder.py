"""
Viral Faceless Niche Finder (Shorts and long videos)
====================================================

Finds YouTube niches where BRAND-NEW channels are blowing up. Run with --format long for long videos
(own list data/channels_long.json, own niches_long.txt, own page reports/long-channels.html).
Shorts defaults:

  * channel created within the last N days      (default 30)
  * Shorts uploaded in the last 7 days have      >= 10,000,000 views combined (default)
  * channel looks faceless (no faces in its Shorts thumbnails)

It keeps a saved list of every new channel it has ever found (data/channels.json).
Each day it searches a different batch of niches/countries to discover more channels,
then re-measures ALL saved channels, which costs almost no quota. The list keeps growing.

Usage:
  python niche_finder.py              # = run: search next batch + measure everything + report
  python niche_finder.py measure      # only re-measure saved channels (cheap, fast)
  python niche_finder.py report       # rebuild the report from saved data, no API calls
  python niche_finder.py --help
"""

import argparse
import csv
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://www.googleapis.com/youtube/v3/"
QUOTA_COST = {"search": 100, "channels": 1, "playlistItems": 1, "videos": 1}
CACHE_HOURS = {"search": 6, "channels": 1, "playlistItems": 1, "videos": 1}
CACHE_DIR = os.path.join(HERE, ".cache")
DB_PATH = os.path.join(HERE, "data", "channels.json")
QUOTA_PATH = os.path.join(HERE, "data", "quota.json")  # shared by both formats (same API key)
DEFAULT_REGIONS = ",US,GB,IN,BR,MX,PH,ID,DE,FR"  # first entry empty = worldwide
quota_used = 0

# Two independent finders that share the code: Shorts and long videos.
PROFILES = {
    "shorts": {
        "db": "channels.json", "niches": "niches.txt", "report": "new-channels",
        "durations": ["short"], "min_views": 10_000_000, "rising": 1_000_000,
        "view_opts": [1_000_000, 10_000_000, 25_000_000, 50_000_000, 100_000_000],
        "label": "Shorts", "noun": "shorts", "tab": "/shorts", "watch": "https://www.youtube.com/shorts/",
        "title": "New Shorts channels blowing up",
    },
    "long": {
        "db": "channels_long.json", "niches": "niches_long.txt", "report": "long-channels",
        "durations": ["medium", "long"], "min_views": 500_000, "rising": 100_000,
        "view_opts": [100_000, 500_000, 1_000_000, 5_000_000, 10_000_000],
        "label": "long videos", "noun": "videos", "tab": "/videos", "watch": "https://www.youtube.com/watch?v=",
        "title": "New long-video channels blowing up",
    },
}
PROFILE = PROFILES["shorts"]

STOPWORDS = set("""a an the and or of to in on for with is are was were be this that it its you your i my me we our
they them he she his her at by from as not no do does did how what why when who which so if just but all can will
get got out up about into over than then there here more most very new one two shorts short video videos viral
fyp foryou trending subscribe like day part ep episode vs de la el en y que los las un una has have""".split())


# --------------------------------------------------------------------------- helpers
def now_utc():
    return datetime.now(timezone.utc)


def load_api_key(cli_key):
    if cli_key:
        return cli_key
    if os.environ.get("YT_API_KEY"):
        return os.environ["YT_API_KEY"]
    env_path = os.path.join(HERE, ".env")
    if os.path.exists(env_path):
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith("YT_API_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def _cache_path(endpoint, params):
    raw = endpoint + "?" + urllib.parse.urlencode(sorted(params.items()))
    return os.path.join(CACHE_DIR, hashlib.sha1(raw.encode()).hexdigest() + ".json")


def api_get(endpoint, key, **params):
    """Call one YouTube Data API endpoint, with retries. Counts quota.
    Answers are cached for a while so a re-run doesn't spend quota again."""
    global quota_used
    cpath = _cache_path(endpoint, params)
    max_age = CACHE_HOURS.get(endpoint, 1) * 3600
    if os.path.exists(cpath) and time.time() - os.path.getmtime(cpath) < max_age:
        try:
            with open(cpath, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    params["key"] = key
    url = API + endpoint + "?" + urllib.parse.urlencode(params)
    last_err = "unknown"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                quota_used += QUOTA_COST.get(endpoint, 1)
                data = json.loads(r.read().decode("utf-8"))
            try:
                os.makedirs(CACHE_DIR, exist_ok=True)
                with open(cpath, "w", encoding="utf-8") as f:
                    json.dump(data, f)
            except OSError:
                pass
            return data
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "ignore")
            if e.code == 403 and "quota" in body.lower():
                raise QuotaExhausted()
            if e.code in (400, 403):
                raise SystemExit(f"\n[STOP] API error {e.code}: {body[:400]}\nCheck your API key.")
            if e.code == 404:
                return {"items": []}
            last_err = f"HTTP {e.code}"
            if e.code == 429:  # "too many requests": one retry after 15 s, then give up (retried next run)
                if attempt >= 1:
                    break
                time.sleep(15)
            else:
                time.sleep(2 * 2 ** attempt)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last_err = str(e)[:120]
            time.sleep(2 ** attempt)
    raise RuntimeError(f"API call failed repeatedly: {endpoint} ({last_err})")


class QuotaExhausted(Exception):
    pass


def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def iso_duration_seconds(d):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 0
    days, h, mi, s = (int(x) if x else 0 for x in m.groups())
    return days * 86400 + h * 3600 + mi * 60 + s


def chunks(lst, n):
    for i in range(0, len(lst), n):
        yield lst[i:i + n]


def fmt(n):
    n = float(n or 0)
    for unit, div in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if n >= div:
            return f"{n / div:.1f}{unit}"
    return str(int(n))


def niche_keywords(titles, top=6):
    words = Counter()
    for t in titles:
        seen = set()
        for w in re.findall(r"[a-zA-Z][a-zA-Z']{2,}", t.lower()):
            if w not in STOPWORDS and w not in seen:
                words[w] += 1
                seen.add(w)
    return [w for w, _ in words.most_common(top)]


# --------------------------------------------------------------------------- saved data
def load_db():
    if os.path.exists(DB_PATH):
        with open(DB_PATH, encoding="utf-8") as f:
            db = json.load(f)
    else:
        db = {}
    db.setdefault("state", {"cursor": 0})
    db.setdefault("channels", {})
    db.setdefault("old_channels", [])  # ids seen that were too old: never look them up again
    db.setdefault("dropped", {})  # abandoned/deleted channels: no longer measured
    return db


def save_db(db):
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    tmp = DB_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False)
    os.replace(tmp, DB_PATH)


# --------------------------------------------------------------------------- faceless check
def make_face_checker():
    try:
        import cv2
        import numpy as np
    except ImportError:
        print("\n(opencv not installed -> faceless check skipped. Install with:  pip install \"opencv-python<5\")")
        return None
    try:
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        if cascade.empty():
            raise RuntimeError("cascade file missing")
    except Exception:
        print('\n(This opencv version has no face detector. Fix with:  pip install "opencv-python<5")')
        return None

    def has_face(url):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                data = np.frombuffer(r.read(), np.uint8)
            img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
            if img is None:
                return None
            faces = cascade.detectMultiScale(img, scaleFactor=1.1, minNeighbors=6, minSize=(40, 40))
            return len(faces) > 0
        except Exception:
            return None
    return has_face


# --------------------------------------------------------------------------- API steps
def search_niche(query, key, published_after, region, duration="short"):
    params = dict(part="snippet", q=query, type="video", videoDuration=duration, order="viewCount",
                  publishedAfter=published_after, maxResults=50)
    if region:
        params["regionCode"] = region
    data = api_get("search", key, **params)
    return [item["snippet"]["channelId"] for item in data.get("items", [])]


def get_channels(ids, key):
    out = {}
    for batch in chunks(list(ids), 50):
        data = api_get("channels", key, part="snippet,statistics,contentDetails", id=",".join(batch), maxResults=50)
        for c in data.get("items", []):
            out[c["id"]] = c
    return out


def get_recent_shorts(uploads_playlist, key, since, max_short_seconds, long=False):
    """All Shorts (or, with long=True, all longer videos) uploaded to this playlist since `since`, with views.
    Also returns the date of the channel's newest upload (any video), or None if it has none."""
    vids, token = [], None
    latest = None
    for _ in range(6):  # up to 300 most recent uploads
        params = dict(part="contentDetails", playlistId=uploads_playlist, maxResults=50)
        if token:
            params["pageToken"] = token
        data = api_get("playlistItems", key, **params)
        stop = False
        for it in data.get("items", []):
            pub = it["contentDetails"].get("videoPublishedAt")
            if pub and (latest is None or parse_time(pub) > latest):
                latest = parse_time(pub)
            if pub and parse_time(pub) < since:
                stop = True
                continue
            vids.append(it["contentDetails"]["videoId"])
        token = data.get("nextPageToken")
        if stop or not token:
            break

    shorts = []
    for batch in chunks(vids, 50):
        data = api_get("videos", key, part="snippet,statistics,contentDetails", id=",".join(batch), maxResults=50)
        for v in data.get("items", []):
            secs = iso_duration_seconds(v["contentDetails"].get("duration"))
            pub = parse_time(v["snippet"]["publishedAt"])
            is_short = secs <= max_short_seconds
            if secs == 0 or pub < since or is_short == long:
                continue
            th = v["snippet"].get("thumbnails", {})
            shorts.append({
                "id": v["id"],
                "title": v["snippet"]["title"],
                "published": v["snippet"]["publishedAt"],
                "views": int(v["statistics"].get("viewCount", 0)),
                "seconds": secs,
                "thumb": (th.get("high") or th.get("medium") or th.get("default") or {}).get("url", ""),
            })
    shorts.sort(key=lambda s: s["views"], reverse=True)
    return shorts, latest


def channel_record(c, now):
    sn, st = c["snippet"], c["statistics"]
    return {
        "title": sn["title"],
        "handle": sn.get("customUrl", ""),
        "created": sn["publishedAt"],
        "country": sn.get("country", ""),
        "uploads": c["contentDetails"]["relatedPlaylists"]["uploads"],
        "subscribers": None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0)),
        "total_views": int(st.get("viewCount", 0)),
        "video_count": int(st.get("videoCount", 0)),
    }


# --------------------------------------------------------------------------- quota planning
def quota_day():
    """YouTube's quota day resets at midnight Pacific time."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d")
    except Exception:
        return (now_utc() - timedelta(hours=8)).strftime("%Y-%m-%d")


def _read_quota(db=None):
    q = {}
    if os.path.exists(QUOTA_PATH):
        try:
            with open(QUOTA_PATH, encoding="utf-8") as f:
                q = json.load(f)
        except Exception:
            q = {}
    elif db is not None:  # older versions kept the counter inside the Shorts list
        q = db["state"].get("quota", {})
    return q


def quota_used_today(db=None):
    q = _read_quota(db)
    return q.get("used", 0) if q.get("day") == quota_day() else 0


def record_quota(db=None):
    day = quota_day()
    prev = quota_used_today(db)
    os.makedirs(os.path.dirname(QUOTA_PATH), exist_ok=True)
    with open(QUOTA_PATH, "w", encoding="utf-8") as f:
        json.dump({"day": day, "used": prev + quota_used}, f)


def auto_searches(db, args):
    """How many searches fit today: budget - reserve (extension, manual use) - already used - measuring cost.
    With --share 0.5 this finder only takes half of the usable budget (the other format gets the rest)."""
    cutoff = now_utc() - timedelta(days=args.max_channel_age)
    young = sum(parse_time(c["created"]) >= cutoff for c in db["channels"].values())
    measure_cost = young * 2 + young // 50 + 1
    usable = args.daily_budget - args.reserve
    used = quota_used_today(db)
    left = min(int(usable * args.share), usable - used) - measure_cost
    # ~104 per search: 100 for the search + measuring the new channels it finds
    n = max(0, min(95, left // 104))
    share = f" x {args.share:.0%} share" if args.share < 1 else ""
    print(f"Quota plan: {args.daily_budget} per day - {args.reserve} reserve{share} - {used} already used "
          f"today - ~{measure_cost} to measure {young} channels -> {n} searches")
    return n


# --------------------------------------------------------------------------- commands
def discover(db, key, args):
    """Search the next batch of (niche, country) combos and save every new channel found."""
    now = now_utc()
    # rounded to the hour so the same search within the hour hits the cache instead of spending quota
    published_after = (now - timedelta(days=args.days)).strftime("%Y-%m-%dT%H:00:00Z")
    cutoff = now - timedelta(days=args.max_channel_age)
    queries = [q.strip() for q in open(args.niches, encoding="utf-8") if q.strip() and not q.startswith("#")]
    regions = [r.strip().upper() for r in args.regions.split(",")]
    combos = [(q, r, d) for r in regions for q in queries for d in PROFILE["durations"]]
    n = min(args.searches or auto_searches(db, args), len(combos))
    if n <= 0:
        print("No quota left for searching today - only measuring.")
        return
    start = db["state"].get("cursor", 0) % len(combos)
    # searches that failed last time go first, then the next ones in the rotation
    retry = [tuple(x) + (("short",) if len(x) == 2 else ()) for x in db["state"].get("retry", [])]
    retry = [x for x in retry if x in combos][:n]
    fresh = [combos[(start + i) % len(combos)] for i in range(n - len(retry))]
    batch = [(c, False) for c in retry] + [(c, True) for c in fresh]
    print(f"Searching {n} of {len(combos)} niche/country combos (rotation position {start}"
          f"{f', {len(retry)} retried' if retry else ''}), up to ~{n * 100} quota units")

    found = defaultdict(Counter)
    advanced = 0
    failed = []
    searched = set()
    fails = 0
    try:
        for i, ((q, r, d), is_fresh) in enumerate(batch, 1):
            where = (r or "worldwide") + ("" if d == "short" else f" {d}")
            if fails >= 3:  # YouTube keeps refusing: leave the rest for next time
                failed.append((q, r, d))
                advanced += is_fresh
                continue
            try:
                chans = search_niche(q, key, published_after, r, d)
                fails = 0
            except RuntimeError as e:
                fails += 1
                failed.append((q, r, d))
                advanced += is_fresh
                print(f"  [{i}/{n}] {q!r} {where}: failed ({e}), will retry next run")
                if fails >= 3:
                    print("  YouTube keeps failing - stopping the search here and measuring what we have.")
                continue
            advanced += is_fresh
            searched.add((q, r, d))
            for ch in chans:
                found[ch][q] += 1
            print(f"  [{i}/{n}] {q!r} {where}: {len(chans)} {PROFILE['noun']}")
            time.sleep(args.search_pause)
    except QuotaExhausted:
        print("  Quota ran out during search - keeping what was found so far.")
        # unsearched retries stay in the retry list; unsearched fresh ones are still ahead of the cursor
        failed += [c for c, is_fresh in batch if not is_fresh and c not in searched]
    db["state"]["cursor"] = (start + advanced) % len(combos)
    db["state"]["retry"] = [list(c) for c in dict.fromkeys(failed)]

    known = db["channels"]
    old = set(db["old_channels"])
    to_lookup = [c for c in found if c not in known and c not in old]
    added = 0
    if to_lookup:
        infos = get_channels(to_lookup, key)
        for cid, c in infos.items():
            if parse_time(c["snippet"]["publishedAt"]) >= cutoff:
                rec = channel_record(c, now)
                rec.update(niche=found[cid].most_common(1)[0][0], first_seen=now.strftime("%Y-%m-%d"), history=[])
                if db["dropped"].pop(cid, None):  # was abandoned, but search shows it uploaded again
                    print(f"  back: {rec['title']} is uploading again, tracking it again")
                known[cid] = rec
                added += 1
            else:
                old.add(cid)
    for cid, qs in found.items():  # remember every niche that surfaces a known channel
        if cid in known:
            known[cid].setdefault("niche_hits", {})
            for q, k in qs.items():
                known[cid]["niche_hits"][q] = known[cid]["niche_hits"].get(q, 0) + k
    db["old_channels"] = sorted(old)
    print(f"Found {len(found)} channels, {added} of them are NEW channels (now saving {len(known)} in total).")


def measure(db, key, args):
    """Re-measure every saved channel that is still young enough. Cheap: ~2 quota units per channel."""
    now = now_utc()
    since = now - timedelta(days=args.days)
    cutoff = now - timedelta(days=args.max_channel_age)
    ids = [cid for cid, c in db["channels"].items() if parse_time(c["created"]) >= cutoff]
    print(f"\nMeasuring {len(ids)} saved channels (created in the last {args.max_channel_age} days)...")
    if not ids:
        return
    infos = get_channels(ids, key)

    def work(cid):
        c = db["channels"][cid]
        if cid not in infos:
            return cid, None, None  # deleted or terminated
        c.update(channel_record(infos[cid], now))
        shorts, latest = get_recent_shorts(c["uploads"], key, since, args.max_short_seconds,
                                           long=PROFILE is PROFILES["long"])
        return cid, shorts, latest

    def drop(cid, reason, latest):
        c = db["channels"].pop(cid)
        db["dropped"][cid] = {"title": c["title"], "niche": c.get("niche", ""), "reason": reason,
                              "last_upload": latest.strftime("%Y-%m-%d") if latest else None,
                              "dropped_on": now.strftime("%Y-%m-%d")}

    abandoned_before = now - timedelta(days=args.abandoned_days)
    today = now.strftime("%Y-%m-%d")
    done = 0
    dropped = []
    try:
        with ThreadPoolExecutor(max_workers=5) as pool:
            for cid, shorts, latest in pool.map(work, ids):
                if shorts is None:
                    dropped.append((db["channels"][cid]["title"], "deleted"))
                    drop(cid, "deleted", None)
                    continue
                if latest is None or latest < abandoned_before:
                    when = f"last upload {latest:%Y-%m-%d}" if latest else "no uploads"
                    dropped.append((db["channels"][cid]["title"], when))
                    drop(cid, "abandoned", latest)
                    continue
                c = db["channels"][cid]
                c["last_upload"] = latest.strftime("%Y-%m-%d")
                wv = sum(s["views"] for s in shorts)
                c.update(week_views=wv, week_shorts=len(shorts), top_shorts=shorts[:6],
                         keywords=niche_keywords([s["title"] for s in shorts]),
                         last_measured=now.strftime("%Y-%m-%d %H:%M"))
                hist = [h for h in c.get("history", []) if h["date"] != today]
                hist.append({"date": today, "week_views": wv})
                c["history"] = hist[-30:]
                done += 1
                if wv >= args.min_views:
                    print(f"  HIT  {c['title']}: {fmt(wv)} views in {args.days}d from {len(shorts)} {PROFILE['noun']}")
    except QuotaExhausted:
        print("  Quota ran out while measuring - saved what was measured.")
    for title, why in dropped:
        print(f"  DROP {title}: {why}")
    print(f"Measured {done} channels. Removed {len(dropped)} abandoned/deleted "
          f"(no upload in {args.abandoned_days} days) - they won't be measured again.")


def face_check(db, args):
    if args.no_face_check:
        return
    check = make_face_checker()
    if not check:
        return
    now = now_utc()
    todo = []
    for cid, c in db["channels"].items():
        if c.get("week_views", 0) < args.rising_floor or not c.get("top_shorts"):
            continue
        last = c.get("face_checked")
        if last and (now - parse_time(last)).days < 3:
            continue
        todo.append(cid)
    if not todo:
        return
    print(f"\nChecking thumbnails for faces on {len(todo)} channels...")
    for cid in todo:
        c = db["channels"][cid]
        thumbs = [s["thumb"] for s in c["top_shorts"][:args.face_samples] if s.get("thumb")]
        with ThreadPoolExecutor(max_workers=5) as pool:
            res = [r for r in pool.map(check, thumbs) if r is not None]
        if res:
            ratio = sum(res) / len(res)
            c["face_ratio"] = round(ratio, 2)
            c["faceless"] = "yes" if ratio <= 0.2 else ("maybe" if ratio <= 0.5 else "no")
            c["face_checked"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- report
def report_rows(db, args):
    now = now_utc()
    rows = []
    for cid, c in db["channels"].items():
        if c.get("gone") or "week_views" not in c:
            continue
        age = (now - parse_time(c["created"])).days
        if age > args.max_channel_age or c["week_views"] < args.rising_floor:
            continue
        hist = c.get("history", [])
        rows.append({
            "id": cid, "channel": c["title"], "handle": c.get("handle", ""),
            "url": f"https://www.youtube.com/channel/{cid}",
            "niche": c.get("niche", ""), "created": c["created"][:10], "age_days": age,
            "week_views": c["week_views"], "week_shorts": c.get("week_shorts", 0),
            "avg": c["week_views"] // max(1, c.get("week_shorts", 0)),
            "subscribers": c.get("subscribers"), "faceless": c.get("faceless", "unknown"),
            "keywords": c.get("keywords", []), "first_seen": c.get("first_seen", ""),
            "trend": [h["week_views"] for h in hist[-7:]],
            "top_shorts": [{k: s[k] for k in ("id", "title", "views", "thumb")} for s in c.get("top_shorts", [])[:5]],
        })
    rows.sort(key=lambda r: r["week_views"], reverse=True)
    return rows


def write_report(db, args):
    rows = report_rows(db, args)
    os.makedirs(args.out, exist_ok=True)
    P = PROFILE
    opts = sorted(set(P["view_opts"] + [args.min_views, args.rising_floor]))
    meta = {"days": args.days, "max_age": args.max_channel_age, "min_views": args.min_views,
            "rising": args.rising_floor, "view_opts": opts,
            "saved": len(db["channels"]), "generated": now_utc().strftime("%Y-%m-%d %H:%M UTC"),
            "faceless_only": args.faceless_only, "title": P["title"], "label": P["label"], "noun": P["noun"],
            "tab": P["tab"], "watch": P["watch"], "page": P["report"],
            "pages": [[p["report"], p["label"]] for p in PROFILES.values()]}
    html_path = os.path.join(args.out, P["report"] + ".html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(render_html(rows, meta))
    csv_path = os.path.join(args.out, P["report"] + ".csv")
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["channel", "url", "niche", "created", "age_days", f"views_last_{args.days}d",
                    f"{P['noun']}_last_{args.days}d", "avg_views_per_video", "subscribers", "faceless",
                    "keywords", "first_seen", "top_video_url"])
        for r in rows:
            if r["week_views"] < args.min_views:
                continue
            top = r["top_shorts"][0]["id"] if r["top_shorts"] else ""
            w.writerow([r["channel"], r["url"], r["niche"], r["created"], r["age_days"], r["week_views"],
                        r["week_shorts"], r["avg"], r["subscribers"], r["faceless"], " ".join(r["keywords"]),
                        r["first_seen"], P["watch"] + top if top else ""])
    hits = sum(r["week_views"] >= args.min_views for r in rows)
    return html_path, csv_path, hits, len(rows)


def render_html(rows, meta):
    data = json.dumps({"rows": rows, "meta": meta}, ensure_ascii=False).replace("</", "<\\/")
    return """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>""" + html.escape(meta["title"]) + """</title><style>
:root{--bg:#f6f6f4;--card:#fff;--ink:#1b1b1b;--mute:#6b6b6b;--line:#e4e4e0;--acc:#d3302f;--ok:#1f8a4c;--warn:#b7791f;--bad:#c53030;--chip:#ececE8}
@media (prefers-color-scheme:dark){:root{--bg:#121212;--card:#1c1c1c;--ink:#eee;--mute:#9a9a9a;--line:#2e2e2e;--chip:#262626}}
*{box-sizing:border-box} body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,Segoe UI,sans-serif}
.wrap{max-width:1150px;margin:0 auto;padding:24px 16px}
h1{margin:0 0 4px} .meta{color:var(--mute);margin-bottom:16px;font-size:14px}
.bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:10px}
.bar b{font-size:13px;color:var(--mute);margin-right:2px}
button{font:inherit;font-size:13px;border:1px solid var(--line);background:var(--card);color:var(--ink);padding:5px 11px;border-radius:99px;cursor:pointer}
button.on{background:var(--ink);color:var(--bg);border-color:var(--ink)}
.tabs{display:flex;gap:6px;overflow-x:auto;padding:8px 0 12px;border-bottom:1px solid var(--line);margin-bottom:16px}
.tabs button{white-space:nowrap;border-radius:8px}
.tabs small{opacity:.7;margin-left:4px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin-bottom:14px}
.head{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
.name{font-size:19px;font-weight:700;color:var(--ink);text-decoration:none} .sub{color:var(--mute);font-size:13px}
.big{font-size:28px;font-weight:800;color:var(--acc);text-align:right} .big small{display:block;font-size:12px;color:var(--mute);font-weight:500}
.stats{display:flex;gap:14px;flex-wrap:wrap;margin:10px 0;color:var(--mute);font-size:13px;align-items:center}
.pill{padding:1px 8px;border-radius:99px;border:1px solid currentColor} .ok{color:var(--ok)} .warn{color:var(--warn)} .bad{color:var(--bad)}
.kw span{display:inline-block;background:var(--chip);border-radius:6px;padding:1px 7px;margin:0 5px 5px 0;font-size:12px}
.shorts{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin-top:8px}
.short{text-decoration:none;color:var(--ink);font-size:12px} .short img,.ph{width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:8px;background:var(--line);display:block}
.short .v{font-weight:700;display:block;margin-top:4px} .short .t{color:var(--mute);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
svg.spark{vertical-align:middle} .empty{color:var(--mute);padding:30px 0;text-align:center}
.nav{display:flex;gap:6px;margin-bottom:14px} .nav a{font-size:14px;text-decoration:none;color:var(--ink);border:1px solid var(--line);padding:6px 14px;border-radius:8px;background:var(--card)}
.nav a.on{background:var(--acc);border-color:var(--acc);color:#fff;font-weight:600}
</style></head><body><div class="wrap">
<div class="nav" id="nav"></div>
<h1 id="h1"></h1>
<div class="meta" id="meta"></div>
<div class="bar"><b>Views (7d)</b><span id="views"></span></div>
<div class="bar"><b>Channel age</b><span id="ages"></span></div>
<div class="bar"><b>Faces</b><span id="faces"></span></div>
<div class="tabs" id="tabs"></div>
<div id="list"></div>
</div>
<script id="data" type="application/json">""" + data + """</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const M = D.meta;
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = n => { n = +n || 0; for (const [u, d] of [['B',1e9],['M',1e6],['K',1e3]]) if (n >= d) return (n/d).toFixed(1)+u; return ''+n; };
const LS = 'ncf-' + M.page;
const st = { views: M.min_views, age: M.max_age, faces: M.faceless_only ? 'faceless' : 'all', tab: 'All' };
try { Object.assign(st, JSON.parse(localStorage.getItem(LS) || '{}')); } catch (e) {}
const VIEW_OPTS = M.view_opts.map(v => [v, fmt(v) + '+' + (v === M.rising ? ' (rising)' : '')]);
document.getElementById('h1').textContent = M.title;
document.getElementById('nav').innerHTML = M.pages.map(([p, l]) =>
  `<a href="${esc(p)}.html" class="${p === M.page ? 'on' : ''}">${esc(l[0].toUpperCase() + l.slice(1))}</a>`).join('');
const AGE_OPTS = [[7,'≤ 7 days'],[14,'≤ 14 days'],[M.max_age,'≤ '+M.max_age+' days']].filter((o,i,a)=>a.findIndex(x=>x[0]===o[0])===i);
const FACE_OPTS = [['all','All'],['faceless','Faceless only'],['unknown','Not checked']];

function buttons(el, opts, key) {
  document.getElementById(el).innerHTML = opts.map(([v, l]) =>
    `<button data-k="${key}" data-v="${v}" class="${st[key] == v ? 'on' : ''}">${esc(l)}</button>`).join(' ');
}
function spark(t) {
  if (!t || t.length < 2) return '';
  const max = Math.max(...t, 1), w = 70, h = 18;
  const pts = t.map((v, i) => `${(i/(t.length-1))*w},${h - (v/max)*h}`).join(' ');
  return `<svg class="spark" width="${w}" height="${h+2}"><polyline points="${pts}" fill="none" stroke="var(--acc)" stroke-width="2"/></svg> trend`;
}
function passes(r) {
  if (r.week_views < st.views || r.age_days > st.age) return false;
  if (st.faces === 'faceless' && !['yes','maybe'].includes(r.faceless)) return false;
  if (st.faces === 'unknown' && r.faceless !== 'unknown') return false;
  return true;
}
function render() {
  buttons('views', VIEW_OPTS, 'views'); buttons('ages', AGE_OPTS, 'age'); buttons('faces', FACE_OPTS, 'faces');
  const rows = D.rows.filter(passes);
  const groups = {};
  rows.forEach(r => { (groups[r.niche] ||= []).push(r); });
  const niches = Object.entries(groups).sort((a, b) =>
    b[1].reduce((s, r) => s + r.week_views, 0) - a[1].reduce((s, r) => s + r.week_views, 0));
  if (st.tab !== 'All' && !groups[st.tab]) st.tab = 'All';
  document.getElementById('tabs').innerHTML =
    `<button data-k="tab" data-v="All" class="${st.tab==='All'?'on':''}">All<small>${rows.length}</small></button>` +
    niches.map(([n, rs]) => `<button data-k="tab" data-v="${esc(n)}" class="${st.tab===n?'on':''}">${esc(n)}<small>${rs.length} · ${fmt(rs.reduce((s,r)=>s+r.week_views,0))}</small></button>`).join('');
  const show = st.tab === 'All' ? rows : groups[st.tab];
  document.getElementById('meta').textContent =
    `${M.saved} new channels saved and tracked · showing ${show.length} · views = ${M.label} uploaded in the last ${M.days} days · updated ${M.generated}`;
  document.getElementById('list').innerHTML = show.map(r => {
    const badge = {yes:'ok', maybe:'warn', no:'bad'}[r.faceless] || '';
    const shorts = r.top_shorts.map(s => `<a class="short" href="${esc(M.watch)}${esc(s.id)}" target="_blank" rel="noopener">` +
      (s.thumb ? `<img src="${esc(s.thumb)}" loading="lazy" alt="">` : '<div class="ph"></div>') +
      `<span class="v">${fmt(s.views)}</span><span class="t">${esc(s.title)}</span></a>`).join('');
    return `<div class="card"><div class="head"><div>
      <a class="name" href="${esc(r.url)}${esc(M.tab)}" target="_blank" rel="noopener">${esc(r.channel)}</a>
      <div class="sub">${esc(r.handle)} · niche: <b>${esc(r.niche)}</b> · created ${esc(r.created)} (${r.age_days} days ago)</div></div>
      <div class="big">${fmt(r.week_views)}<small>views last ${M.days} days</small></div></div>
      <div class="stats"><span>${r.week_shorts} ${M.noun}</span><span>${fmt(r.avg)} avg/video</span>
      <span>${r.subscribers == null ? 'hidden' : fmt(r.subscribers)} subs</span>
      <span class="pill ${badge}">faceless: ${esc(r.faceless)}</span><span>${spark(r.trend)}</span></div>
      <div class="kw">${r.keywords.map(k => `<span>${esc(k)}</span>`).join('')}</div>
      <div class="shorts">${shorts}</div></div>`;
  }).join('') || '<div class="empty">No channels match these filters yet. The list grows every day the tool runs.</div>';
  try { localStorage.setItem(LS, JSON.stringify(st)); } catch (e) {}
}
document.addEventListener('click', e => {
  const b = e.target.closest('button[data-k]'); if (!b) return;
  const k = b.dataset.k; st[k] = (k === 'tab' || k === 'faces') ? b.dataset.v : +b.dataset.v; render();
});
render();
</script></body></html>"""


# --------------------------------------------------------------------------- main
def main():
    # channel names can have emojis or non-Latin letters: never crash when printing them to the log
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="Find viral faceless YouTube Shorts niches driven by brand-new channels.")
    p.add_argument("command", nargs="?", default="run", choices=["run", "measure", "report"],
                   help="run = search + measure + report (default); measure = re-measure saved channels; "
                        "report = rebuild report only")
    p.add_argument("--format", choices=list(PROFILES), default="shorts",
                   help="shorts (default) or long = channels making long videos; each has its own list and page")
    p.add_argument("--share", type=float, default=1.0,
                   help="part of the usable daily quota this run may take, e.g. 0.5 = half (default 1 = all left)")
    p.add_argument("--key", help="YouTube Data API key (or put YT_API_KEY in .env)")
    p.add_argument("--niches", default=None, help="file with one search per line (niches.txt / niches_long.txt)")
    p.add_argument("--searches", type=int, default=0,
                   help="searches per run, 100 quota units each (default 0 = as many as today's quota allows)")
    p.add_argument("--daily-budget", type=int, default=10_000, help="quota units per day of the API key (10000)")
    p.add_argument("--reserve", type=int, default=1_000,
                   help="units left free for the CanalStats extension and manual runs (1000)")
    p.add_argument("--search-pause", type=float, default=2.0, help="seconds to wait between searches (2)")
    p.add_argument("--regions", default=DEFAULT_REGIONS,
                   help="countries to rotate through; empty entry = worldwide (default: worldwide,US,GB,IN,BR,...)")
    p.add_argument("--days", type=int, default=7, help="count views of Shorts uploaded in the last N days (7)")
    p.add_argument("--min-views", type=int, default=None,
                   help="views needed in that window (Shorts 10,000,000 / long 500,000)")
    p.add_argument("--rising-floor", type=int, default=None,
                   help="channels above this also go in the report as 'rising' (Shorts 1,000,000 / long 100,000)")
    p.add_argument("--max-channel-age", type=int, default=30, help="channel must be created within N days (30)")
    p.add_argument("--abandoned-days", type=int, default=7,
                   help="stop tracking a channel with no upload in N days (7)")
    p.add_argument("--max-short-seconds", type=int, default=180, help="longest video counted as a Short (180)")
    p.add_argument("--faceless-only", action="store_true", help="report opens with 'Faceless only' selected")
    p.add_argument("--face-samples", type=int, default=8, help="thumbnails checked per channel (8)")
    p.add_argument("--no-face-check", action="store_true", help="skip the thumbnail face check")
    p.add_argument("--out", default=os.path.join(HERE, "reports"), help="output folder")
    p.add_argument("--no-open", action="store_true", help="don't open the report when done")
    args = p.parse_args()

    global PROFILE, DB_PATH
    PROFILE = PROFILES[args.format]
    DB_PATH = os.path.join(HERE, "data", PROFILE["db"])
    if args.niches is None:
        args.niches = os.path.join(HERE, PROFILE["niches"])
    if args.min_views is None:
        args.min_views = PROFILE["min_views"]
    if args.rising_floor is None:
        args.rising_floor = PROFILE["rising"]
    print(f"=== {PROFILE['title']} ===")

    db = load_db()
    if args.command != "report":
        key = load_api_key(args.key)
        if not key:
            raise SystemExit("No API key found. Put  YT_API_KEY=your_key  in a file called .env next to this "
                             "script (see README.md), or pass --key.")
        try:
            if args.command == "run":
                discover(db, key, args)
                save_db(db)
            measure(db, key, args)
        finally:
            record_quota(db)
            save_db(db)
        face_check(db, args)
        save_db(db)

    html_path, csv_path, hits, shown = write_report(db, args)
    print(f"\nDone. {hits} channels with {fmt(args.min_views)}+ views in {args.days} days "
          f"({shown} including rising ones). API quota used this run: ~{quota_used} units.")
    print(f"Report: {html_path}\nSpreadsheet: {csv_path}")
    if not args.no_open and sys.platform == "win32":
        open_in_chrome(html_path)


def open_in_chrome(path):
    """Abre el informe en Google Chrome (así los enlaces a los canales también se abren en Chrome)."""
    for chrome in (os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                   os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                   os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe")):
        if os.path.exists(chrome):
            import subprocess
            subprocess.Popen([chrome, os.path.abspath(path)])
            return
    try:
        os.startfile(path)
    except Exception:
        pass


if __name__ == "__main__":
    main()
