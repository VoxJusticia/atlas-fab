"""Dialogue généré automatiquement à partir de la description d'une opération."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout)

from ..core import cancel
from ..fmt import nb

from ..core.document import Document, SceneObject
from ..ops.base import Operation

_last_values: dict[str, dict] = {}
_last_new_object: dict[str, bool] = {}


# paramètre d'opération -> réglage « Tolérances par défaut » qui donne sa valeur de départ
SETTING_DEFAULTS = {"simplify": "tol/simplify", "keep_features": "step/sharp"}


def forget_defaults():
    """Les valeurs retenues des dialogues sont oubliées pour les paramètres liés aux tolérances."""
    for vals in _last_values.values():
        for k in SETTING_DEFAULTS:
            vals.pop(k, None)


class OperationDialog(QDialog):
    def __init__(self, op: Operation, doc: Document, target: SceneObject, parent=None, hints: dict | None = None,
                 preview=None, viewport=None, live: bool = True):
        super().__init__(parent)
        self.op, self.doc, self.target = op, doc, target
        self.setWindowTitle(op.label.rstrip("…"))
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)

        head = QLabel(f"<b>Objet :</b> {target.name}")
        lay.addWidget(head)
        if op.description:
            d = QLabel(op.description)
            d.setWordWrap(True)
            d.setStyleSheet("color: #aaa;")
            lay.addWidget(d)
        if hints:
            h = QLabel(" · ".join(f"{k} : {v}" for k, v in hints.items()))
            h.setStyleSheet("color: #8fb3ff;")
            h.setWordWrap(True)
            lay.addWidget(h)

        form = QFormLayout()
        lay.addLayout(form)
        self.widgets = {}
        saved = _last_values.get(op.key, {})

        self.second = None
        if op.needs_second:
            self.second = QComboBox()
            for o in doc.objects:
                if o is not target:
                    self.second.addItem(o.name, o.id)
            form.addRow("Avec l'objet", self.second)

        settings = getattr(parent, "settings", None)
        for p in op.params:
            default = p.default
            if settings is not None and p.key in SETTING_DEFAULTS:      # tolérance par défaut (Paramètres)
                default = type(p.default)(settings.value(SETTING_DEFAULTS[p.key], p.default))
            val = saved.get(p.key, default)
            if p.choices:
                w = QComboBox()
                w.addItems(p.choices)
                w.setCurrentText(str(val))
            elif isinstance(p.default, bool):
                w = QCheckBox()
                w.setChecked(bool(val))
            elif isinstance(p.default, int):
                w = QSpinBox()
                w.setRange(int(p.min if p.min is not None else -10**9), int(p.max if p.max is not None else 10**9))
                w.setSingleStep(int(p.step or 1))
                w.setValue(int(val))
                w.setSuffix(p.suffix)
            else:
                w = QDoubleSpinBox()
                w.setDecimals(p.decimals)
                w.setRange(p.min if p.min is not None else -1e9, p.max if p.max is not None else 1e9)
                w.setSingleStep(p.step or 0.1)
                w.setValue(float(val))
                w.setSuffix(p.suffix)
            if p.tip:
                w.setToolTip(p.tip)
            self.widgets[p.key] = w
            form.addRow(p.label, w)

        self.new_object = QCheckBox("Créer un nouvel objet (garder l'original)")
        self.new_object.setChecked(_last_new_object.get(op.key, False))
        lay.addWidget(self.new_object)
        if op.always_new:
            self.new_object.setChecked(True)
            self.new_object.hide()
        n_curves = len(getattr(target, "curves", []) or [])
        self.copy_curves = QCheckBox(f"Copier les courbes ({n_curves}) dans le nouvel objet")
        self.copy_curves.setToolTip("Par défaut, les courbes restent sur l'objet d'origine (pas de doublon).")
        self.copy_curves.setChecked(False)
        lay.addWidget(self.copy_curves)
        self.copy_curves.setVisible(n_curves > 0 and self.new_object.isChecked())
        self.new_object.toggled.connect(lambda on: self.copy_curves.setVisible(n_curves > 0 and on))

        # ------------------------------------------------ aperçu en direct
        self._preview_fn, self._viewport = preview, viewport
        self._gen, self._stop, self._cache = 0, None, None
        self._prev_sig = _Signals()
        self._prev_sig.done.connect(self._preview_done)
        self.live = QCheckBox("Aperçu en direct")
        self.live.setChecked(live)
        self.live.setToolTip("Résultat affiché en violet clair dans la vue, recalculé à chaque réglage.\n"
                             "On peut tourner la vue pendant le réglage. Réglage par défaut : Paramètres.")
        self.preview_lbl = QLabel()
        self.preview_lbl.setStyleSheet("color: #b9b0f0;")
        self.preview_lbl.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(self.live)
        row.addWidget(self.preview_lbl, 1)
        if preview is not None and viewport is not None:
            lay.addLayout(row)
        else:
            self.live.hide()
        self._sel_version = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(350)
        self._timer.timeout.connect(self._run_preview)
        for w in self.widgets.values():
            for sig in ("valueChanged", "currentTextChanged", "toggled"):
                if hasattr(w, sig):
                    getattr(w, sig).connect(lambda *_: self._timer.start())
                    getattr(w, sig).connect(lambda *_: self._draw_guide())
                    break
        QTimer.singleShot(0, self._draw_guide)
        if self.second is not None:
            self.second.currentIndexChanged.connect(lambda *_: self._timer.start())
        self.live.toggled.connect(self._live_toggled)
        if self.live.isChecked() and not self.live.isHidden():
            QTimer.singleShot(0, self._timer.start)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Appliquer")
        buttons.button(QDialogButtonBox.Cancel).setText("Annuler")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        if op.needs_second and self.second.count() == 0:
            buttons.button(QDialogButtonBox.Ok).setEnabled(False)
            lay.insertWidget(1, QLabel("Il faut au moins deux objets."))

    # ------------------------------------------------------------------ aperçu
    def _key(self, params: dict):
        other = self.second_object()
        return repr(sorted(params.items())), (other.id if other is not None else None), self._sel_version

    def selection_changed(self):
        """Zone repeinte pendant le réglage : l'aperçu est refait."""
        self._sel_version += 1
        self._cache = None
        self._timer.start()

    def _live_toggled(self, on: bool):
        if on:
            self._timer.start()
        else:
            self._cancel_preview()
            self._viewport.clear_op_preview()
            self.preview_lbl.setText("")

    def _cancel_preview(self):
        if self._stop is not None:
            self._stop.set()
        self._gen += 1

    def _run_preview(self):
        if not self.live.isChecked() or self._preview_fn is None:
            return
        params = self._read()
        key = self._key(params)
        if self._cache is not None and self._cache[0] == key:
            return
        fn = self._preview_fn(params, self.second_object())
        if fn is None:
            return
        self._cancel_preview()
        gen, stop = self._gen, threading.Event()
        self._stop = stop
        self.preview_lbl.setText("Aperçu : calcul…")
        sig = self._prev_sig

        class Job(QRunnable):
            def run(self_):
                cancel.set_token(stop)
                t0 = time.perf_counter()
                try:
                    res, err = fn(), None
                except cancel.Cancelled:
                    return
                except Exception as e:  # noqa: BLE001 — affiché dans le dialogue
                    res, err = None, str(e) or type(e).__name__
                finally:
                    cancel.set_token(None)
                if not stop.is_set():
                    sig.done.emit((gen, key, res, err, time.perf_counter() - t0))

        QThreadPool.globalInstance().start(Job())

    def _preview_done(self, payload):
        gen, key, res, err, seconds = payload
        if gen != self._gen or not self.isVisible() or not self.live.isChecked():
            return
        if err is not None:
            self._cache = None
            self._viewport.clear_op_preview()
            self.preview_lbl.setText(f"<span style='color:#ff9a6b'>Aperçu impossible : {err}</span>")
            return
        meshes = list(getattr(res, "meshes", [res]))
        self._cache = (key, res, seconds)
        self._viewport.show_op_preview(self.target, meshes)
        n = sum(m.n_faces for m in meshes if m is not None)
        self.preview_lbl.setText(f"Aperçu : {nb(n)} triangles · {seconds:.2f} s")

    def cached_result(self, params: dict):
        """(résultat, secondes) si l'aperçu affiché correspond exactement aux réglages validés."""
        if self._cache is not None and self._cache[0] == self._key(params):
            return self._cache[1], self._cache[2]
        return None

    def _draw_guide(self):
        """Repères de l'opération (plan de coupe…) dessinés tout de suite, avant même l'aperçu."""
        guide = getattr(self.op, "guide", None)
        vp = self._viewport
        if guide is None or vp is None or self.target is None:
            return
        try:
            items = guide(self.target.world_mesh(), self._read())
            vp.set_overlay("op_guide", [vp._m_add(data, **opts) for data, opts in items])
        except Exception:  # noqa: BLE001 — un repère raté ne bloque jamais le réglage
            vp.clear_overlay("op_guide")

    def done(self, r):
        self._timer.stop()
        if self._viewport is not None:
            self._viewport.clear_overlay("op_guide")
        if self._stop is not None and r != QDialog.Accepted:
            self._stop.set()
        self._gen += 1 if r != QDialog.Accepted else 0
        super().done(r)

    def _read(self) -> dict:
        out = {}
        for key, w in self.widgets.items():
            if isinstance(w, QComboBox):
                out[key] = w.currentText()
            elif isinstance(w, QCheckBox):
                out[key] = w.isChecked()
            else:
                out[key] = w.value()
        return out

    def values(self) -> dict:
        out = {}
        for key, w in self.widgets.items():
            if isinstance(w, QComboBox):
                out[key] = w.currentText()
            elif isinstance(w, QCheckBox):
                out[key] = w.isChecked()
            else:
                out[key] = w.value()
        _last_values[self.op.key] = out
        _last_new_object[self.op.key] = self.new_object.isChecked()
        return out

    def second_object(self) -> SceneObject | None:
        return self.doc.get(self.second.currentData()) if self.second is not None else None


class _Signals(QObject):
    done = Signal(object)
