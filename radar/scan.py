"""Flujos: buscar por keywords, actualizar el radar y revisar los descartados antiguos."""
import json
from datetime import timedelta

import niche_finder as legacy

from . import ai, db, discovery, niches, rules, youtube_api
from .util import chunks, iso, now, parse

CHANNEL_FIELDS = ("id", "title", "handle", "description", "country", "created_at", "thumbnail",
                  "uploads_playlist", "subscribers", "total_views", "video_count")


def _replace_recent(con, table, key, value, at):
    """Como mucho un snapshot por hora: si el último es de hace menos, se sustituye."""
    con.execute(f"DELETE FROM {table} WHERE {key}=? AND taken_at=(SELECT MAX(taken_at) FROM {table} "
                f"WHERE {key}=?) AND taken_at>?", (value, value, iso(parse(at) - timedelta(hours=1))))


def save_channel(con, c, at, seed="", source="search"):
    row = {k: c[k] for k in CHANNEL_FIELDS}
    row.update(topics=json.dumps(c["topics"]), last_refreshed=at)
    old = con.execute("SELECT seed_keyword FROM channels WHERE id=?", (c["id"],)).fetchone()
    if old is None:
        row.update(seed_keyword=seed, source=source, first_seen=at[:10], status="radar", radar_since=at)
    elif seed and not old["seed_keyword"]:
        row["seed_keyword"] = seed
    db.upsert(con, "channels", "id", row)
    _replace_recent(con, "channel_snapshots", "channel_id", c["id"], at)
    con.execute("INSERT OR REPLACE INTO channel_snapshots VALUES (?,?,?,?,?)",
                (c["id"], at, c["subscribers"], c["total_views"], c["video_count"]))
    return old is None


def save_video(con, v, at):
    new = con.execute("SELECT 1 FROM videos WHERE id=?", (v["id"],)).fetchone() is None
    row = {**v, "last_refreshed": at}
    if new:
        row["first_seen"] = at[:10]
    db.upsert(con, "videos", "id", row)
    _replace_recent(con, "video_snapshots", "video_id", v["id"], at)
    con.execute("INSERT OR REPLACE INTO video_snapshots VALUES (?,?,?,?,?)",
                (v["id"], at, v["views"], v["likes"], v["comments"]))
    return new


def _unknown_videos(con, ids):
    return [vid for vid in dict.fromkeys(ids) if not con.execute(
        "SELECT 1 FROM videos WHERE id=? UNION SELECT 1 FROM rejected_videos WHERE id=?", (vid, vid)).fetchone()]


def enrich(job, con, video_ids, seeds=None, source="search"):
    """videos.list + channels.list en lotes de 50 y segunda validación de duración. seeds: {video_id: keyword}.
    Devuelve (ids de canal guardados, canales nuevos, vídeos nuevos)."""
    seeds, channel_seeds = seeds or {}, {}
    good = []
    for _, items in youtube_api.videos(video_ids):
        job.check()
        for item in items:
            v, why = youtube_api.parse_video(item)
            if v:
                good.append(v)
                if seeds.get(v["id"]):
                    channel_seeds.setdefault(v["channel_id"], seeds[v["id"]])
            elif why == "short":  # los directos se vuelven a mirar cuando acaben
                con.execute("INSERT OR IGNORE INTO rejected_videos VALUES (?,?)", (item["id"], why))
    at = iso()
    new_channels, new_videos, saved = 0, 0, set()
    for _, found in youtube_api.channels(list(dict.fromkeys(v["channel_id"] for v in good))):
        job.check()
        for cid, c in found.items():
            new_channels += save_channel(con, c, at, channel_seeds.get(cid, ""), source)
            saved.add(cid)
        for v in good:
            if v["channel_id"] in found:
                new_videos += save_video(con, v, at)
        con.commit()
    con.commit()
    return saved, new_channels, new_videos


def post_process(job, con, channel_ids):
    """Nicho local, reglas, caras (sin IA) y, si está activada, clasificación con Gemini."""
    niches.classify_pending(con, channel_ids)
    changed = rules.apply(con, channel_ids)
    con.commit()
    face_check(job, con, channel_ids)
    if ai.enabled(con):
        try:
            job.log("Clasificando con IA los canales pendientes...")
            ai.classify_pending(con, job)
        except ai.AIError as e:
            job.log(f"IA: {e}")
    return changed


def face_check(job, con, channel_ids, limit=60):
    """Detector local de caras en miniaturas (el de niche_finder) para canales en seguimiento sin dato."""
    todo = [cid for cid in channel_ids if con.execute(
        "SELECT 1 FROM channels WHERE id=? AND status='tracking' AND is_faceless IS NULL AND face_checked_at IS NULL", (cid,)).fetchone()][:limit]
    if not todo:
        return
    check = legacy.make_face_checker()
    if not check:
        return
    job.log(f"Comprobando caras en miniaturas de {len(todo)} canales...")
    for cid in todo:
        job.check()
        urls = [r[0] for r in con.execute(
            "SELECT thumbnail FROM videos WHERE channel_id=? AND thumbnail!='' ORDER BY views DESC LIMIT 5", (cid,))]
        res = [x for x in map(check, urls) if x is not None]
        if res:
            ratio = sum(res) / len(res)
            if ratio <= 0.2 or ratio > 0.5:  # en la zona dudosa no se afirma nada
                niches.set_unlocked(con, cid, {"is_faceless": "Sí" if ratio <= 0.2 else "No"})
        if res:
            con.execute("UPDATE channels SET face_checked_at=? WHERE id=?", (iso(), cid))
        con.commit()


def search(job, keywords, per_keyword=50):
    keywords = list(dict.fromkeys(k.strip() for k in keywords if k.strip()))[:60]
    seeds = {}
    with db.session() as con:
        for i, kw in enumerate(keywords, 1):
            job.check()
            try:
                entries = discovery.search(kw, per_keyword, job.cancel)
            except discovery.Blocked as e:
                job.log(str(e))
                break
            except discovery.Cancelled:
                raise
            except Exception as e:
                job.log(f"[{i}/{len(keywords)}] {kw!r}: error ({str(e)[:100]})")
                continue
            for e in entries:
                seeds.setdefault(e["id"], kw)
            job.log(f"[{i}/{len(keywords)}] {kw!r}: {len(entries)} vídeos de más de 4 min (o sin duración)")
            job.progress(i, len(keywords), "keywords")
        ids = _unknown_videos(con, list(seeds))
        job.log(f"{len(seeds)} vídeos encontrados, {len(ids)} nuevos para verificar con la API")
        channel_ids, new_ch, new_v = enrich(job, con, ids, seeds)
        changed = post_process(job, con, list(channel_ids))
        job.log(f"Listo: {new_ch} canales nuevos, {new_v} vídeos nuevos de más de 4 min.")
        return {"found": len(seeds), "new_channels": new_ch, "new_videos": new_v, "changes": changed}


def refresh(job, scan_new=True):
    """Re-escaneo: snapshots de canales activos, reglas, y yt-dlp en los que están en seguimiento."""
    with db.session() as con:
        ids = [r[0] for r in con.execute("SELECT id FROM channels WHERE status IN ('tracking','radar') "
                                         "ORDER BY status='tracking' DESC")]
        job.log(f"Actualizando {len(ids)} canales activos...")
        at, done = iso(), 0
        for batch, found in youtube_api.channels(ids):
            job.check()
            # un lote entero vacío es un fallo de la respuesta, no 50 canales borrados a la vez
            suspicious = not found and len(batch) > 3
            for cid in batch:
                if cid in found:
                    save_channel(con, found[cid], at)
                elif not suspicious:
                    con.execute("UPDATE channels SET status='discarded', status_reason='deleted' "
                                "WHERE id=? AND status_locked=0", (cid,))
            con.commit()
            done += len(batch)
            job.progress(done, len(ids), "canales")

        # vídeos de canales activos: los de los últimos 90 días y los 5 más vistos de cada canal
        video_ids = [r[0] for r in con.execute("""
            SELECT id FROM (SELECT v.id, v.published_at,
                   ROW_NUMBER() OVER (PARTITION BY v.channel_id ORDER BY v.views DESC) AS pos
              FROM videos v JOIN channels c ON c.id=v.channel_id WHERE c.status IN ('tracking','radar'))
             WHERE pos<=5 OR published_at>?""", (iso(now() - timedelta(days=90)),))]
        job.log(f"Actualizando {len(video_ids)} vídeos...")
        at, done = iso(), 0
        for batch, items in youtube_api.videos(video_ids):
            job.check()
            for item in items:
                v, _ = youtube_api.parse_video(item)
                if v and con.execute("SELECT 1 FROM videos WHERE id=?", (v["id"],)).fetchone():
                    save_video(con, v, at)
            con.commit()
            done += len(batch)
            job.progress(done, len(video_ids), "vídeos")

        changed = rules.apply(con)
        db.set_setting(con, "last_refresh", iso())
        con.commit()
        job.log(f"Cambios de estado: {changed or 'ninguno'}")

        new_v = _scan_tracking(job, con) if scan_new else 0
        post_process(job, con, [r[0] for r in con.execute("SELECT id FROM channels WHERE status!='discarded' "
                                                          "ORDER BY status='tracking' DESC")])
        job.log(f"Radar actualizado. {new_v} vídeos nuevos de más de 4 min.")
        return {"channels": len(ids), "videos": len(video_ids), "new_videos": new_v, "changes": changed}


def _scan_tracking(job, con):
    # los revisados hace más tiempo primero: si se interrumpe, la siguiente vez continúa
    ids = [r[0] for r in con.execute(
        "SELECT id FROM channels WHERE status='tracking' AND (last_ytdlp_scan IS NULL OR last_ytdlp_scan<?) "
        "ORDER BY COALESCE(last_ytdlp_scan,'')", (iso(now() - timedelta(hours=24)),))]
    job.log(f"Buscando vídeos nuevos en {len(ids)} canales en seguimiento (yt-dlp, sin cuota)...")
    pending, scanned, total, errors = [], [], 0, 0

    def flush():
        """Los canales solo se dan por revisados cuando sus vídeos nuevos ya están guardados."""
        nonlocal total
        if pending:
            total += enrich(job, con, _unknown_videos(con, pending), source="snowball")[2]
        con.executemany("UPDATE channels SET last_ytdlp_scan=? WHERE id=?", [(iso(), c) for c in scanned])
        con.commit()
        pending.clear()
        scanned.clear()

    for i, cid in enumerate(ids, 1):
        job.check()
        try:
            entries = discovery.channel_videos(cid, cancel=job.cancel)
        except discovery.Blocked as e:
            job.log(str(e))
            break
        except discovery.Cancelled:
            raise
        except Exception as e:
            errors += 1
            if errors <= 5:
                job.log(f"No se pudo revisar un canal: {str(e)[:100]}")
            continue
        pending.extend(_unknown_videos(con, [e["id"] for e in entries]))
        scanned.append(cid)
        if len(pending) >= 50 or len(scanned) >= 25:
            flush()
        job.progress(i, len(ids), "canales revisados con yt-dlp")
    flush()
    return total


def recheck_old(job, max_channels=100):
    """Revisa canales que la herramienta antigua descartó por tener > 30 días (ahora el límite es mayor)."""
    with db.session() as con:
        r = db.rules(con)
        ids = [x[0] for x in con.execute(
            "SELECT channel_id FROM old_ids WHERE checked_at IS NULL AND source='legacy_long' "
            "AND channel_id NOT IN (SELECT id FROM channels)")]
        job.log(f"Quedan {len(ids)} descartados antiguos. Buscando hasta {max_channels} que aún sirvan...")
        chosen = []
        for batch in chunks(ids, 50):
            job.check()
            _, found = next(youtube_api.channels(batch))
            for cid in batch:
                c = found.get(cid)
                ok = (c is not None and c["created_at"]
                      and (now() - parse(c["created_at"])).days <= r["track_max_age_days"]
                      and (c["video_count"] or 0) > 0
                      and (c["subscribers"] or 0) <= r["discard_max_subs"]
                      and (c["total_views"] or 0) >= r["outlier_min_views"])
                if not ok:
                    con.execute("UPDATE old_ids SET checked_at=? WHERE channel_id=?", (iso(), cid))
                elif len(chosen) < max_channels:
                    chosen.append(cid)  # si no cabe, se queda sin marcar para la próxima vez
            con.commit()
            if len(chosen) >= max_channels:
                break
        channel_ids = set()
        for i, cid in enumerate(chosen, 1):
            job.check()
            try:
                entries = discovery.channel_videos(cid, limit=15, cancel=job.cancel)
            except discovery.Blocked as e:
                job.log(str(e))
                break
            except discovery.Cancelled:
                raise
            except Exception:
                continue
            channel_ids |= enrich(job, con, _unknown_videos(con, [e["id"] for e in entries]),
                                  source="legacy_old")[0]
            con.execute("UPDATE old_ids SET checked_at=? WHERE channel_id=?", (iso(), cid))
            con.commit()
            job.progress(i, len(chosen), "canales")
        post_process(job, con, list(channel_ids))
        job.log(f"{len(channel_ids)} canales antiguos recuperados.")
        return {"recovered": len(channel_ids)}
