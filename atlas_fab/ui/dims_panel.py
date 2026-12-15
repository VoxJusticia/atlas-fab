"""Onglet « Cotes » : les mesures gardées (outil Mesurer › Garder la cote), leur affichage dans la vue,
renommer, supprimer, copier ou exporter en CSV."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ..core import dims as D
from .icons import icon


class DimsPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        top = QHBoxLayout()
        self.show_btn = QToolButton()
        self.show_btn.setDefaultAction(win.a["dims"])
        self.show_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        top.addWidget(self.show_btn)
        top.addStretch(1)
        lay.addLayout(top)
        self.hint = QLabel("Aucune cote. Outil Mesurer (M) : mesurez, puis « Garder la cote ».")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: #aaa;")
        lay.addWidget(self.hint)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Cote", "Valeur", "Objet", "Type"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        for text, ico, fn in (("Supprimer", "delete", self.delete), ("Copier", "duplicate", self.copy),
                              ("CSV…", "export_stl", self.export_csv)):
            b = QPushButton(icon(ico), text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lay.addLayout(row)
        self._rows = []
        self._busy = False
        self.table.itemChanged.connect(self._edited)
        for sig in (win.doc.objectAdded, win.doc.objectRemoved, win.doc.objectChanged):
            sig.connect(lambda *_: self.refresh())
        self.refresh()

    def refresh(self):
        self._busy = True
        self._rows = [(o, d) for o in self.win.doc.objects for d in o.dims]
        self.table.setRowCount(len(self._rows))
        for i, (o, d) in enumerate(self._rows):
            w = D.world(d, o)
            it = QTableWidgetItem(d["name"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
            it.setCheckState(Qt.Checked if d.get("visible", True) else Qt.Unchecked)
            it.setToolTip("Case : affichée dans la vue (si « Afficher les cotes » est actif) · double-clic : "
                          "renommer")
            self.table.setItem(i, 0, it)
            for j, text in enumerate((w["label"], o.name, D.KIND_NAMES.get(d["kind"], d["kind"])), start=1):
                cell = QTableWidgetItem(text)
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                cell.setToolTip(w.get("detail", ""))
                self.table.setItem(i, j, cell)
        self.hint.setVisible(not self._rows)
        self._busy = False

    def _edited(self, item):
        if self._busy or item.column() != 0 or item.row() >= len(self._rows):
            return
        o, d = self._rows[item.row()]
        d["name"] = item.text().strip() or d["name"]
        d["visible"] = item.checkState() == Qt.Checked
        self.win.doc.set_modified(True)
        self.win.viewport.draw_dims()

    def _selected(self):
        return sorted({i.row() for i in self.table.selectedItems()})

    def delete(self):
        rows = self._selected()
        for r in reversed(rows):
            o, d = self._rows[r]
            if d in o.dims:
                o.dims.remove(d)
        if rows:
            self.win.doc.set_modified(True)
            self.refresh()
            self.win.viewport.draw_dims()

    def copy(self):
        QApplication.clipboard().setText(D.to_csv(self.win.doc.objects).replace(";", "\t"))
        self.win.statusBar().showMessage("Cotes copiées (collables dans un tableur)", 5000)

    def export_csv(self):
        start = str(Path(self.win.settings.value("last_dir", str(Path.home()))) / "cotes.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Exporter les cotes", start, "CSV (*.csv)")
        if path:
            Path(path).write_text(D.to_csv(self.win.doc.objects), encoding="utf-8-sig")
            self.win.statusBar().showMessage(f"Cotes exportées : {path}", 10000)
