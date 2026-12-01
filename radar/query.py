"""Filtrado y ordenación de la tabla del dashboard (una fila por canal con sus vídeos que pasan el filtro)."""
from datetime import timedelta

from . import config, db, metrics
from .util import iso, now, parse, to_int

SORTS = {"title", "niche", "age_days", "subscribers", "avg_views", "best_views", "best_score", "best_duration",
         "best_vph", "gain_24h", "gain_48h", "gain_7d", "subs_gain"}


def _num(f, key):
    try:
        v = f.get(key)
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _group(rows, key):
    out = {}
    for r in rows:
        out.setdefault(r[key], []).append(r)
    return out


def channels(con, f, page_size=50):
    r = db.rules(con)
    tab = f.get("tab") if f.get("tab") in ("tracking", "radar", "discarded") else "tracking"
    where, args = ["status=?"], [tab]
    for key, col in (("niche", "niche"), ("subniche", "subniche"), ("style", "content_style"),
                     ("rpm", "estimated_rpm_tier")):
        if f.get(key):
            where.append(f"{col}=?")
            args.append(f[key])
    if f.get("faceless") == "1":
        where.append("is_faceless='Sí'")
    if f.get("tag"):
        where.append("EXISTS (SELECT 1 FROM channel_tags t WHERE t.channel_id=channels.id AND t.tag_id=?)")
        args.append(to_int(f["tag"]))
    chans = con.execute(f"SELECT * FROM channels WHERE {' AND '.join(where)}", args).fetchall()

    sub = "SELECT id FROM channels WHERE status=?"
    videos = _group(con.execute(f"SELECT * FROM videos WHERE channel_id IN ({sub})", (tab,)).fetchall(), "channel_id")
    vsnaps = _group(con.execute(f"SELECT s.* FROM video_snapshots s JOIN videos v ON v.id=s.video_id WHERE "
                                f"v.channel_id IN ({sub}) ORDER BY s.taken_at", (tab,)).fetchall(), "video_id")
    csnaps = _group(con.execute(f"SELECT * FROM channel_snapshots WHERE channel_id IN ({sub}) ORDER BY taken_at",
                                (tab,)).fetchall(), "channel_id")
    tags = _group(con.execute("SELECT ct.channel_id, t.id, t.name FROM channel_tags ct JOIN custom_tags t "
                              "ON t.id=ct.tag_id ORDER BY t.name").fetchall(), "channel_id")

    # la duración mínima nunca baja de "más de 4 min"
    min_dur = max(config.MIN_SECONDS, int((_num(f, "min_minutes") or 4) * 60))
    max_dur = _num(f, "max_minutes")
    max_age = _num(f, "max_age_days")
    min_views, min_score = _num(f, "min_views"), _num(f, "min_score")
    min_vph, min_gain, min_subs = _num(f, "min_vph"), _num(f, "min_gain"), _num(f, "min_subs_gain")
    window = f.get("gain_window") if f.get("gain_window") in metrics.WINDOWS else "24h"
    week_views = _num(f, "week_views")
    week_since = iso(now() - timedelta(days=7))
    words = (f.get("q") or "").lower().split()
    language = (f.get("language") or "").lower()
    only_outliers = f.get("outliers") == "1"
    # con algún filtro de vídeo activo, un canal sin vídeos que lo cumplan no se muestra
    video_filter = (any(x is not None for x in (min_views, min_score, min_vph, min_gain, max_dur))
                    or bool(words) or bool(language) or only_outliers or min_dur > config.MIN_SECONDS)
    at = now()

    rows = []
    for c in chans:
        age = metrics.age_days(c["created_at"], at)
        if max_age and (age is None or age > max_age):
            continue
        snaps = csnaps.get(c["id"], [])
        subs_gain = metrics.gain(snaps, "subscribers", metrics.WINDOWS[window])
        if min_subs is not None and (subs_gain is None or subs_gain < min_subs):
            continue
        avg = metrics.channel_average(c["total_views"], c["video_count"])
        all_videos = videos.get(c["id"], [])
        if week_views is not None and sum(v["views"] or 0 for v in all_videos
                                          if (v["published_at"] or "") >= week_since) < week_views:
            continue
        passing = []
        for v in all_videos:
            d, views = v["duration_seconds"], v["views"] or 0
            if d <= min_dur or (max_dur and d > max_dur * 60):
                continue
            if min_views is not None and views < min_views:
                continue
            by_subs, by_avg, score, is_outlier = metrics.outlier(views, c["subscribers"], avg, r)
            if only_outliers and not is_outlier:
                continue
            if min_score is not None and score < min_score:
                continue
            if words and not all(w in v["title"].lower() for w in words):
                continue
            if language and not (v["language"] or "").lower().startswith(language):
                continue
            s = vsnaps.get(v["id"], [])
            vph = metrics.recent_vph(s)
            shown = vph if vph is not None else metrics.lifetime_vph(views, v["published_at"], at)
            if min_vph is not None and (shown is None or shown < min_vph):
                continue
            gains = {k: metrics.gain(s, "views", h) for k, h in metrics.WINDOWS.items()}
            if min_gain is not None and (gains[window] is None or gains[window] < min_gain):
                continue
            passing.append({
                "id": v["id"], "title": v["title"], "published": (v["published_at"] or "")[:10], "duration": d,
                "views": views, "thumbnail": v["thumbnail"], "score_subs": by_subs, "score_avg": by_avg,
                "score": score, "outlier": is_outlier, "vph": shown, "vph_recent": vph is not None,
                "gain_24h": gains["24h"], "gain_48h": gains["48h"], "gain_7d": gains["7d"]})
        if video_filter and not passing:
            continue
        passing.sort(key=lambda v: (v["outlier"], v["score"], v["views"]), reverse=True)
        best = passing[0] if passing else None

        def total(key):
            vals = [v[key] for v in passing if v[key] is not None]
            return sum(vals) if vals else None

        rows.append({
            "id": c["id"], "title": c["title"], "handle": c["handle"],
            "niche": c["niche"] or "", "subniche": c["subniche"] or "", "is_faceless": c["is_faceless"],
            "content_style": c["content_style"], "estimated_rpm_tier": c["estimated_rpm_tier"],
            "locked_fields": c["locked_fields"], "status": c["status"], "status_reason": c["status_reason"],
            "status_locked": bool(c["status_locked"]), "age_days": age,
            "age_months": None if age is None else round(age / 30.44, 1), "subscribers": c["subscribers"],
            "avg_views": avg, "subs_gain": subs_gain,
            "tags": [{"id": t["id"], "name": t["name"]} for t in tags.get(c["id"], [])],
            "videos": passing[:12], "video_total": len(passing[:12]),
            "best_views": best and best["views"], "best_score": best and best["score"],
            "best_duration": best and best["duration"], "best_vph": best and best["vph"],
            "gain_24h": total("gain_24h"), "gain_48h": total("gain_48h"), "gain_7d": total("gain_7d"),
        })

    sort = f.get("sort") if f.get("sort") in SORTS else "best_score"
    have = [x for x in rows if x[sort] not in (None, "")]
    have.sort(key=lambda x: x[sort].lower() if isinstance(x[sort], str) else x[sort], reverse=f.get("dir") != "asc")
    rows = have + [x for x in rows if x[sort] in (None, "")]  # sin dato, siempre al final
    page = max(0, to_int(f.get("page")) or 0)
    return {"total": len(rows), "page": page, "page_size": page_size,
            "rows": rows[page * page_size:(page + 1) * page_size]}


def facets(con):
    def distinct(col):
        return [r[0] for r in con.execute(
            f"SELECT DISTINCT {col} FROM channels WHERE {col} IS NOT NULL AND {col}!='' ORDER BY 1")]
    return {
        "niches": distinct("niche"),
        "subniches": [[r[0], r[1]] for r in con.execute(
            "SELECT DISTINCT niche, subniche FROM channels WHERE subniche IS NOT NULL AND subniche!='' ORDER BY 2")],
        "styles": distinct("content_style"),
        "languages": [r[0] for r in con.execute(
            "SELECT DISTINCT lower(substr(language,1,2)) FROM videos WHERE language!='' ORDER BY 1")],
        "tags": [dict(r) for r in con.execute("SELECT id, name FROM custom_tags ORDER BY name")],
        "counts": {r[0]: r[1] for r in con.execute("SELECT status, COUNT(*) FROM channels GROUP BY status")},
        "old_pending": con.execute("SELECT COUNT(*) FROM old_ids WHERE checked_at IS NULL AND source='legacy_long' "
                                   "AND channel_id NOT IN (SELECT id FROM channels)").fetchone()[0],
    }


def needs_refresh(con):
    last = parse(db.get_setting(con, "last_refresh"))
    return last is None or now() - last > timedelta(hours=24)
