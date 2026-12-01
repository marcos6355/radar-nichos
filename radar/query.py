"""Consultas del panel: canales, vídeos outlier y ranking de nichos."""
import math
import statistics
from collections import Counter
from datetime import timedelta

from . import config, db, metrics, niches
from .util import iso, now, parse, to_int

SORTS = {"title", "niche", "age_days", "subscribers", "avg_views", "best_views", "best_score", "best_duration",
         "best_vph", "gain_24h", "gain_48h", "gain_7d", "subs_gain", "best_earn", "rpm_high"}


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


def _build(con, f, statuses):
    """Una fila por canal que pasa los filtros, con TODOS sus vídeos que los cumplen."""
    r = db.rules(con)
    marks = ",".join("?" * len(statuses))
    where, args = [f"status IN ({marks})"], list(statuses)
    for key, col in (("niche", "niche"), ("subniche", "subniche"), ("style", "content_style")):
        if f.get(key):
            where.append(f"{col}=?")
            args.append(f[key])
    if f.get("faceless") == "1":
        where.append("is_faceless='Sí'")
    if f.get("tag"):
        where.append("EXISTS (SELECT 1 FROM channel_tags t WHERE t.channel_id=channels.id AND t.tag_id=?)")
        args.append(to_int(f["tag"]))
    chans = con.execute(f"SELECT * FROM channels WHERE {' AND '.join(where)}", args).fetchall()

    sub = f"SELECT id FROM channels WHERE status IN ({marks})"
    videos = _group(con.execute(f"SELECT * FROM videos WHERE channel_id IN ({sub})", statuses).fetchall(), "channel_id")
    vsnaps = _group(con.execute(f"SELECT s.* FROM video_snapshots s JOIN videos v ON v.id=s.video_id WHERE "
                                f"v.channel_id IN ({sub}) ORDER BY s.taken_at", statuses).fetchall(), "video_id")
    csnaps = _group(con.execute(f"SELECT * FROM channel_snapshots WHERE channel_id IN ({sub}) ORDER BY taken_at",
                                statuses).fetchall(), "channel_id")
    tags = _group(con.execute("SELECT ct.channel_id, t.id, t.name FROM channel_tags ct JOIN custom_tags t "
                              "ON t.id=ct.tag_id ORDER BY t.name").fetchall(), "channel_id")

    # la duración mínima nunca baja de "más de 4 min"
    min_dur = max(config.MIN_SECONDS, int((_num(f, "min_minutes") or 4) * 60))
    max_dur = _num(f, "max_minutes")
    max_age, min_age = _num(f, "max_age_days"), _num(f, "min_age_days")
    min_views, min_score = _num(f, "min_views"), _num(f, "min_score")
    min_vph, min_gain, min_subs = _num(f, "min_vph"), _num(f, "min_gain"), _num(f, "min_subs_gain")
    window = f.get("gain_window") if f.get("gain_window") in metrics.WINDOWS else "24h"
    week_views = _num(f, "week_views")
    week_since = iso(now() - timedelta(days=7))
    words = (f.get("q") or "").lower().split()
    language = (f.get("language") or "").lower()
    only_outliers = f.get("outliers") == "1"
    published_days = _num(f, "published_days")
    published_since = iso(now() - timedelta(days=published_days)) if published_days else None
    # con algún filtro de vídeo activo, un canal sin vídeos que lo cumplan no se muestra
    video_filter = (any(x is not None for x in (min_views, min_score, min_vph, min_gain, max_dur, published_since))
                    or bool(words) or bool(language) or only_outliers or min_dur > config.MIN_SECONDS)
    at = now()

    rows = []
    for c in chans:
        age = metrics.age_days(c["created_at"], at)
        if (max_age and (age is None or age > max_age)) or (min_age and (age is None or age < min_age)):
            continue
        rpm = niches.rpm_estimate(c["estimated_rpm_tier"], c["niche"], c["locked_fields"])
        if f.get("rpm") and (rpm is None or rpm["tier"] != f["rpm"]):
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
            if published_since and (v["published_at"] or "") < published_since:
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
                "gain_24h": gains["24h"], "gain_48h": gains["48h"], "gain_7d": gains["7d"],
                # ingresos estimados con anuncios = visitas / 1000 x RPM (orientativo)
                "earn_low": rpm and views / 1000 * rpm["low"], "earn_high": rpm and views / 1000 * rpm["high"],
                "earn": rpm and views / 1000 * rpm["high"]})
        if video_filter and not passing:
            continue
        passing.sort(key=lambda v: (v["outlier"], v["score"], v["views"]), reverse=True)
        best = passing[0] if passing else None

        def total(key):
            vals = [v[key] for v in passing if v[key] is not None]
            return sum(vals) if vals else None

        rows.append({
            "id": c["id"], "title": c["title"], "handle": c["handle"], "avatar": c["thumbnail"],
            "niche": c["niche"] or "", "subniche": c["subniche"] or "", "is_faceless": c["is_faceless"],
            "content_style": c["content_style"], "estimated_rpm_tier": c["estimated_rpm_tier"],
            "locked_fields": c["locked_fields"], "status": c["status"], "status_reason": c["status_reason"],
            "status_locked": bool(c["status_locked"]), "age_days": age,
            "age_months": None if age is None else round(age / 30.44, 1), "subscribers": c["subscribers"],
            "avg_views": avg, "subs_gain": subs_gain, "rpm": rpm, "rpm_high": rpm and rpm["high"],
            "best_earn": best and best["earn"],
            "tags": [{"id": t["id"], "name": t["name"]} for t in tags.get(c["id"], [])],
            "videos": passing,
            "best_views": best and best["views"], "best_score": best and best["score"],
            "best_duration": best and best["duration"], "best_vph": best and best["vph"],
            "gain_24h": total("gain_24h"), "gain_48h": total("gain_48h"), "gain_7d": total("gain_7d"),
        })

    return rows


def _sorted(rows, key, ascending=False):
    have = [x for x in rows if x[key] not in (None, "")]
    have.sort(key=lambda x: x[key].lower() if isinstance(x[key], str) else x[key], reverse=not ascending)
    return have + [x for x in rows if x[key] in (None, "")]  # sin dato, siempre al final


def _page(rows, f, size):
    page = max(0, to_int(f.get("page")) or 0)
    return {"total": len(rows), "page": page, "page_size": size, "rows": rows[page * size:(page + 1) * size]}


def channels(con, f, page_size=50):
    tab = f.get("tab") if f.get("tab") in ("tracking", "radar", "discarded") else "tracking"
    rows = _build(con, f, [tab])
    for row in rows:
        row["videos"] = row["videos"][:12]
        row["video_total"] = len(row["videos"])
    sort = f.get("sort") if f.get("sort") in SORTS else "best_score"
    return _page(_sorted(rows, sort, f.get("dir") == "asc"), f, page_size)


VIDEO_SORTS = {"score", "views", "vph", "published", "gain_24h", "earn"}


def videos(con, f, page_size=24):
    """Vídeos de canales activos (en seguimiento y radar), cada uno con los datos de su canal."""
    out = []
    for row in _build(con, f, ["tracking", "radar"]):
        channel = {k: v for k, v in row.items() if k != "videos"}
        out.extend({**v, "channel": channel} for v in row["videos"])
    sort = f.get("sort") if f.get("sort") in VIDEO_SORTS else "score"
    return _page(_sorted(out, sort), f, page_size)


MIN_NICHE_CHANNELS = 5


def _percentile(values, x):
    return (sum(v < x for v in values) + 0.5 * sum(v == x for v in values)) / len(values)


def niche_ranking(con):
    """Ranking de nichos por oportunidad para un canal nuevo (0-100, comparando los nichos entre sí):
    50 % qué parte de los canales nuevos consigue un outlier, 30 % visitas medianas por vídeo y
    20 % velocidad (VPH) de lo publicado en los últimos 30 días. Cuentan también los archivados
    (salvo Shorts y eliminados): los que no despegaron son parte del dato."""
    r = db.rules(con)
    at = now()
    month = iso(at - timedelta(days=30))
    vids = _group(con.execute("SELECT * FROM videos").fetchall(), "channel_id")
    groups = {}
    for c in con.execute("SELECT * FROM channels WHERE status_reason NOT IN ('shorts','deleted')"):
        if c["niche"] and c["niche"] not in ("Sin clasificar", niches.OTHER) and c["id"] in vids:
            groups.setdefault(c["niche"], []).append(c)

    out = []
    for name, chans in groups.items():
        young = hits = 0
        views, speeds, top = [], [], []
        for c in chans:
            avg = metrics.channel_average(c["total_views"], c["video_count"])
            has_outlier = False
            for v in vids[c["id"]]:
                n = v["views"] or 0
                _, _, score, is_outlier = metrics.outlier(n, c["subscribers"], avg, r)
                has_outlier = has_outlier or is_outlier
                views.append(n)
                if (v["published_at"] or "") >= month:
                    speeds.append(metrics.lifetime_vph(n, v["published_at"], at))
                if is_outlier:
                    top.append((n, v["id"], v["title"], v["thumbnail"]))
            age = metrics.age_days(c["created_at"], at)
            if age is not None and age <= r["track_max_age_days"]:
                young += 1
                hits += has_outlier
        rpm = Counter(c["estimated_rpm_tier"] for c in chans if c["estimated_rpm_tier"])
        known = [c["is_faceless"] for c in chans if c["is_faceless"]]
        top.sort(reverse=True)
        out.append({
            "niche": name, "channels": len(chans), "new_channels": young, "hits": hits,
            "median_views": statistics.median(views), "median_vph": statistics.median(speeds) if speeds else 0,
            "outlier_videos": len(top), "rpm": rpm.most_common(1)[0][0] if rpm else None,
            "faceless_pct": round(100 * known.count("Sí") / len(known)) if known else None,
            "subniches": [s for s, _ in Counter(c["subniche"] for c in chans if c["subniche"]).most_common(5)],
            "top": [{"id": i, "title": t, "views": n, "thumbnail": th} for n, i, t, th in top[:3]],
            "ranked": len(chans) >= MIN_NICHE_CHANNELS and young > 0, "score": None, "success_pct": None,
        })

    ranked = [n for n in out if n["ranked"]]
    if ranked:
        average = sum(n["hits"] for n in ranked) / sum(n["new_channels"] for n in ranked)
        for n in out:
            # con pocos canales el porcentaje se acerca a la media, para que no gane un nicho por suerte
            n["_success"] = (n["hits"] + 8 * average) / (n["new_channels"] + 8)
            n["success_pct"] = round(100 * n["hits"] / n["new_channels"]) if n["new_channels"] else None
        for key, source in (("_s", "_success"), ("_v", "median_views"), ("_h", "median_vph")):
            values = [n[source] for n in ranked]
            for n in ranked:
                n[key] = _percentile(values, n[source])
        for n in ranked:
            n["score"] = math.floor(100 * (0.5 * n["_s"] + 0.3 * n["_v"] + 0.2 * n["_h"]) + 0.5)
        for n in out:
            for key in ("_success", "_s", "_v", "_h"):
                n.pop(key, None)
    out.sort(key=lambda n: (n["ranked"], n["score"] or 0, n["channels"]), reverse=True)
    return {"niches": out, "min_channels": MIN_NICHE_CHANNELS}


def overview(con):
    week = videos(con, {"outliers": "1", "published_days": "7"}, page_size=8)
    fast = videos(con, {"sort": "vph", "published_days": "14"}, page_size=8)
    return {"week_outliers": week["total"], "top_outliers": week["rows"], "rising": fast["rows"],
            "niches": [n for n in niche_ranking(con)["niches"] if n["ranked"]][:6]}


def facets(con):
    # solo nichos con canales que tengan vídeos (los Shorts archivados y los eliminados no cuentan)
    live = ("EXISTS (SELECT 1 FROM videos v WHERE v.channel_id=channels.id) "
            "AND status_reason NOT IN ('shorts','deleted')")

    def distinct(col):
        return [r[0] for r in con.execute(
            f"SELECT DISTINCT {col} FROM channels WHERE {col} IS NOT NULL AND {col}!='' AND {live} ORDER BY 1")]
    counts = {r[0]: r[1] for r in con.execute(
        f"SELECT niche, COUNT(*) FROM channels WHERE niche IS NOT NULL AND niche!='' AND {live} GROUP BY niche")}
    return {
        "niches": sorted(counts), "niche_counts": counts,
        "subniches": [[r[0], r[1]] for r in con.execute(
            f"SELECT DISTINCT niche, subniche FROM channels WHERE subniche IS NOT NULL AND subniche!='' "
            f"AND {live} ORDER BY 2")],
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
