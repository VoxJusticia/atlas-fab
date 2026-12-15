"""Fenêtre « Diagnostic du maillage » : contrôles, faces à problème montrées sur la pièce, réparation en un clic."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..core import diagnostics as dg

_ICON = {dg.OK: ("mdi6.check-circle", "#59C27A"), dg.WARN: ("mdi6.alert", "#F2B33D"),
         dg.ERROR: ("mdi6.close-circle", "#EF5350"), dg.INFO: ("mdi6.information", "#8FB3FF")}


def _status_icon(status):
    try:
        import qtawesome as qta
        name, color = _ICON[status]
        return qta.icon(name, color=color)
    except Exception:  # noqa: BLE001
        from PySide6.QtGui import QIcon
        return QIcon()


class DiagnosticDialog(QDialog):
    def __init__(self, app, obj):
        super().__init__(app)
        self.app, self.obj = app, obj
        self.report: dg.Report | None = None
        self.settings = QSettings("Atlas", "Atlas")
        self.setWindowTitle(f"Diagnostic — {obj.name}")
        self.setModal(False)
        self.resize(760, 520)
        lay = QVBoxLayout(self)

        opt = QHBoxLayout()
        opt.addWidget(QLabel("Épaisseur mini"))
        self.tmin = QDoubleSpinBox()
        self.tmin.setRange(0, 1000)
        self.tmin.setDecimals(2)
        self.tmin.setSingleStep(0.1)
        self.tmin.setSuffix(" mm")
        self.tmin.setValue(float(self.settings.value("diag/tmin", 1.0)))
        self.tmin.setToolTip("Parois plus fines que cette valeur signalées (0 = pas de contrôle d'épaisseur).\n"
                             "Repères : FDM ≈ 0,8–1,2 mm · SLA ≈ 0,5 mm · SLS ≈ 0,7–1 mm · silicone : selon moule.")
        opt.addWidget(self.tmin)
        self.method = QComboBox()
        self.method.addItems(dg.THICKNESS_METHODS)
        self.method.setCurrentIndex(int(self.settings.value("diag/method", 0)))
        self.method.setToolTip("Rayon : distance à la paroi d'en face (épaisseur d'une paroi, exacte jusqu'aux bords).\n"
                               "Sphère : plus grosse boule intérieure (plus sévère près des arêtes et des pointes).")
        opt.addWidget(self.method, 1)
        self.inter = QCheckBox("Auto-intersections")
        self.inter.setChecked(self.settings.value("diag/inter", "true") in (True, "true"))
        self.inter.setToolTip("Contrôle plus long sur les très gros maillages.")
        opt.addWidget(self.inter)
        self.run_btn = QPushButton("Analyser")
        self.run_btn.clicked.connect(self.analyse)
        opt.addWidget(self.run_btn)
        lay.addLayout(opt)

        self.summary = QLabel("…")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["", "Contrôle", "Résultat", ""])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setWordWrap(True)
        lay.addWidget(self.table, 1)
        self.log = QLabel("")
        self.log.setWordWrap(True)
        self.log.setStyleSheet("color: #8fb3ff;")
        lay.addWidget(self.log)

        bt = QHBoxLayout()
        self.fix_btn = QPushButton("Tout réparer")
        self.fix_btn.setToolTip("Soude les doublons, supprime les débris et les triangles nuls / non-manifold, "
                                "réoriente les normales, bouche les trous et fusionne les pièces qui se "
                                "chevauchent. La forme ne change pas. Ctrl+Z pour revenir.")
        self.fix_btn.clicked.connect(self.repair)
        self.map_btn = QPushButton("Carte des épaisseurs")
        self.map_btn.setToolTip("Colore la pièce selon l'épaisseur : rouge sous le minimum, jaune → vert → bleu "
                                "au-dessus ; gris = rien en face.")
        self.map_btn.clicked.connect(self.show_map)
        copy = QPushButton("Copier le rapport")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.report.text() if self.report else ""))
        close = QPushButton("Fermer")
        close.clicked.connect(self.close)
        for w in (self.fix_btn, self.map_btn, copy):
            bt.addWidget(w)
        bt.addStretch(1)
        bt.addWidget(close)
        lay.addLayout(bt)
        self.fix_btn.setEnabled(False)
        self.map_btn.setEnabled(False)

    # ------------------------------------------------------------------
    def _busy(self, on: bool):
        for w in (self.run_btn, self.fix_btn, self.map_btn):
            w.setEnabled(not on)

    def analyse(self, then=None):
        if self.obj not in self.app.doc.objects:
            self.close()
            return
        self.settings.setValue("diag/tmin", self.tmin.value())
        self.settings.setValue("diag/method", self.method.currentIndex())
        self.settings.setValue("diag/inter", self.inter.isChecked())
        mesh = self.obj.world_mesh()
        tmin, method, inter = self.tmin.value(), self.method.currentText(), self.inter.isChecked()
        self._busy(True)
        self.summary.setText("Analyse en cours…")

        def done(rep, seconds):
            self._busy(False)
            self.report = rep
            self._fill(rep, seconds)
            if then:
                then()

        def err(msg, tb):
            self._busy(False)
            self.app._error(msg, tb)

        self.app.tasks.run("Diagnostic du maillage…",
                           lambda: dg.diagnose(mesh, tmin, inter, method=method), done, err)

    def _fill(self, rep: dg.Report, seconds: float):
        n = rep.problems()
        head = ("<b style='color:#59C27A'>Aucun problème</b>" if n == 0 else
                f"<b style='color:#F2B33D'>{n} problème(s)</b>")
        self.summary.setText(f"{head} · {rep.summary} · {seconds:.2f} s")
        self.table.setRowCount(len(rep.checks))
        for r, c in enumerate(rep.checks):
            it = QTableWidgetItem()
            it.setIcon(_status_icon(c.status))
            self.table.setItem(r, 0, it)
            self.table.setItem(r, 1, QTableWidgetItem(c.label))
            txt = c.text + (f"\n→ {c.fix}" if c.fix and c.status != dg.OK else "")
            self.table.setItem(r, 2, QTableWidgetItem(txt))
            if c.faces is not None and c.faces.any():
                b = QPushButton("Montrer")
                b.setToolTip("Sélectionne ces triangles sur la pièce (en surbrillance).")
                b.clicked.connect(lambda _=False, m=c.faces: self._show(m))
                self.table.setCellWidget(r, 3, b)
            else:
                self.table.removeCellWidget(r, 3)
        self.table.resizeRowsToContents()
        fixable = any(c.status in (dg.WARN, dg.ERROR) and c.key not in ("thin",) for c in rep.checks)
        self.fix_btn.setEnabled(fixable)
        self.map_btn.setEnabled(rep.thickness is not None)

    def _show(self, mask):
        if self.obj not in self.app.doc.objects or len(mask) != self.obj.mesh.n_faces:
            return
        self.app.viewport.clear_analysis()
        self.app.doc.set_active(self.obj)
        self.app.doc.set_selection(self.obj, np.asarray(mask, bool).copy())
        self.app.statusBar().showMessage(f"{int(mask.sum())} triangle(s) sélectionné(s) "
                                         "(Sélection › Agrandir pour les voir mieux, Supprimer / Extraire possible)")

    def show_map(self):
        rep = self.report
        if rep is None or rep.thickness is None or self.obj not in self.app.doc.objects:
            return
        self.app.show_thickness(self.obj, rep.thickness, self.tmin.value())

    def repair(self):
        mesh = self.obj.world_mesh()
        before = self.report.problems() if self.report else 0
        self._busy(True)

        def done(res, seconds):
            out, log = res
            self.app.doc.apply_result(self.obj, out, "réparé", False)
            self.log.setText(f"Réparé en {seconds:.2f} s : " + " · ".join(log) + " (Ctrl+Z pour revenir)")
            self.analyse(then=lambda: self.log.setText(
                self.log.text() + f" · problèmes : {before} → {self.report.problems()}"))

        def err(msg, tb):
            self._busy(False)
            self.app._error(msg, tb)

        self.app.tasks.run("Réparation…", lambda: dg.repair_all(mesh), done, err)

    def showEvent(self, ev):
        super().showEvent(ev)
        if self.report is None:
            self.analyse()


__all__ = ["DiagnosticDialog", "Qt"]
