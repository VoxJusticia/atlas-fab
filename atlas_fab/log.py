r"""Journal d'Atlas-Fab : un fichier texte par jour d'utilisation (gardé 10 jours), pour comprendre après coup une
erreur ou un plantage. Emplacement : %LOCALAPPDATA%\Atlas\logs (menu Aide › Ouvrir le dossier des journaux).

Erreurs non gérées (thread principal, threads de calcul, Qt) : écrites dans le journal au lieu d'être perdues."""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

log = logging.getLogger("atlas")
log.addHandler(logging.NullHandler())


def log_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "Atlas" / "logs"


def setup(version: str = "") -> Path | None:
    """À appeler une fois au lancement. Renvoie le chemin du journal (None si le dossier est inaccessible)."""
    if getattr(setup, "done", False):
        return getattr(setup, "path", None)
    setup.done = True
    path = None
    try:
        d = log_dir()
        d.mkdir(parents=True, exist_ok=True)
        path = d / "atlas_fab.log"
        h = TimedRotatingFileHandler(path, when="midnight", backupCount=10, encoding="utf-8", delay=True)
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s [%(threadName)s] %(message)s",
                                         "%Y-%m-%d %H:%M:%S"))
        log.addHandler(h)
        log.setLevel(logging.INFO)
    except OSError:
        path = None
    setup.path = path

    def excepthook(tp, val, tb):
        log.critical("erreur non gérée", exc_info=(tp, val, tb))
        sys.__excepthook__(tp, val, tb)

    def thread_hook(args):
        log.critical("erreur non gérée dans %s", args.thread.name if args.thread else "?",
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = excepthook
    threading.excepthook = thread_hook
    try:      # plantage natif (bibliothèque C++ : MeshLab, VTK…) : la pile Python est écrite dans crash.log
        import faulthandler
        crash = open(log_dir() / "crash.log", "a", encoding="utf-8")
        crash.write(f"\n==== session {os.getpid()} · {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        crash.flush()
        faulthandler.enable(crash, all_threads=True)
        setup.crash_file = crash
    except (OSError, RuntimeError):
        pass
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler

        def qt_handler(mode, ctx, msg):
            if mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
                log.error("Qt : %s", msg)
            elif mode == QtMsgType.QtWarningMsg:
                log.warning("Qt : %s", msg)

        qInstallMessageHandler(qt_handler)
    except Exception:  # noqa: BLE001
        pass
    import platform
    log.info("──── démarrage d'Atlas-Fab %s · Python %s · %s", version, platform.python_version(), platform.platform())
    return path
