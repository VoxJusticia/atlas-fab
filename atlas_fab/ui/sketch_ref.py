"""Esquisse : outils « pièce de référence » (contour d'un objet comme géométrie exacte, décalage,
formes posées sur le contour, répartition de trous le long d'un contour)."""
from __future__ import annotations

import numpy as np
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGroupBox, QLabel, QMessageBox, QPushButton, QSpinBox, QVBoxLayout)

SOURCES = ["Section par le plan de l'esquisse", "Silhouette projetée sur le plan"]


def _spin(v, lo=-1e5, hi=1e5, dec=3, suffix=" mm"):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setValue(v)
    s.setSuffix(suffix)
    return s


def _dialog(parent, title, rows, note=""):
    d = QDialog(parent)
    d.setWindowTitle(title)
    f = QFormLayout(d)
    if note:
        lab = QLabel(note)
        lab.setWordWrap(True)
        lab.setStyleSheet("color: gray")
        f.addRow(lab)
    for label, w in rows:
        f.addRow(label, w)
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(d.accept)
    bb.rejected.connect(d.reject)
    f.addRow(bb)
    return d.exec() == QDialog.Accepted


def object_contours(obj_mesh, plane, source: str):
    from ..core.sketch import projection_on_plane, section_on_plane
    if source == SOURCES[1]:
        return projection_on_plane(obj_mesh, plane)
    polys = section_on_plane(obj_mesh, plane)
    if not polys:      # plan posé sur une face : section juste à l'intérieur
        import copy
        pl = copy.copy(plane)
        pl.origin = plane.origin - plane.n * 1e-3
        polys = section_on_plane(obj_mesh, pl)
    return polys


def _largest(polys):
    from ..core.cad import _area
    return max(polys, key=lambda q: abs(_area(q)))


class RefTools(QGroupBox):
    """Groupe de boutons ajouté à gauche de l'éditeur d'esquisse."""

    def __init__(self, editor, win):
        super().__init__("Pièce de référence")
        self.ed, self.win = editor, win
        lay = QVBoxLayout(self)
        lay.setSpacing(2)
        for text, slot, tip in [
            ("Projeter les arêtes d'une pièce…", self.project_edges,
             "Arêtes exactes d'une pièce CAO / STEP projetées sur le plan (violet, fixes, cotables) : "
             "s'y accrocher, coter depuis, les utiliser comme référence."),
            ("Contour d'un objet…", self.add_contour,
             "Section ou silhouette d'un objet de la scène, comme géométrie exacte (fixe), décalable."),
            ("Décaler le contour…", self.offset_contour, "Change le décalage du contour sélectionné (+ = dehors)."),
            ("Repère sur le contour…", self.contour_frame,
             "Point du contour dans une direction (angle depuis l'origine) + sa normale, fixes."),
            ("Rectangle posé sur le contour…", self.radial_rect,
             "Rectangle perpendiculaire au contour (ergot, bossage…), entièrement coté."),
            ("Répartir des cercles le long…", self.pattern,
             "Trous régulièrement espacés le long du contour sélectionné (pas ou nombre)."),
        ]:
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            lay.addWidget(b)

    # ------------------------------------------------------------ utilitaires
    @property
    def model(self):
        return self.ed.sketch.model

    def _selected_contour(self, required=True):
        m = self.model
        cs = [m.ent(i) for i in self.ed.canvas.sel_ents]
        cs = [e for e in cs if e is not None and e["type"] == "contour"]
        if cs:
            return cs[0]
        allc = [e for e in m.ents if e["type"] == "contour"]
        if len(allc) == 1:
            return allc[0]
        if required:
            QMessageBox.information(self, "Esquisse", "Sélectionnez d'abord un contour (clic sur le contour), "
                                    "ou créez-en un avec « Contour d'un objet… ».")
        return None

    def _commit(self, fn):
        before = self.model.copy()
        self.ed.push_undo()
        try:
            fn()
        except ValueError as e:
            self.ed.sketch.model = before
            self.ed.canvas.model = before
            self.ed.undo_stack.pop()
            QMessageBox.warning(self, "Esquisse", str(e))
            return
        self.ed.after_edit(solve=True)
        self.ed.canvas.update()

    # ------------------------------------------------------------ actions
    def add_contour(self):
        objs = [o for o in self.win.doc.objects] if self.win is not None else []
        if not objs:
            QMessageBox.information(self, "Esquisse", "Aucun objet dans la scène.")
            return
        cb = QComboBox()
        for o in objs:
            cb.addItem(o.name, o.id)
        act = self.win.doc.active
        if act is not None:
            cb.setCurrentIndex([o.id for o in objs].index(act.id))
        src = QComboBox()
        src.addItems(SOURCES)
        off = _spin(0.0)
        constr = QCheckBox("Construction (référence, hors profil)")
        allp = QCheckBox("Tous les contours (sinon le plus grand)")
        if not _dialog(self, "Contour d'un objet", [("Objet", cb), ("Contour", src), ("Décalage", off),
                                                     ("", constr), ("", allp)],
                       "Le contour est copié tel quel (exact) : il ne bouge pas, mais il sert de profil, "
                       "de référence pour les autres tracés et se décale (+ = vers l'extérieur)."):
            return
        obj = self.win.doc.get(cb.currentData())
        polys = object_contours(obj.world_mesh(), self.ed.sketch.plane, src.currentText())
        if not polys:
            QMessageBox.warning(self, "Esquisse", "Cet objet ne coupe pas / ne se projette pas sur ce plan.")
            return
        polys = polys if allp.isChecked() else [_largest(polys)]

        def go():
            for q in polys:
                self.model.add_contour(q, off.value(), constr.isChecked(),
                                       f"{obj.name} · {'section' if src.currentIndex() == 0 else 'silhouette'}")
        self._commit(go)
        self.ed.canvas.fit()

    def project_edges(self):
        from ..core import cadsolid as CS
        from ..core.sketch_ops import project_shape
        objs = [o for o in self.win.doc.objects if o.source_brep is not None] if self.win is not None else []
        if not objs:
            QMessageBox.information(self, "Esquisse", "Aucune pièce CAO ni STEP dans la scène. Pour un maillage "
                                    "(scan, STL), utilisez « Contour d'un objet… ».")
            return
        cb = QComboBox()
        for o in objs:
            cb.addItem(o.name, o.id)
        act = self.win.doc.active
        if act in objs:
            cb.setCurrentIndex(objs.index(act))
        only = QCheckBox("Seulement les arêtes posées sur le plan de l'esquisse")
        if not _dialog(self, "Projeter les arêtes", [("Pièce", cb), ("", only)],
                       "Les arêtes sont copiées exactement (droites, cercles, arcs) en géométrie de référence : "
                       "elles ne bougent pas et ne forment pas de profil, mais on peut s'y accrocher et coter."):
            return
        obj = self.win.doc.get(cb.currentData())
        shape = CS.transform(obj.source_brep, obj.matrix() if obj.has_transform() else None)
        n = [0]

        def go():
            n[0] = project_shape(self.model, shape, self.ed.sketch.plane, only.isChecked())
            if not n[0]:
                raise ValueError("Aucune arête à projeter sur ce plan.")
        self._commit(go)
        self.ed.canvas.fit()

    def offset_contour(self):
        e = self._selected_contour()
        if e is None:
            return
        off = _spin(float(e.get("offset", 0.0)))
        if not _dialog(self, "Décaler le contour", [("Décalage", off)], "+ = vers l'extérieur, − = vers "
                       "l'intérieur ; coins arrondis (décalage 2D exact)."):
            return
        self._commit(lambda: e.update(offset=off.value()))

    def contour_frame(self):
        e = self._selected_contour()
        if e is None:
            return
        ang, sm = _spin(0.0, -360, 360, 3, " °"), _spin(8.0, 0.1, 1000)
        if not _dialog(self, "Repère sur le contour", [("Angle depuis l'axe X", ang),
                                                       ("Normale moyennée sur", sm)],
                       "Rayon issu de l'origine de l'esquisse : son point de sortie du contour et la normale "
                       "extérieure (moyenne des segments proches) deviennent un repère fixe."):
            return
        self._commit(lambda: self.model.add_contour_frame(e["id"], ang.value(), sm.value()))

    def radial_rect(self):
        e = self._selected_contour()
        if e is None:
            return
        ang = _spin(0.0, -360, 360, 3, " °")
        w, out, inw, sm = _spin(20.0, 0.01), _spin(4.5, 0.0), _spin(3.0, 0.0), _spin(8.0, 0.1, 1000)
        if not _dialog(self, "Rectangle posé sur le contour",
                       [("Angle depuis l'axe X", ang), ("Largeur (le long du contour)", w),
                        ("Saillie vers l'extérieur", out), ("Rentre dans la pièce de", inw),
                        ("Normale moyennée sur", sm)],
                       "Ex. ergot : rectangle centré sur le point du contour visé par l'angle, perpendiculaire "
                       "à la normale. Toutes les cotes restent modifiables (double-clic)."):
            return
        self._commit(lambda: self.model.add_radial_rect(e["id"], ang.value(), w.value(), out.value(), inw.value(),
                                                        sm.value(), self.ed.constr.isChecked()))

    def pattern(self):
        e = self._selected_contour()
        if e is None:
            return
        d = _spin(5.0, 0.01)
        mode = QComboBox()
        mode.addItems(["Pas entre trous", "Nombre de trous"])
        pitch, count = _spin(25.0, 0.1), QSpinBox()
        count.setRange(1, 1000)
        count.setValue(12)
        lim = QCheckBox("Seulement dans le rectangle :")
        b0, b1 = self.model.bounds()
        u0, v0, u1, v1 = (_spin(float(b0[0])), _spin(float(b0[1])), _spin(float(b1[0])), _spin(float(b1[1])))
        if not _dialog(self, "Répartir des cercles le long du contour",
                       [("Diamètre", d), ("Répartition", mode), ("Pas", pitch), ("Nombre", count), ("", lim),
                        ("X min", u0), ("Y min", v0), ("X max", u1), ("Y max", v1)],
                       "Les cercles sont posés régulièrement sur la partie utile du contour (dans le rectangle "
                       "si coché), au milieu de chaque tronçon. Centres fixes, diamètre coté."):
            return
        rect = (u0.value(), v0.value(), u1.value(), v1.value()) if lim.isChecked() else None
        self._commit(lambda: self.model.pattern_on_contour(
            e["id"], d.value(), pitch.value() if mode.currentIndex() == 0 else None,
            count.value() if mode.currentIndex() == 1 else None, rect, self.ed.constr.isChecked()))
