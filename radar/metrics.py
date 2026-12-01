"""Métricas calculadas a partir de los snapshots."""
from datetime import timedelta

from .util import now, parse

WINDOWS = {"24h": 24, "48h": 48, "7d": 168}


def age_days(created_at, at=None):
    d = parse(created_at)
    return None if d is None else max(0, ((at or now()) - d).days)


def channel_average(total_views, video_count):
    return total_views / video_count if total_views is not None and video_count else None


def outlier(views, subscribers, average, rules):
    """(visitas/suscriptores, visitas/media del canal, puntuación = la mayor, es_outlier).

    Es outlier si la puntuación llega al mínimo Y el vídeo tiene al menos outlier_min_views visitas.
    """
    by_subs = views / subscribers if subscribers else None
    by_avg = views / average if average else None
    score = max((x for x in (by_subs, by_avg) if x is not None), default=0.0)
    is_outlier = views >= rules["outlier_min_views"] and score >= rules["outlier_score"]
    return by_subs, by_avg, score, is_outlier


def gain(snaps, field, hours):
    """Ganancia en las últimas `hours` horas, comparando el último snapshot con el anterior más cercano a esa
    distancia (se admite de 0,75x a 1,5x y se escala). None si todavía no hay historial suficiente.
    snaps: filas ordenadas por taken_at con 'taken_at' y `field`."""
    usable = [s for s in snaps if s[field] is not None]
    if len(usable) < 2:
        return None
    last = usable[-1]
    t_last = parse(last["taken_at"])
    best = None
    for s in usable[:-1]:
        elapsed = (t_last - parse(s["taken_at"])) / timedelta(hours=1)
        if 0.75 * hours <= elapsed <= 1.5 * hours:
            if best is None or abs(elapsed - hours) < abs(best[0] - hours):
                best = (elapsed, s)
    if best is None:
        return None
    return round((last[field] - best[1][field]) * hours / best[0])


def recent_vph(snaps):
    """Visitas por hora entre el último snapshot y el anterior separado al menos 1 h."""
    if len(snaps) < 2:
        return None
    last = snaps[-1]
    for s in reversed(snaps[:-1]):
        hours = (parse(last["taken_at"]) - parse(s["taken_at"])) / timedelta(hours=1)
        if hours >= 1:
            return max(0.0, (last["views"] - s["views"]) / hours)
    return None


def lifetime_vph(views, published_at, at=None):
    d = parse(published_at)
    if d is None:
        return None
    return views / max(1.0, ((at or now()) - d) / timedelta(hours=1))
