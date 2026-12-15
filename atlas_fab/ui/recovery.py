"""Sauvegarde automatique et récupération après plantage.

Chaque session écrit, toutes les quelques minutes et seulement si le projet a changé, une copie
autosave_<pid>.atlas (+ .json : chemin du projet d'origine, heure) dans le dossier de données d'Atlas-Fab, et
pose un verrou session_<pid>.lock. Fermeture normale : verrou et copie supprimés. Au lancement suivant, un
verrou dont le processus n'existe plus = session plantée → récupération proposée.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtWidgets import QMessageBox

from ..core import project

INTERVAL_MS = 3 * 60 * 1000


def _alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259     # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class Recovery:
    def __init__(self, win):
        self.win = win
        base = QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation) or str(Path.home() / ".atlas")
        self.dir = Path(base) / "recovery"
        self.dir.mkdir(parents=True, exist_ok=True)
        pid = os.getpid()
        self.lock = self.dir / f"session_{pid}.lock"
        self.file = self.dir / f"autosave_{pid}.atlas"
        self.meta = self.dir / f"autosave_{pid}.json"
        self._busy = False
        self._stamp = None          # pile d'annulation au dernier enregistrement auto
        self.lock.write_text(str(pid), encoding="utf-8")
        self.timer = QTimer(win)
        self.timer.timeout.connect(self.autosave)
        self.timer.start(INTERVAL_MS)

    # ------------------------------------------------------------ écriture
    def autosave(self):
        doc = self.win.doc
        if self._busy or not doc.modified or not doc.objects:
            return
        stamp = doc.revision
        if stamp == self._stamp:
            return
        objects, active, view = list(doc.objects), doc.active, self.win._view_state()
        src = str(self.win.project_path) if self.win.project_path else None
        self._busy = True

        def run():
            try:
                tmp = self.file.with_name(self.file.stem + "_tmp.atlas")
                project.save(tmp, objects, active, view)
                os.replace(tmp, self.file)
                self.meta.write_text(json.dumps({"project": src, "time": time.time()}), encoding="utf-8")
                self._stamp = stamp
            except Exception:  # noqa: BLE001  (une sauvegarde de secours ne doit jamais gêner le travail)
                pass
            finally:
                self._busy = False
        threading.Thread(target=run, daemon=True).start()

    def clean_exit(self):
        self.timer.stop()
        for p in (self.file, self.meta, self.lock):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass

    # ------------------------------------------------------------ récupération
    def crashed_sessions(self):
        """[(fichier autosave, méta)] des sessions disparues sans fermeture normale, la plus récente d'abord."""
        out = []
        for lock in self.dir.glob("session_*.lock"):
            try:
                pid = int(lock.stem.split("_")[1])
            except ValueError:
                continue
            if _alive(pid):
                continue
            f = self.dir / f"autosave_{pid}.atlas"
            m = self.dir / f"autosave_{pid}.json"
            if f.exists():
                try:
                    meta = json.loads(m.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    meta = {"project": None, "time": f.stat().st_mtime}
                out.append((f, meta, lock))
            else:
                lock.unlink(missing_ok=True)
        return sorted(out, key=lambda t: -t[1].get("time", 0))

    def offer_restore(self):
        from PySide6.QtWidgets import QApplication
        # jamais pendant l'écran de démarrage : il reste au premier plan et cacherait la question (Atlas-Fab
        # semblait alors bloqué à « Préparation de la vue 3D… »)
        if any(w.isVisible() and w.__class__.__name__ == "Splash" for w in QApplication.topLevelWidgets()) \
                or not self.win.isVisible():
            QTimer.singleShot(400, self.offer_restore)
            return
        sessions = self.crashed_sessions()
        if not sessions:
            return
        self.win.raise_()
        self.win.activateWindow()
        f, meta, lock = sessions[0]
        when = time.strftime("%d/%m à %H:%M", time.localtime(meta.get("time", f.stat().st_mtime)))
        name = Path(meta["project"]).name if meta.get("project") else "projet sans nom"
        r = QMessageBox.question(
            self.win, "Atlas-Fab — récupération",
            f"Atlas-Fab ne s'est pas fermé normalement lors de la dernière session.\n\n"
            f"Une sauvegarde automatique de « {name} » du {when} est disponible. La récupérer ?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if r == QMessageBox.Yes:
            self.win.restore_autosave(f, meta.get("project"), lambda: self.discard(sessions[:1]))
            self.discard(sessions[1:])
        else:
            self.discard(sessions)

    def discard(self, sessions):
        for f, _, lock in sessions:
            for p in (f, f.with_suffix(".json"), lock):
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
