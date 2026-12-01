"""Importa data/channels*.json de la herramienta antigua. Solo LEE los JSON y se ejecuta una sola vez."""
import json
import os

from . import config, db, niches, rules
from .util import iso, parse


def _load(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _import_file(con, data, source):
    stats = {"channels": 0, "videos": 0}
    for cid, c in data.get("channels", {}).items():
        if con.execute("SELECT 1 FROM channels WHERE id=?", (cid,)).fetchone():
            continue
        measured = c.get("last_measured")  # "AAAA-MM-DD HH:MM" en UTC
        measured = iso(parse(measured.replace(" ", "T"))) if measured else None
        row = {
            "id": cid, "title": c.get("title", ""), "handle": c.get("handle", ""), "country": c.get("country", ""),
            "created_at": c.get("created"), "uploads_playlist": c.get("uploads", ""),
            "subscribers": c.get("subscribers"), "total_views": c.get("total_views"),
            "video_count": c.get("video_count"), "seed_keyword": c.get("niche", ""), "source": source,
            "is_faceless": {"yes": "Sí", "no": "No"}.get(c.get("faceless")),
            "first_seen": c.get("first_seen"), "last_refreshed": measured,
        }
        if source == "legacy_shorts":
            row.update(status="discarded", status_reason="shorts")
        else:
            row.update(status="radar", radar_since=iso())
        db.upsert(con, "channels", "id", row)
        stats["channels"] += 1
        if measured:
            con.execute("INSERT OR IGNORE INTO channel_snapshots VALUES (?,?,?,?,?)",
                        (cid, measured, c.get("subscribers"), c.get("total_views"), c.get("video_count")))
        for h in c.get("history", []):
            con.execute("INSERT OR IGNORE INTO legacy_week_views VALUES (?,?,?)",
                        (cid, h.get("date"), h.get("week_views")))
        for v in c.get("top_shorts", []):
            if v.get("seconds", 0) <= config.MIN_SECONDS:
                continue
            db.upsert(con, "videos", "id", {
                "id": v["id"], "channel_id": cid, "title": v.get("title", ""), "published_at": v.get("published"),
                "duration_seconds": v["seconds"], "views": v.get("views", 0), "thumbnail": v.get("thumb", ""),
                "first_seen": c.get("first_seen"), "last_refreshed": measured})
            if measured:
                con.execute("INSERT OR IGNORE INTO video_snapshots (video_id, taken_at, views) VALUES (?,?,?)",
                            (v["id"], measured, v.get("views", 0)))
            stats["videos"] += 1
    for cid in data.get("old_channels", []):
        con.execute("INSERT OR IGNORE INTO old_ids (channel_id, source) VALUES (?,?)", (cid, source))
    return stats


def run(con, data_dir=None):
    """Importa una sola vez. Devuelve las estadísticas o None si ya estaba hecho."""
    if db.get_setting(con, "legacy_imported"):
        return None
    data_dir = data_dir or config.DATA_DIR
    out = {}
    # primero los largos: si un canal está en las dos listas, manda la de vídeos largos
    for name, source in (("channels_long.json", "legacy_long"), ("channels.json", "legacy_shorts")):
        data = _load(os.path.join(data_dir, name))
        if data:
            out[source] = _import_file(con, data, source)
    if out:
        niches.classify_pending(con)
        rules.apply(con)
        db.set_setting(con, "legacy_imported", iso())
    con.commit()
    return out
