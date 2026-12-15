"""Exécution des calculs hors du thread de l'interface."""
from __future__ import annotations

import threading
import time
import traceback
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import QProgressDialog, QWidget

from ..log import log


class _Signals(QObject):
    done = Signal(object, float)
    failed = Signal(str, str)


class _Job(QRunnable):
    def __init__(self, fn: Callable, signals: _Signals, stop: threading.Event):
        super().__init__()
        self.fn, self.signals, self.stop = fn, signals, stop

    def run(self):
        from ..core import cancel
        cancel.set_token(self.stop)
        t0 = time.perf_counter()
        try:
            result = self.fn()
        except cancel.Cancelled:
            log.info("calcul arrêté par l'utilisateur après %.1f s", time.perf_counter() - t0)
            self.signals.failed.emit("Calcul arrêté.", "")
            return
        except Exception as exc:  # noqa: BLE001 — remonté à l'interface
            log.exception("échec du calcul")
            self.signals.failed.emit(str(exc) or exc.__class__.__name__, traceback.format_exc())
            return
        finally:
            cancel.set_token(None)
        log.info("calcul terminé en %.2f s", time.perf_counter() - t0)
        self.signals.done.emit(result, time.perf_counter() - t0)


class TaskRunner(QObject):
    """Lance une fonction dans un thread avec une fenêtre « calcul en cours » non bloquante."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.parent_widget = parent
        self.pool = QThreadPool.globalInstance()
        self.busy = False
        self._keep: list = []

    def run(self, label: str, fn: Callable, on_done: Callable, on_error: Callable):
        if self.busy:
            return False
        self.busy = True
        log.info("calcul : %s", label)
        stop = threading.Event()
        dlg = QProgressDialog(label, "Arrêter", 0, 0, self.parent_widget)
        dlg.setWindowTitle("Atlas-Fab")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(300)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        signals = _Signals()
        self._keep.append(signals)
        state = {"open": True}

        def finish():
            if not state["open"]:
                return False
            state["open"] = False
            self.busy = False
            dlg.close()
            return True

        def done(result, seconds):
            if finish():
                on_done(result, seconds)
            self._drop(signals)

        def failed(msg, tb):
            was_open = finish()
            self._drop(signals)
            if was_open and not stop.is_set():
                on_error(msg, tb)

        def cancel_requested():
            # l'interface est rendue tout de suite ; le calcul s'arrête au prochain point de contrôle et son
            # résultat éventuel est ignoré. (QProgressDialog émet aussi canceled quand on la ferme en fin de
            # calcul normal : ignoré dans ce cas)
            if not state["open"]:
                return
            stop.set()
            log.info("arrêt demandé : %s", label)
            if finish() and hasattr(self.parent_widget, "statusBar"):
                self.parent_widget.statusBar().showMessage("Calcul arrêté.", 6000)

        dlg.canceled.connect(cancel_requested)
        # sans setValue, QProgressDialog ne s'affiche jamais seule : on la montre si le calcul dépasse 300 ms
        QTimer.singleShot(300, lambda: state["open"] and dlg.show())
        signals.done.connect(done, Qt.QueuedConnection)
        signals.failed.connect(failed, Qt.QueuedConnection)
        self.pool.start(_Job(fn, signals, stop))
        return True

    def _drop(self, signals):
        if signals in self._keep:
            self._keep.remove(signals)
