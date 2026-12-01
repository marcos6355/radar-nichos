"""Rutas, claves y reglas por defecto."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
# RADAR_DB permite probar contra una base de datos de usar y tirar
DB_PATH = os.environ.get("RADAR_DB") or os.path.join(DATA_DIR, "radar.db")
HOST = "127.0.0.1"
PORT = int(os.environ.get("RADAR_PORT") or 8765)

MIN_SECONDS = 240          # solo se guardan vídeos de MÁS de 4 minutos
DAILY_QUOTA = 10_000
QUOTA_RESERVE = 1_000      # libre para la extensión CanalStats
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

DEFAULT_RULES = {
    "track_max_age_days": 180,
    "outlier_score": 3.0,
    "outlier_min_views": 10_000,
    "track_min_views": 25_000,
    "discard_max_subs": 500_000,
    "discard_max_age_days": 730,
    "radar_stale_days": 14,
    "spike_views_gain": 10_000,   # visitas ganadas por el canal en ~24 h...
    "spike_views_pct": 10.0,      # ...que además sean este % de su total
    "spike_subs_gain": 500,
    "spike_subs_pct": 10.0,
    "spike_video_vph": 500,       # o un vídeo ganando estas visitas por hora
}


def env_value(name, default=None):
    """Variable de entorno o, si no está, la línea NAME=valor de .env."""
    if os.environ.get(name):
        return os.environ[name]
    path = os.path.join(ROOT, ".env")
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                k, sep, v = line.strip().partition("=")
                if sep and k.strip() == name:
                    return v.strip().strip('"').strip("'") or default
    return default


def gemini_key():
    return env_value("GEMINI_API_KEY")


def gemini_model():
    return env_value("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
