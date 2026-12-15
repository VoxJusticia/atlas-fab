"""Orthoprothèse › Rectification par zones : liste de zones (depuis la sélection de faces ou une courbe fermée),
chacune avec sa valeur en % (radiale, autour de l'axe du membre) ou en mm (selon la normale) et sa largeur de
transition. Aperçu en direct dans la vue (violet clair)."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QTableWidget, QVBoxLayout)

from ..core import rectify as R
from ..fmt import nb
from .icons import icon


class RectifyDialog(QDialog):
    def __init__(self, win, target, preset: dict | None = None):
        super().__init__(win)
        self.win, self.target = win, target
        self.setWindowTitle("Rectification par zones")
        self.setMinimumWidth(560)
        self.mesh = target.world_mesh()
        self.axis = R.main_axis(self.mesh)
        lay = QVBoxLayout(self)
        head = QLabel(f"<b>Objet :</b> {target.name} · {nb(self.mesh.n_faces)} triangles")
        lay.addWidget(head)
        c, a = self.axis
        info = QLabel("Chaque zone est modifiée de sa valeur : <b>%</b> = grossir / rétrécir radialement autour de "
                      "l'axe de la pièce (+3 % = périmètre local +3 %) ; <b>mm</b> = pousser la surface selon sa "
                      "normale (+ vers l'extérieur). La transition adoucit le passage vers le reste. "
                      f"Axe principal : ({a[0]:.2f}, {a[1]:.2f}, {a[2]:.2f}).")
        info.setWordWrap(True)
        info.setStyleSheet("color: #aaa;")
        lay.addWidget(info)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Zone", "Valeur", "Unité", "Transition", "Active"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        lay.addWidget(self.table, 1)
        self.table.itemChanged.connect(lambda item: setattr(self.zones[item.row()], "name", item.text())
                                       if item.column() == 0 and item.row() < len(self.zones) else None)
        row = QHBoxLayout()
        b = QPushButton(icon("select_all"), "Zone = sélection actuelle")
        b.clicked.connect(self.add_from_selection)
        row.addWidget(b)
        self.curve_box = QComboBox()
        for crv in target.curves:
            if crv.closed and len(crv.points) >= 3:
                self.curve_box.addItem(crv.name, crv.id)
        b2 = QPushButton(icon("curve"), "Zone = intérieur de")
        b2.clicked.connect(self.add_from_curve)
        b2.setEnabled(self.curve_box.count() > 0)
        self.curve_box.setEnabled(self.curve_box.count() > 0)
        if self.curve_box.count() == 0:
            self.curve_box.addItem("(aucune courbe fermée)")
        row.addWidget(b2)
        row.addWidget(self.curve_box, 1)
        b3 = QPushButton(icon("delete"), "Retirer")
        b3.clicked.connect(self.remove)
        row.addWidget(b3)
        lay.addLayout(row)
        self.status = QLabel()
        self.status.setStyleSheet("color: #b9b0f0;")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.new_object = QCheckBox("Créer un nouvel objet (garder l'original)")
        lay.addWidget(self.new_object)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Appliquer")
        bb.button(QDialogButtonBox.Cancel).setText("Annuler")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.ok_btn = bb.button(QDialogButtonBox.Ok)
        lay.addWidget(bb)
        self.zones: list[R.Zone] = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.preview)
        self.result_mesh = None
        if preset:
            for z in preset.get("zones", []):
                if len(z["faces"]) == self.mesh.n_faces:
                    self._add(R.Zone(**z))
            self.new_object.setChecked(bool(preset.get("new_object", False)))
        elif target.selection is not None:
            self.add_from_selection()
        self._refresh_ok()

    # ------------------------------------------------------------ zones
    def _add(self, z: R.Zone):
        self.zones.append(z)
        r = self.table.rowCount()
        self.table.insertRow(r)
        from PySide6.QtWidgets import QTableWidgetItem
        it = QTableWidgetItem(z.name)
        self.table.setItem(r, 0, it)
        val = QDoubleSpinBox()
        val.setRange(-100, 100)
        val.setDecimals(2)
        val.setSingleStep(0.5)
        val.setValue(z.value)
        unit = QComboBox()
        unit.addItems(["%", "mm"])
        unit.setCurrentText(z.unit)
        blend = QDoubleSpinBox()
        blend.setRange(0, 500)
        blend.setDecimals(1)
        blend.setSuffix(" mm")
        blend.setValue(z.blend)
        on = QCheckBox()
        on.setChecked(z.enabled)
        self.table.setCellWidget(r, 1, val)
        self.table.setCellWidget(r, 2, unit)
        self.table.setCellWidget(r, 3, blend)
        self.table.setCellWidget(r, 4, on)

        def sync(*_):
            z.value, z.unit, z.blend, z.enabled = val.value(), unit.currentText(), blend.value(), on.isChecked()
            self._timer.start()
        val.valueChanged.connect(sync)
        unit.currentTextChanged.connect(sync)
        blend.valueChanged.connect(sync)
        on.toggled.connect(sync)
        self._refresh_ok()
        self._timer.start()

    def add_from_selection(self):
        sel = self.target.selection
        if sel is None or len(sel) != self.mesh.n_faces or not sel.any():
            self.status.setText("Pas de sélection : sélectionnez des faces (pinceau B, zone lisse R, ou "
                                "Courbes › Choisir zone), puis « Zone = sélection actuelle ».")
            return
        self._add(R.Zone(f"Zone {len(self.zones) + 1} (sélection)", sel.copy(), 3.0, "%", 10.0))

    def add_from_curve(self):
        cid = self.curve_box.currentData()
        crv = next((c for c in self.target.curves if c.id == cid), None)
        if crv is None:
            return
        try:
            faces = R.zone_from_curve(self.mesh, self.win.viewport.curve_data(self.target, crv))
        except Exception as exc:  # noqa: BLE001
            self.status.setText(f"Zone impossible : {exc}")
            return
        self._add(R.Zone(f"Zone {len(self.zones) + 1} ({crv.name})", faces, 3.0, "%", 10.0))

    def remove(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        if not rows and self.zones:
            rows = [len(self.zones) - 1]
        for r in rows:
            self.table.removeRow(r)
            del self.zones[r]
        self._refresh_ok()
        self._timer.start()

    def _refresh_ok(self):
        self.ok_btn.setEnabled(any(z.enabled for z in self.zones))

    # ------------------------------------------------------------ aperçu
    def preview(self):
        vp = self.win.viewport
        if not self.zones:
            vp.clear_op_preview()
            self.status.setText("Ajoutez une zone.")
            self.result_mesh = None
            return
        try:
            out = R.rectify(self.mesh, self.zones, self.axis)
        except Exception as exc:  # noqa: BLE001
            self.status.setText(f"Aperçu impossible : {exc}")
            return
        self.result_mesh = out
        vp.show_op_preview(self.target, [out])
        d = np.linalg.norm(out.vertices - self.mesh.vertices, axis=1)
        vol0, vol1 = abs(self.mesh.volume()), abs(out.volume())
        txt = f"Déplacement max {d.max():.2f} mm"
        if vol0 > 0:
            txt += f" · volume {vol0 / 1000:.1f} → {vol1 / 1000:.1f} cm³ ({(vol1 / vol0 - 1) * 100:+.1f} %)"
        self.status.setText(txt)

    def recipe_zones(self) -> list[dict]:
        return [dict(name=z.name, faces=np.asarray(z.faces, bool).copy(), value=z.value, unit=z.unit, blend=z.blend,
                     enabled=z.enabled) for z in self.zones]
