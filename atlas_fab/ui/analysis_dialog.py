"""Analyse par sections : paramètres, tableau des résultats, copie / export CSV."""
from __future__ import annotations

import csv

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

_last: dict = {}


def _spin(lo, hi, val, step, dec=2, suffix=" mm"):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    return s


class SectionSetupDialog(QDialog):
    """Choix de l'axe, de l'intervalle et du pas ; l'objet actif + un second objet facultatif."""

    def __init__(self, doc, active, bounds_of, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Analyse par sections")
        self.doc, self.active, self.bounds_of = doc, active, bounds_of
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.other = QComboBox()
        self.other.addItem("(aucun)")
        self.others = [o for o in doc.objects if o is not active]
        for o in self.others:
            self.other.addItem(o.name)
        self.axis = QComboBox()
        self.axis.addItems(["X", "Y", "Z"])
        self.start = _spin(-1e6, 1e6, 0, 1)
        self.end = _spin(-1e6, 1e6, 0, 1)
        self.step = _spin(0.01, 1e5, 5, 1)
        self.show3d = QCheckBox("Afficher les contours dans la vue 3D")
        self.show3d.setChecked(True)
        form.addRow("Objet analysé", QLabel(active.name))
        form.addRow("Comparer avec", self.other)
        form.addRow("Axe", self.axis)
        form.addRow("De", self.start)
        form.addRow("À", self.end)
        form.addRow("Pas", self.step)
        form.addRow("", self.show3d)
        lay.addLayout(form)
        self.count = QLabel()
        self.count.setStyleSheet("color: #8fb3ff;")
        lay.addWidget(self.count)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Analyser")
        bb.button(QDialogButtonBox.Cancel).setText("Annuler")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.axis.setCurrentIndex(_last.get("axis", 2))
        self.step.setValue(_last.get("step", 5.0))
        if _last.get("other") in [o.name for o in self.others]:
            self.other.setCurrentText(_last["other"])
        self.axis.currentIndexChanged.connect(self._auto_range)
        self.other.currentIndexChanged.connect(self._auto_range)
        for w in (self.start, self.end, self.step):
            w.valueChanged.connect(self._update_count)
        self._auto_range()

    def objects(self):
        i = self.other.currentIndex() - 1
        return [self.active] + ([self.others[i]] if i >= 0 else [])

    def _auto_range(self, *_):
        a = self.axis.currentIndex()
        lo, hi = self.bounds_of(self.objects())
        span = hi[a] - lo[a]
        # légèrement à l'intérieur : une coupe exactement sur une face plane est ambiguë
        self.start.setValue(lo[a] + span * 0.005)
        self.end.setValue(hi[a] - span * 0.005)
        if "step" not in _last:
            self.step.setValue(max(round(span / 20, 2), 0.01))
        self._update_count()

    def positions(self):
        import numpy as np
        a, b, s = self.start.value(), self.end.value(), self.step.value()
        if b < a:
            a, b = b, a
        n = int(np.floor((b - a) / s + 1e-9)) + 1
        return a + np.arange(min(n, 5000)) * s

    def _update_count(self, *_):
        self.count.setText(f"{len(self.positions())} sections")

    def _accept(self):
        _last.update(axis=self.axis.currentIndex(), step=self.step.value(), other=self.other.currentText())
        self.accept()


class SectionResultDialog(QDialog):
    def __init__(self, title: str, head: list[str], rows: list[list], parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 520)
        self.head, self.rows = head, rows
        lay = QVBoxLayout(self)
        t = QTableWidget(len(rows), len(head))
        t.setHorizontalHeaderLabels(head)
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                it = QTableWidgetItem(f"{v:.3f}" if isinstance(v, float) else str(v))
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                t.setItem(i, j, it)
        t.resizeColumnsToContents()
        t.verticalHeader().setVisible(False)
        lay.addWidget(t)
        areas = [r[1] for r in rows if isinstance(r[1], float)]
        if areas:
            k = max(range(len(rows)), key=lambda i: rows[i][1])
            lay.addWidget(QLabel(f"Aire max {max(areas):.2f} mm² à {rows[k][0]:.2f} mm · aire min "
                                 f"{min(areas):.2f} mm²"))
        h = QHBoxLayout()
        cp = QPushButton("Copier (tableur)")
        cp.clicked.connect(self._copy)
        ex = QPushButton("Exporter CSV…")
        ex.clicked.connect(self._export)
        h.addWidget(cp)
        h.addWidget(ex)
        h.addStretch(1)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        h.addWidget(close)
        lay.addLayout(h)

    def _lines(self):
        yield self.head
        for r in self.rows:
            yield [f"{v:.4f}".replace(".", ",") if isinstance(v, float) else str(v) for v in r]

    def _copy(self):
        QApplication.clipboard().setText("\n".join("\t".join(r) for r in self._lines()))

    def _export(self):
        p, _ = QFileDialog.getSaveFileName(self, "Exporter l'analyse", "sections.csv", "CSV (*.csv)")
        if p:
            with open(p, "w", newline="", encoding="utf-8-sig") as f:
                csv.writer(f, delimiter=";").writerows(self._lines())
