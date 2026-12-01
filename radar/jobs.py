"""Un único trabajo en segundo plano a la vez (regla del PC: nada en paralelo)."""
import json
import threading

from . import db, discovery
from .util import iso


class Job:
    def __init__(self, kind, label):
        self.kind, self.label = kind, label
        self.cancel = threading.Event()
        self.lines, self.running, self.status = [], True, "running"
        self.step = ""

    def log(self, msg):
        self.lines = (self.lines + [msg])[-200:]
        try:
            print(msg, flush=True)
        except Exception:
            pass

    def progress(self, done, total, what):
        self.step = f"{done}/{total} {what}"

    def check(self):
        if self.cancel.is_set():
            raise discovery.Cancelled()

    def as_dict(self):
        return {"kind": self.kind, "label": self.label, "running": self.running, "status": self.status,
                "step": self.step, "lines": self.lines[-8:]}


current = None
_lock = threading.Lock()


def start(kind, label, fn, keywords=None):
    """Lanza fn(job). Devuelve False si ya hay otro trabajo en marcha."""
    global current
    with _lock:
        if current is not None and current.running:
            return False
        job = current = Job(kind, label)

    def run():
        run_id, stats = None, {}
        try:
            with db.session() as con:
                run_id = con.execute("INSERT INTO search_runs (kind, started_at, keywords) VALUES (?,?,?)",
                                     (kind, iso(), json.dumps(keywords or [], ensure_ascii=False))).lastrowid
            stats = fn(job) or {}
            job.status = "done"
        except discovery.Cancelled:
            job.status = "cancelled"
            job.log("Trabajo detenido. Lo hecho hasta ahora se ha guardado.")
        except Exception as e:
            job.status = "error"
            job.log(f"Error: {e}")
        finally:
            try:
                with db.session() as con:
                    con.execute("UPDATE search_runs SET finished_at=?, status=?, stats=? WHERE id=?",
                                (iso(), job.status, json.dumps(stats), run_id))
            finally:
                job.running = False

    threading.Thread(target=run, daemon=True).start()
    return True
