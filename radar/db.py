"""SQLite: esquema versionado (PRAGMA user_version) y ayudas.

Para cambiar el esquema, AÑADE un script al final de MIGRATIONS; nunca edites los anteriores.
"""
import json
import os
import sqlite3
from contextlib import contextmanager

from . import config

MIGRATIONS = [
    """
    CREATE TABLE channels (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL DEFAULT '',
        handle TEXT DEFAULT '',
        description TEXT DEFAULT '',
        country TEXT DEFAULT '',
        created_at TEXT,
        thumbnail TEXT DEFAULT '',
        uploads_playlist TEXT DEFAULT '',
        subscribers INTEGER,
        total_views INTEGER,
        video_count INTEGER,
        topics TEXT DEFAULT '[]',
        seed_keyword TEXT DEFAULT '',
        source TEXT DEFAULT '',
        niche TEXT DEFAULT '',
        subniche TEXT DEFAULT '',
        is_faceless TEXT,
        content_style TEXT,
        estimated_rpm_tier TEXT,
        niche_source TEXT DEFAULT '',
        locked_fields TEXT DEFAULT '[]',
        ai_classified_at TEXT,
        status TEXT NOT NULL DEFAULT 'radar',
        status_reason TEXT DEFAULT '',
        status_locked INTEGER NOT NULL DEFAULT 0,
        radar_since TEXT,
        last_growth_at TEXT,
        first_seen TEXT,
        last_refreshed TEXT,
        last_ytdlp_scan TEXT,
        face_checked_at TEXT
    );
    CREATE INDEX idx_channels_status ON channels(status);
    CREATE TABLE videos (
        id TEXT PRIMARY KEY,
        channel_id TEXT NOT NULL REFERENCES channels(id),
        title TEXT NOT NULL DEFAULT '',
        published_at TEXT,
        duration_seconds INTEGER NOT NULL CHECK (duration_seconds > 240),
        views INTEGER DEFAULT 0,
        likes INTEGER,
        comments INTEGER,
        thumbnail TEXT DEFAULT '',
        language TEXT DEFAULT '',
        category_id TEXT DEFAULT '',
        first_seen TEXT,
        last_refreshed TEXT
    );
    CREATE INDEX idx_videos_channel ON videos(channel_id);
    CREATE TABLE channel_snapshots (
        channel_id TEXT NOT NULL REFERENCES channels(id),
        taken_at TEXT NOT NULL,
        subscribers INTEGER,
        total_views INTEGER,
        video_count INTEGER,
        PRIMARY KEY (channel_id, taken_at)
    );
    CREATE TABLE video_snapshots (
        video_id TEXT NOT NULL REFERENCES videos(id),
        taken_at TEXT NOT NULL,
        views INTEGER,
        likes INTEGER,
        comments INTEGER,
        PRIMARY KEY (video_id, taken_at)
    );
    CREATE TABLE custom_tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
    CREATE TABLE channel_tags (
        channel_id TEXT NOT NULL REFERENCES channels(id),
        tag_id INTEGER NOT NULL REFERENCES custom_tags(id) ON DELETE CASCADE,
        PRIMARY KEY (channel_id, tag_id)
    );
    CREATE TABLE search_runs (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT DEFAULT 'running',
        keywords TEXT DEFAULT '[]',
        stats TEXT DEFAULT '{}'
    );
    -- vídeos que la API confirmó como <= 4 min: no se vuelven a consultar
    CREATE TABLE rejected_videos (id TEXT PRIMARY KEY, reason TEXT);
    -- canales que la herramienta antigua descartó por tener más de 30 días
    CREATE TABLE old_ids (channel_id TEXT PRIMARY KEY, source TEXT, checked_at TEXT);
    CREATE TABLE legacy_week_views (channel_id TEXT, date TEXT, week_views INTEGER, PRIMARY KEY (channel_id, date));
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE ytdlp_cache (key TEXT PRIMARY KEY, fetched_at REAL NOT NULL, payload TEXT NOT NULL);
    """,
]


def connect(path=None):
    path = path or config.DB_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init(path=None):
    con = connect(path)
    version = con.execute("PRAGMA user_version").fetchone()[0]
    for i, script in enumerate(MIGRATIONS[version:], version + 1):
        con.executescript(f"BEGIN;\n{script}\nPRAGMA user_version={i};\nCOMMIT;")
    return con


@contextmanager
def session(path=None):
    con = connect(path)
    try:
        yield con
        con.commit()
    finally:
        con.close()


def get_setting(con, key, default=None):
    row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_setting(con, key, value):
    con.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)))


def rules(con):
    return {**config.DEFAULT_RULES, **(get_setting(con, "rules") or {})}


def upsert(con, table, key, values):
    """INSERT o UPDATE de solo las columnas indicadas (los nombres vienen siempre del código).

    Se hace en dos pasos para que un UPDATE parcial no tropiece con columnas NOT NULL.
    """
    if con.execute(f"SELECT 1 FROM {table} WHERE {key}=?", (values[key],)).fetchone():
        cols = [c for c in values if c != key]
        if cols:
            con.execute(f"UPDATE {table} SET {', '.join(c + '=?' for c in cols)} WHERE {key}=?",
                        [values[c] for c in cols] + [values[key]])
    else:
        cols = list(values)
        con.execute(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                    [values[c] for c in cols])
