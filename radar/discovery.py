"""Descubrimiento con yt-dlp: SOLO metadatos en modo plano, nunca descarga nada. Coste de cuota: 0."""
import json
import random
import threading
import time

from . import config, db

CACHE_SECONDS = 24 * 3600
PAUSE = (1.5, 3.0)
BACKOFF = (30, 90)
_lock = threading.Lock()
_last_call = 0.0


class Blocked(Exception):
    """YouTube está rechazando las peticiones (429): hay que parar el barrido."""


class Cancelled(Exception):
    pass


def options(limit):
    return {
        "extract_flat": True, "skip_download": True, "quiet": True, "no_warnings": True,
        "playlistend": limit, "socket_timeout": 20, "retries": 1, "extractor_retries": 1,
        "cachedir": False,
    }


def _extract(url, limit):
    from yt_dlp import YoutubeDL
    with YoutubeDL(options(limit)) as ydl:
        return ydl.extract_info(url, download=False)


def keep(entry):
    """Filtro previo: fuera Shorts, directos y duraciones conocidas <= 4 min. Sin duración -> lo verifica la API."""
    if not entry or not entry.get("id") or len(entry["id"]) != 11:
        return False
    if "/shorts/" in (entry.get("url") or ""):
        return False
    if entry.get("live_status") in ("is_live", "is_upcoming"):
        return False
    d = entry.get("duration")
    return d is None or d > config.MIN_SECONDS


def _sleep(seconds, cancel):
    if cancel is None:
        time.sleep(seconds)
    elif cancel.wait(seconds):
        raise Cancelled()


def _fetch(url, limit, cancel, extract):
    """Una llamada a yt-dlp con pausa aleatoria y reintentos ante 429/timeouts."""
    global _last_call
    for attempt in range(len(BACKOFF) + 1):
        with _lock:
            wait = _last_call + random.uniform(*PAUSE) - time.monotonic()
            if wait > 0:
                _sleep(wait, cancel)
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            try:
                return extract(url, limit)
            except Exception as e:
                low = str(e).lower()
                if "does not have a videos tab" in low or "does not exist" in low:
                    return {"entries": []}
                limited = "429" in low or "too many requests" in low or "not a bot" in low
                if not (limited or "timed out" in low or "timeout" in low or "connection" in low):
                    raise
                if attempt == len(BACKOFF):
                    if limited:
                        raise Blocked("YouTube está limitando las peticiones. Prueba dentro de unas horas.")
                    raise
            finally:
                _last_call = time.monotonic()
        _sleep(BACKOFF[attempt], cancel)


def _cached(url, limit, cancel, extract):
    key = f"{limit}|{url}"
    with db.session() as con:
        row = con.execute("SELECT fetched_at, payload FROM ytdlp_cache WHERE key=?", (key,)).fetchone()
    if row and time.time() - row["fetched_at"] < CACHE_SECONDS:
        return json.loads(row["payload"])
    info = _fetch(url, limit, cancel, extract or _extract) or {}
    fields = ("id", "url", "title", "duration", "live_status", "channel_id", "channel", "view_count")
    entries = [{k: e.get(k) for k in fields} for e in info.get("entries") or [] if e]
    with db.session() as con:
        con.execute("DELETE FROM ytdlp_cache WHERE fetched_at < ?", (time.time() - CACHE_SECONDS,))
        con.execute("INSERT OR REPLACE INTO ytdlp_cache VALUES (?,?,?)", (key, time.time(), json.dumps(entries)))
    return entries


def search(keyword, limit=50, cancel=None, extract=None):
    return [e for e in _cached(f"ytsearch{limit}:{keyword}", limit, cancel, extract) if keep(e)]


def channel_videos(channel_id, limit=30, cancel=None, extract=None):
    """Solo la pestaña /videos (ni /shorts ni /streams)."""
    entries = _cached(f"https://www.youtube.com/channel/{channel_id}/videos", limit, cancel, extract)
    return [{**e, "channel_id": channel_id} for e in entries if keep(e)]
