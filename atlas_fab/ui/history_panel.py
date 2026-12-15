"""Panneau « Historique » : toutes les étapes d'annulation, nommées ; un clic ramène le projet à cette étape
(les étapes suivantes restent rétablissables, en gris, tant qu'on ne fait pas de nouvelle modification)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from .icons import icon


class HistoryPanel(QWidget):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.win = parent
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.list = QListWidget()
        self.list.itemClicked.connect(self._clicked)
        self.list.itemDoubleClicked.connect(self._double)
        lay.addWidget(self.list, 1)
        h = QLabel("Clic sur une étape : revenir à cet état. Les étapes en gris sont rétablissables (Ctrl+Y) "
                   "jusqu'à la prochaine modification. <b>Double-clic</b> sur une opération réglable (icône "
                   "crayon) : la refaire avec d'autres réglages, les étapes suivantes sont recalculées.")
        h.setWordWrap(True)
        h.setStyleSheet("color: #aaa;")
        lay.addWidget(h)
        doc.historyChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        done, todo = self.doc.history()
        self.list.clear()
        recs = [self.doc.step_recipe(i) for i in range(len(done))] + self.doc.redo_recipes()
        rows = [("Début", 0)] + [(t, i + 1) for i, t in enumerate(done)] + \
               [(t, len(done) + i + 1) for i, t in enumerate(todo)]
        from . import theme
        cur_bg = "#d4cff2" if theme.current == "light" else "#3d3670"
        for text, n in rows:
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, n)
            replayable = n > 0 and n - 1 < len(recs) and recs[n - 1] is not None
            if replayable:
                it.setIcon(icon("modify"))
                it.setToolTip("Double-clic : refaire cette opération avec d'autres réglages")
            if n == len(done):
                if not replayable:
                    it.setIcon(icon("history"))
                f = QFont()
                f.setBold(True)
                it.setFont(f)
                it.setBackground(QBrush(QColor(cur_bg)))
            elif n > len(done):
                it.setForeground(QBrush(QColor("#77777f")))
            self.list.addItem(it)
        self.list.scrollToItem(self.list.item(len(done)))

    def _clicked(self, it):
        self.doc.goto(it.data(Qt.UserRole))

    def _double(self, it):
        n = it.data(Qt.UserRole)
        if n <= 0 or self.win is None:
            return
        self.doc.goto(n)
        self.win.replay_step(n - 1)
