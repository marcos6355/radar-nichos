"""API oficial de YouTube en lotes de 50. Reutiliza la clave, el cliente (api_get, con su caché y reintentos)
y el contador de cuota (data/quota.json) de niche_finder.py. Nunca usa search.list."""
import re
import threading

import niche_finder as legacy

from . import config
from .util import chunks, to_int

_lock = threading.Lock()


class ApiError(Exception):
    pass


class QuotaLimit(ApiError):
    pass


def quota_used_today():
    return legacy.quota_used_today()


def call(endpoint, **params):
    if endpoint not in ("channels", "videos"):
        raise ValueError(f"endpoint no permitido: {endpoint}")
    key = legacy.load_api_key(None)
    if not key:
        raise ApiError("Falta YT_API_KEY en .env")
    with _lock:
        if quota_used_today() >= config.DAILY_QUOTA - config.QUOTA_RESERVE:
            raise QuotaLimit("Cuota diaria agotada (se reservan 1.000 unidades). Se reinicia a las 09:00.")
        legacy.quota_used = 0
        try:
            return legacy.api_get(endpoint, key, **params)
        except legacy.QuotaExhausted:
            raise QuotaLimit("YouTube dice que la cuota de hoy está agotada.")
        except SystemExit as e:  # api_get sale así con errores 400/403
            raise ApiError(str(e).replace(key, "***").strip())
        except RuntimeError as e:
            raise ApiError(str(e).replace(key, "***"))
        finally:
            if legacy.quota_used:
                legacy.record_quota()
                legacy.quota_used = 0


def duration_seconds(iso_duration):
    m = re.fullmatch(r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", iso_duration or "")
    if not m:
        return 0
    w, d, h, mi, s = (int(x) if x else 0 for x in m.groups())
    return w * 604800 + d * 86400 + h * 3600 + mi * 60 + s


def _thumb(snippet):
    th = snippet.get("thumbnails", {})
    return (th.get("medium") or th.get("high") or th.get("default") or {}).get("url", "")


def parse_channel(item):
    sn, st = item["snippet"], item.get("statistics", {})
    return {
        "id": item["id"], "title": sn.get("title", ""), "handle": sn.get("customUrl", ""),
        "description": sn.get("description", ""), "country": sn.get("country", ""),
        "created_at": sn.get("publishedAt"), "thumbnail": _thumb(sn),
        "uploads_playlist": item.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads", ""),
        "subscribers": None if st.get("hiddenSubscriberCount") else to_int(st.get("subscriberCount")),
        "total_views": to_int(st.get("viewCount")), "video_count": to_int(st.get("videoCount")),
        "topics": [u.rsplit("/", 1)[-1].replace("_", " ")
                   for u in item.get("topicDetails", {}).get("topicCategories", [])],
    }


def parse_video(item):
    """(vídeo, None) si pasa el filtro estricto; (None, razón) si no."""
    sn, st = item["snippet"], item.get("statistics", {})
    if sn.get("liveBroadcastContent", "none") != "none":
        return None, "live"
    secs = duration_seconds(item.get("contentDetails", {}).get("duration"))
    if secs <= config.MIN_SECONDS:
        return None, "short"
    return {
        "id": item["id"], "channel_id": sn["channelId"], "title": sn.get("title", ""),
        "published_at": sn.get("publishedAt"), "duration_seconds": secs,
        "views": to_int(st.get("viewCount")) or 0, "likes": to_int(st.get("likeCount")),
        "comments": to_int(st.get("commentCount")), "thumbnail": _thumb(sn),
        "language": sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "",
        "category_id": sn.get("categoryId", ""),
    }, None


def channels(ids):
    """Genera (ids_del_lote, {id: canal}) por cada petición de hasta 50."""
    for batch in chunks(ids, 50):
        data = call("channels", part="snippet,statistics,contentDetails,topicDetails",
                    id=",".join(batch), maxResults=50)
        yield batch, {i["id"]: parse_channel(i) for i in data.get("items", [])}


def videos(ids):
    """Genera (ids_del_lote, items sin procesar)."""
    for batch in chunks(ids, 50):
        data = call("videos", part="snippet,statistics,contentDetails", id=",".join(batch), maxResults=50)
        yield batch, data.get("items", [])
