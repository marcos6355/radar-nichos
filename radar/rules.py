"""Estados automáticos: tracking (En seguimiento), radar y discarded (Archivados)."""
from datetime import timedelta

from . import db, metrics
from .util import iso, now, parse

# archivados por estas razones no vuelven solos
STICKY_DISCARD = {"stale", "deleted", "manual"}


def detect_spike(ch_snaps, video_vphs, r):
    def daily(field):
        value = metrics.gain(ch_snaps, field, 24)
        if value is None:
            value = metrics.gain(ch_snaps, field, 48)
            value = value // 2 if value is not None else None
        return value

    views, subs = daily("total_views"), daily("subscribers")
    total = (ch_snaps[-1]["total_views"] or 0) if ch_snaps else 0
    count = (ch_snaps[-1]["subscribers"] or 0) if ch_snaps else 0
    if views is not None and views >= r["spike_views_gain"] and views >= total * r["spike_views_pct"] / 100:
        return True
    if subs is not None and subs >= r["spike_subs_gain"] and subs >= count * r["spike_subs_pct"] / 100:
        return True
    return any(v is not None and v >= r["spike_video_vph"] for v in video_vphs)


def decide(ch, videos, ch_snaps, video_vphs, r, at=None):
    """Devuelve (estado, razón, hubo_pico). No toca la base de datos."""
    at = at or now()
    spike = detect_spike(ch_snaps, video_vphs, r)
    age = metrics.age_days(ch["created_at"], at)
    avg = metrics.channel_average(ch["total_views"], ch["video_count"])
    has_outlier, opportunity = False, False
    for v in videos:
        is_out = metrics.outlier(v["views"] or 0, ch["subscribers"], avg, r)[3]
        has_outlier = has_outlier or is_out
        opportunity = opportunity or is_out or (v["views"] or 0) >= r["track_min_views"]

    status, reason = ch["status"], ch["status_reason"] or ""
    if ch["status_locked"]:
        return status, reason, spike
    if status == "discarded" and reason in STICKY_DISCARD:
        return status, reason, spike
    if reason == "shorts" and not videos:
        return "discarded", "shorts", spike
    if (ch["subscribers"] or 0) > r["discard_max_subs"]:
        return "discarded", "giant", spike
    if age is not None and age > r["discard_max_age_days"] and not has_outlier:
        return "discarded", "old", spike
    if status == "tracking":
        return status, reason, spike
    if videos and spike:
        return "tracking", "spike", spike
    if opportunity and age is not None and age <= r["track_max_age_days"]:
        return "tracking", "opportunity", spike
    if status == "radar" and ch["radar_since"]:
        since = parse(ch["radar_since"])
        last_growth = parse(ch["last_growth_at"])
        limit = timedelta(days=r["radar_stale_days"])
        # solo se archiva por falta de crecimiento si de verdad se ha podido medir durante un tiempo
        measured = (len(ch_snaps) >= 2 and
                    parse(ch_snaps[-1]["taken_at"]) - parse(ch_snaps[0]["taken_at"]) >= limit / 2)
        if measured and at - since >= limit and (last_growth is None or at - last_growth >= limit):
            return "discarded", "stale", spike
    return "radar", reason if status == "radar" else "", spike


def apply(con, channel_ids=None, at=None):
    """Aplica las reglas a los canales indicados (o a todos). Devuelve recuento de cambios."""
    at = at or now()
    r = db.rules(con)
    if channel_ids is None:
        channel_ids = [x[0] for x in con.execute("SELECT id FROM channels")]
    changed = {}
    for cid in channel_ids:
        ch = con.execute("SELECT * FROM channels WHERE id=?", (cid,)).fetchone()
        if ch is None:
            continue
        videos = con.execute("SELECT id, views FROM videos WHERE channel_id=?", (cid,)).fetchall()
        snaps = con.execute("SELECT * FROM channel_snapshots WHERE channel_id=? ORDER BY taken_at", (cid,)).fetchall()
        vsnaps = {}
        for s in con.execute("SELECT s.video_id, s.taken_at, s.views FROM video_snapshots s JOIN videos v "
                             "ON v.id=s.video_id WHERE v.channel_id=? ORDER BY s.taken_at", (cid,)):
            vsnaps.setdefault(s["video_id"], []).append(s)
        # para un "pico" solo cuentan las mediciones recientes
        vphs = [metrics.recent_vph(s) for s in vsnaps.values() if at - parse(s[-1]["taken_at"]) < timedelta(days=2)]
        status, reason, spike = decide(ch, videos, snaps, vphs, r, at)
        growth = ch["last_growth_at"]
        week_views = metrics.gain(snaps, "total_views", 168)
        week_subs = metrics.gain(snaps, "subscribers", 168)
        if spike or (week_views or 0) >= r["spike_views_gain"] or (week_subs or 0) >= r["spike_subs_gain"]:
            growth = iso(at)
        radar_since = ch["radar_since"]
        if status == "radar" and (ch["status"] != "radar" or not radar_since):
            radar_since = iso(at)
        if status != ch["status"]:
            changed[status] = changed.get(status, 0) + 1
        con.execute("UPDATE channels SET status=?, status_reason=?, radar_since=?, last_growth_at=? WHERE id=?",
                    (status, reason, radar_since, growth, cid))
    return changed
