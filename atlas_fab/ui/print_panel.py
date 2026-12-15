"""Impression › Préparer l'impression : orientation automatique (aperçu de chaque proposition), surplombs
colorés, contrôle de la taille du plateau, volume et masse de matière ; raccourcis vers Creuser, Épaisseur,
Diagnostic et export 3MF."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)

from ..core import printprep as pp
from ..fmt import nb
from .icons import icon

MATERIALS = {"PLA": 1.24, "PETG": 1.27, "ABS / ASA": 1.05, "Résine standard": 1.15, "Nylon PA12": 1.01,
             "TPU": 1.21}
OVERHANG_COLORS = [(0.62, 0.62, 0.66), (1.0, 0.72, 0.25), (0.88, 0.18, 0.18), (0.47, 0.41, 0.82)]
OVERHANG_NAMES = ["sans support", "surplomb limite", "à supporter", "posé sur le plateau"]


class PrintPrepDialog(QDialog):
    def __init__(self, win, obj):
        super().__init__(win)
        self.win, self.obj = win, obj
        s = win.settings
        self.setWindowTitle(f"Préparer l'impression · {obj.name}")
        self.setMinimumWidth(430)
        lay = QVBoxLayout(self)

        g = QGroupBox("Imprimante")
        f = QFormLayout(g)
        self.bed = []
        row = QHBoxLayout()
        for i, (k, d) in enumerate((("x", 256), ("y", 256), ("z", 256))):
            sp = QDoubleSpinBox()
            sp.setRange(10, 5000)
            sp.setDecimals(0)
            sp.setSuffix(" mm")
            sp.setValue(float(s.value(f"print/bed_{k}", d)))
            sp.valueChanged.connect(self._info)
            self.bed.append(sp)
            row.addWidget(sp)
        f.addRow("Volume d'impression X / Y / Z", row)
        self.angle = QDoubleSpinBox()
        self.angle.setRange(10, 80)
        self.angle.setSuffix(" °")
        self.angle.setValue(float(s.value("print/angle", 45)))
        self.angle.setToolTip("Au-delà de cet angle depuis la verticale, une face qui regarde vers le bas a "
                              "besoin de support (45° : valeur courante en dépôt de fil).")
        self.angle.valueChanged.connect(self._angle_changed)
        f.addRow("Angle de surplomb", self.angle)
        self.material = QComboBox()
        self.material.addItems(list(MATERIALS))
        self.material.setCurrentText(str(s.value("print/material", "PLA")))
        self.material.currentTextChanged.connect(self._info)
        f.addRow("Matière", self.material)
        lay.addWidget(g)

        self.show_over = QCheckBox("Colorer les surplombs (rouge : à supporter, orange : limite)")
        self.show_over.toggled.connect(self._overhangs)
        lay.addWidget(self.show_over)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.info)

        g = QGroupBox("Orientation")
        v = QVBoxLayout(g)
        b = QPushButton(icon("print_prep"), "Proposer les meilleures orientations")
        b.clicked.connect(self._propose)
        v.addWidget(b)
        self.list = QListWidget()
        self.list.setMinimumHeight(120)
        self.list.currentRowChanged.connect(self._preview)
        v.addWidget(self.list)
        self.apply_btn = QPushButton("Appliquer l'orientation choisie")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self._apply)
        v.addWidget(self.apply_btn)
        lay.addWidget(g)

        row = QHBoxLayout()
        for text, key in (("Creuser…", "print_hollow"), ("Épaisseur…", "an_thick"), ("Diagnostic", "an_diag"),
                          ("Exporter 3MF…", "export_mesh"), ("Trancheur", "slicer")):
            b = QPushButton(win.a[key].icon(), text)
            b.setToolTip(win.a[key].toolTip())
            b.clicked.connect(lambda _=False, k=key: (self._clear_preview(), self.win.a[k].trigger()))
            row.addWidget(b)
        lay.addLayout(row)
        self._orients = []
        win.doc.objectChanged.connect(self._obj_changed)
        self._info()

    # ------------------------------------------------------------ infos
    def _mesh(self):
        return self.obj.world_mesh()

    def _info(self, *_):
        m = self._mesh()
        lo, hi = m.bounds()
        size = hi - lo
        bed = [sp.value() for sp in self.bed]
        fits = all(size[i] <= bed[i] for i in range(3))
        fits_rot = size[0] <= bed[1] and size[1] <= bed[0] and size[2] <= bed[2]
        codes = pp.overhang_codes(m, self.angle.value())
        area, _ = pp._areas_normals(m)
        sup = float(area[codes == 2].sum())
        vol = abs(m.volume()) / 1000
        dens = MATERIALS[self.material.currentText()]
        on_bed = float(area[codes == 3].sum())
        fit_txt = ("<span style='color:#8fd18f'>● tient sur le plateau</span>" if fits else
                   "<span style='color:#ffcf6b'>● tient en le tournant de 90° sur le plateau</span>" if fits_rot else
                   "<span style='color:#ff9a6b'>● trop grande pour le plateau</span>")
        warn = "" if lo[2] >= -1e-6 and abs(lo[2]) < 0.01 else \
            "<br><span style='color:#ffcf6b'>La pièce n'est pas posée sur Z = 0 (Accueil › Poser Z=0).</span>"
        self.info.setText(
            f"<b>{size[0]:.1f} × {size[1]:.1f} × {size[2]:.1f} mm</b> · {fit_txt}<br>"
            f"Volume {vol:.2f} cm³ · ≈ {vol * dens:.1f} g de {self.material.currentText()} (pièce pleine)<br>"
            f"Surface à supporter : {nb(sup)} mm² · posée sur le plateau : {nb(on_bed)} mm²" + warn)

    def _angle_changed(self, *_):
        self._info()
        if self.show_over.isChecked():
            self._overhangs(True)
        self._orients = []
        self.list.clear()

    def _overhangs(self, on: bool):
        vp = self.win.viewport
        if on:
            vp.show_category_map(self.obj, pp.overhang_codes(self._mesh(), self.angle.value()),
                                 OVERHANG_COLORS, OVERHANG_NAMES, "Surplombs")
        else:
            vp.clear_analysis()

    def _obj_changed(self, obj, geometry):
        if obj is self.obj and geometry and self.isVisible():
            self._info()
            if self.show_over.isChecked():
                self._overhangs(True)

    # ------------------------------------------------------------ orientation
    def _propose(self):
        m = self._mesh()
        angle = self.angle.value()

        def done(res, seconds):
            self._orients = res
            self.list.clear()
            for i, o in enumerate(res):
                deg = float(np.degrees(np.arccos(np.clip(-o.down[2], -1, 1))))
                turn = "orientation actuelle" if deg < 0.5 else f"tourner de {deg:.0f}°"
                txt = (f"{i + 1}. {turn} · support {nb(o.support_area)} mm² · hauteur {o.height:.1f} mm · "
                       f"posé {nb(o.contact)} mm²")
                it = QListWidgetItem(txt)
                if i == 0:
                    it.setText(txt + "  ← conseillée")
                self.list.addItem(it)
            self.list.setCurrentRow(0)

        self.win.tasks.run("Recherche des orientations…", lambda: pp.orientations(m, angle), done,
                           self.win._error)

    def _preview(self, row: int):
        if not (0 <= row < len(self._orients)):
            self.apply_btn.setEnabled(False)
            return
        self.apply_btn.setEnabled(True)
        mesh = pp.oriented(self._mesh(), self._orients[row])
        self._preview_mesh = mesh
        self.win.viewport.show_op_preview(self.obj, [mesh])

    def _clear_preview(self):
        self.win.viewport.clear_op_preview()

    def _apply(self):
        mesh = getattr(self, "_preview_mesh", None)
        if mesh is None:
            return
        self._clear_preview()
        self.win.doc.apply_result(self.obj, mesh, "orienté", False)
        self._orients = []
        self.list.clear()
        self.apply_btn.setEnabled(False)
        self.win.viewport.fit_all()

    def closeEvent(self, e):
        s = self.win.settings
        for k, sp in zip("xyz", self.bed):
            s.setValue(f"print/bed_{k}", sp.value())
        s.setValue("print/angle", self.angle.value())
        s.setValue("print/material", self.material.currentText())
        self._clear_preview()
        if self.show_over.isChecked():
            self.win.viewport.clear_analysis()
        try:
            self.win.doc.objectChanged.disconnect(self._obj_changed)
        except (RuntimeError, TypeError):
            pass
        super().closeEvent(e)

    def reject(self):
        self.close()
