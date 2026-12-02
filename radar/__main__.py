"""python -m radar  -> importa los datos antiguos (una vez), arranca el servidor local y abre el navegador."""
import ctypes
import logging
import os
import socket
import subprocess
import sys
import threading
import webbrowser

from . import config, db, migrate, niches


def low_priority():
    if sys.platform == "win32":
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)  # BELOW_NORMAL
    else:
        try:
            os.nice(10)  # Linux/macOS: prioridad baja
        except Exception:
            pass


def open_browser(url):
    for base in ("%ProgramFiles%", "%ProgramFiles(x86)%", "%LocalAppData%"):
        chrome = os.path.expandvars(base + r"\Google\Chrome\Application\chrome.exe")
        if os.path.exists(chrome):
            subprocess.Popen([chrome, '--profile-directory=Default', url])
            return
    webbrowser.open(url)


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    url = f"http://{config.HOST}:{config.PORT}/"
    show = "--no-browser" not in sys.argv
    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex((config.HOST, config.PORT)) == 0:
            print(f"El radar ya está abierto en {url}")
            if show:
                open_browser(url)
            return
    os.environ.setdefault("OMP_NUM_THREADS", "2")
    low_priority()
    con = db.init()
    # con una base de datos de prueba (RADAR_DB) solo se importa si se pide
    if not os.environ.get("RADAR_DB") or "--import" in sys.argv:
        stats = migrate.run(con)
        if stats:
            print(f"Datos antiguos importados: {stats}")
    fixed = niches.normalize(con)  # nichos siempre de la lista general; no toca lo editado a mano
    if fixed:
        print(f"Nichos generalizados en {fixed} canales")
    con.execute("UPDATE search_runs SET status='interrupted' WHERE status='running'")
    con.commit()
    con.close()
    from .web import create_app
    app = create_app()
    print(f"Radar en {url}  (cierra esta ventana para pararlo)")
    if show:
        threading.Timer(1.0, open_browser, [url]).start()
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    app.run(host=config.HOST, port=config.PORT, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
