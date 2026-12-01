"""Servidor local (solo 127.0.0.1)."""
import os

from flask import Flask, jsonify, request, send_from_directory

from . import ai, config, db, jobs, niches, query, rules, scan, youtube_api
from .util import to_int

STATIC = os.path.join(os.path.dirname(__file__), "static")


def create_app():
    app = Flask(__name__, static_folder=None)

    @app.before_request
    def guard():
        # evita que otra web abierta en el navegador lea datos o dispare acciones contra este servidor
        if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
            return "Host no permitido", 403
        if request.method != "GET" and request.headers.get("X-Radar") != "1":
            return "Petición no permitida", 403

    def body():
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def strings(value):
        return [str(x).strip() for x in value if str(x).strip()] if isinstance(value, list) else []

    def error(msg, code=400):
        return jsonify(error=msg), code

    def start(kind, label, fn, keywords=None):
        if not jobs.start(kind, label, fn, keywords):
            return error("Ya hay un trabajo en marcha. Espera a que acabe o detenlo.", 409)
        return jsonify(ok=True)

    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(STATIC, name)

    @app.get("/api/state")
    def state():
        with db.session() as con:
            return jsonify(
                **query.facets(con), rules=db.rules(con), last_refresh=db.get_setting(con, "last_refresh"),
                quota={"used": youtube_api.quota_used_today(), "limit": config.DAILY_QUOTA},
                ai={"available": ai.available(), "enabled": ai.enabled(con), "model": config.gemini_model(),
                    "pending": len(ai.pending_ids(con))},
                job=jobs.current.as_dict() if jobs.current else None, styles_all=ai.STYLES)

    @app.get("/api/channels")
    def channel_list():
        with db.session() as con:
            return jsonify(query.channels(con, request.args))

    @app.get("/api/videos")
    def video_list():
        with db.session() as con:
            return jsonify(query.videos(con, request.args))

    @app.get("/api/niches")
    def niche_list():
        with db.session() as con:
            return jsonify(query.niche_ranking(con))

    @app.get("/api/overview")
    def overview():
        with db.session() as con:
            return jsonify(query.overview(con))

    @app.post("/api/search")
    def search():
        keywords = strings(body().get("keywords"))
        if not keywords:
            return error("Escribe al menos una keyword.")
        return start("search", f"Buscando {len(keywords)} keywords", lambda j: scan.search(j, keywords), keywords)

    @app.post("/api/refresh")
    def refresh():
        return start("refresh", "Actualizando radar", scan.refresh)

    @app.post("/api/auto-refresh")
    def auto_refresh():
        with db.session() as con:
            due = query.needs_refresh(con) and con.execute("SELECT 1 FROM channels LIMIT 1").fetchone()
        if due and not os.environ.get("RADAR_NO_AUTO"):
            return jsonify(started=jobs.start("refresh", "Actualización automática (más de 24 h)", scan.refresh))
        return jsonify(started=False)

    @app.post("/api/recheck-old")
    def recheck_old():
        return start("recheck_old", "Revisando descartados antiguos", scan.recheck_old)

    @app.post("/api/job/cancel")
    def cancel():
        if jobs.current:
            jobs.current.cancel.set()
        return jsonify(ok=True)

    @app.post("/api/channels/status")
    def set_status():
        data = body()
        status, ids = data.get("status"), strings(data.get("ids"))
        if status not in ("tracking", "radar", "discarded", "auto") or not ids:
            return error("Datos no válidos")
        with db.session() as con:
            for cid in ids:
                if status == "auto":
                    con.execute("UPDATE channels SET status_locked=0, status='radar', status_reason='', "
                                "radar_since=NULL WHERE id=?", (cid,))
                else:
                    con.execute("UPDATE channels SET status=?, status_locked=1, status_reason='manual' WHERE id=?",
                                (status, cid))
            if status == "auto":
                rules.apply(con, ids)
        return jsonify(ok=True)

    @app.post("/api/channels/edit")
    def edit():
        data = body()
        fields = data.get("fields")
        if not data.get("id") or not isinstance(fields, dict):
            return error("Datos no válidos")
        with db.session() as con:
            niches.edit_manual(con, str(data["id"]), {k: str(v or "") for k, v in fields.items()})
        return jsonify(ok=True)

    @app.post("/api/tags")
    def create_tag():
        name = str(body().get("name", "")).strip()[:60]
        if not name:
            return error("Nombre vacío")
        with db.session() as con:
            con.execute("INSERT OR IGNORE INTO custom_tags (name) VALUES (?)", (name,))
        return jsonify(ok=True)

    @app.post("/api/tags/delete")
    def delete_tag():
        with db.session() as con:
            con.execute("DELETE FROM custom_tags WHERE id=?", (to_int(body().get("id")),))
        return jsonify(ok=True)

    @app.post("/api/channels/tags")
    def tag_channels():
        data = body()
        tag, ids = to_int(data.get("tag")), strings(data.get("ids"))
        with db.session() as con:
            if not ids or not con.execute("SELECT 1 FROM custom_tags WHERE id=?", (tag,)).fetchone():
                return error("Elige una etiqueta y al menos un canal")
            if data.get("remove"):
                con.executemany("DELETE FROM channel_tags WHERE channel_id=? AND tag_id=?", [(i, tag) for i in ids])
            else:
                con.executemany("INSERT OR IGNORE INTO channel_tags SELECT id, ? FROM channels WHERE id=?",
                                [(tag, i) for i in ids])
        return jsonify(ok=True)

    @app.post("/api/rules")
    def save_rules():
        data = body()
        new = {}
        if not data.get("reset"):
            for key, default in config.DEFAULT_RULES.items():
                try:
                    value = type(default)(float(data.get(key, default)))
                except (TypeError, ValueError, OverflowError):
                    return error(f"Valor no válido en {key}")
                if value < 0:
                    return error(f"{key} no puede ser negativo")
                new[key] = value
        with db.session() as con:
            db.set_setting(con, "rules", new)
            changed = rules.apply(con)
        return jsonify(ok=True, changed=changed)

    @app.post("/api/ai")
    def toggle_ai():
        on = bool(body().get("enabled"))
        if on and not ai.available():
            return error("Falta GEMINI_API_KEY en .env")
        with db.session() as con:
            db.set_setting(con, "ai_enabled", on)
        return jsonify(ok=True)

    def ai_off():
        with db.session() as con:
            return None if ai.enabled(con) else error("Activa el Modo IA primero.")

    @app.post("/api/classify")
    def classify():
        if (no := ai_off()):
            return no
        force = bool(body().get("force"))

        def run(job):
            with db.session() as con:
                return {"classified": ai.classify_pending(con, job, force)}
        return start("classify", "Clasificando con IA", run)

    @app.post("/api/ai/keywords")
    def ai_keywords():
        if (no := ai_off()):
            return no
        topic = str(body().get("topic", "")).strip()[:300]
        if not topic:
            return error("Escribe un tema")
        try:
            return jsonify(keywords=ai.search_keywords(topic, body().get("language")))
        except ai.AIError as e:
            return error(str(e), 502)

    @app.post("/api/similar")
    def similar():
        data = body()
        use_ai = data.get("mode") == "ai"
        with db.session() as con:
            titles = [r[0] for r in con.execute(
                "SELECT title FROM videos WHERE channel_id=? ORDER BY views DESC LIMIT ?",
                (str(data.get("id")), 10 if use_ai else 40))]
        if not titles:
            return error("Este canal no tiene vídeos guardados")
        if not use_ai:
            return jsonify(keywords=niches.title_keywords(titles))
        if (no := ai_off()):
            return no
        try:
            return jsonify(keywords=ai.similar_keywords(titles))
        except ai.AIError as e:
            return error(str(e), 502)

    return app
