"""Dialogue d'alignement : l'objet actif (mobile) est placé sur un objet cible."""
from __future__ import annotations

import numpy as np
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
                               QSpinBox, QVBoxLayout)

from ..core import align

METHODS = ["Axes de trous / cylindres (sélections)", "Points caractéristiques (courbes)",
           "Surfaces (recalage fin ICP)"]
_last: dict = {}


def curve_points_world(obj, doc) -> np.ndarray:
    """Points de contrôle de la courbe de l'objet (la courbe active si elle lui appartient, sinon la dernière)."""
    curve = doc.active_curve if doc.owner_of(doc.active_curve) is obj else None
    if curve is None and obj.curves:
        curve = obj.curves[-1]
    if curve is None or not len(curve.points):
        return np.zeros((0, 3))
    m = obj.matrix()
    return curve.points @ m[:3, :3].T + m[:3, 3]


def cylinders_world(obj) -> list[dict]:
    if obj.selection is None:
        return []
    return align.cylinders_from_selection(obj.world_mesh(), obj.selection)


class AlignDialog(QDialog):
    def __init__(self, doc, moving, parent=None):
        super().__init__(parent)
        self.doc, self.moving = doc, moving
        self.setWindowTitle("Aligner")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"<b>Objet déplacé :</b> {moving.name}  (sa forme n'est pas modifiée, "
                             "seule sa position change)"))
        form = QFormLayout()
        self.target = QComboBox()
        self.others = [o for o in doc.objects if o is not moving]
        for o in self.others:
            self.target.addItem(o.name)
        self.method = QComboBox()
        self.method.addItems(METHODS)
        self.flip = QCheckBox("Inverser le sens des axes (face à face)")
        self.prealign = QCheckBox("Pré-alignement global (objets éloignés ou tournés)")
        self.iterations = QSpinBox()
        self.iterations.setRange(5, 500)
        self.iterations.setValue(60)
        form.addRow("Sur l'objet", self.target)
        form.addRow("Méthode", self.method)
        form.addRow("", self.flip)
        form.addRow("", self.prealign)
        form.addRow("Itérations ICP", self.iterations)
        lay.addLayout(form)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setStyleSheet("color: #8fb3ff;")
        lay.addWidget(self.info)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Aligner")
        bb.button(QDialogButtonBox.Cancel).setText("Annuler")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        self.ok = bb.button(QDialogButtonBox.Ok)
        lay.addWidget(bb)
        self.method.setCurrentText(_last.get("method", METHODS[0]))
        if _last.get("target") in [o.name for o in self.others]:
            self.target.setCurrentText(_last["target"])
        self.flip.setChecked(_last.get("flip", False))
        self.prealign.setChecked(_last.get("prealign", False))
        self.method.currentIndexChanged.connect(self._refresh)
        self.target.currentIndexChanged.connect(self._refresh)
        self._cyl_cache: dict = {}
        self._refresh()

    def target_obj(self):
        i = self.target.currentIndex()
        return self.others[i] if 0 <= i < len(self.others) else None

    def _cyl(self, obj):
        if obj.id not in self._cyl_cache:
            self._cyl_cache[obj.id] = cylinders_world(obj)
        return self._cyl_cache[obj.id]

    def _refresh(self, *_):
        m = self.method.currentIndex()
        self.flip.setVisible(m == 0)
        self.prealign.setVisible(m == 2)
        self.iterations.setEnabled(m == 2)
        tgt = self.target_obj()
        ok = tgt is not None
        if not ok:
            self.info.setText("Il faut un second objet comme cible.")
        elif m == 0:
            a, b = self._cyl(self.moving), self._cyl(tgt)

            def desc(cs):
                return ", ".join(f"{'trou' if c['hole'] else 'cyl.'} Ø{2 * c['radius']:.2f}" for c in cs) or "aucun"
            self.info.setText(
                f"Sélectionnez la paroi des trous / pions sur chaque objet (outil Zone lisse R, clic sur la paroi).\n"
                f"Objet déplacé : {desc(a)}\nCible : {desc(b)}\n"
                "1 trou : axes confondus. 2 trous ou plus : position et rotation complètes "
                "(appariement automatique).")
            ok = bool(a) and bool(b)
        elif m == 1:
            a, b = curve_points_world(self.moving, self.doc), curve_points_world(tgt, self.doc)
            n = min(len(a), len(b))
            self.info.setText(
                "Placez les points dans le même ordre sur chaque objet avec l'outil Courbe (C) : "
                "le 1er point va sur le 1er point, etc.\n"
                f"Objet déplacé : {len(a)} point(s) · cible : {len(b)} point(s) → {n} paire(s). "
                "1 paire : translation · 2 : + direction · 3 ou plus : alignement complet (moindres carrés).")
            ok = n >= 1
        else:
            self.info.setText("Recalage fin des surfaces qui se superposent (même pièce, scan / modèle…). "
                              "Placez-les d'abord à peu près, ou cochez le pré-alignement global.")
        self.ok.setEnabled(ok)

    def _accept(self):
        _last.update(method=self.method.currentText(), target=self.target.currentText(),
                     flip=self.flip.isChecked(), prealign=self.prealign.isChecked())
        self.accept()

    def compute(self):
        """Fonction de calcul (thread) -> (matrice monde, texte de résultat)."""
        m = self.method.currentIndex()
        tgt = self.target_obj()
        if m == 0:
            a, b, flip = self._cyl(self.moving), self._cyl(tgt), self.flip.isChecked()
            return lambda: _holes(a, b, flip)
        if m == 1:
            a, b = curve_points_world(self.moving, self.doc), curve_points_world(tgt, self.doc)
            return lambda: _points(a, b)
        src, dst = self.moving.world_mesh(), tgt.world_mesh()
        pre, it = self.prealign.isChecked(), self.iterations.value()

        def run():
            mat, rms, near = align.global_align(src, dst, it) if pre else align.icp(src, dst, it)
            return mat, f"écart moyen {rms:.4f} mm · {near:.0f} % de la surface en contact"
        return run


def _holes(a, b, flip):
    mat, err, pairs = align.align_cylinders(a, b, flip)
    return mat, f"{len(pairs)} axe(s) appariés · écart des centres {err:.4f} mm"


def _points(a, b):
    mat = align.align_points(a, b)
    n = min(len(a), len(b))
    err = float(np.sqrt(((align.apply(mat, a[:n]) - b[:n]) ** 2).sum(1).mean()))
    return mat, f"{n} paire(s) de points · écart moyen {err:.4f} mm"
