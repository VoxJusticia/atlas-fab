"""Dialogue « Contrôles de la souris » : préréglages + chaque action caméra réglable."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QVBoxLayout)

from ..viewer import mouse_map as MM

CUSTOM = "Personnalisé"


class MouseDialog(QDialog):
    def __init__(self, current: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Contrôles de la souris")
        self.setMinimumWidth(560)
        m = MM.normalized(current)
        lay = QVBoxLayout(self)

        top = QFormLayout()
        self.preset = QComboBox()
        self.preset.addItems(list(MM.PRESETS) + [CUSTOM])
        top.addRow("Préréglage", self.preset)
        lay.addLayout(top)

        g = QGroupBox("Boutons (le clic gauche reste toujours la sélection / l'outil actif)")
        grid = QGridLayout(g)
        grid.addWidget(QLabel("<b>Action</b>"), 0, 0)
        grid.addWidget(QLabel("<b>Geste 1</b>"), 0, 1)
        grid.addWidget(QLabel("<b>Geste 2</b>"), 0, 2)
        self.combos: dict[str, list[QComboBox]] = {}
        for r, (a, label) in enumerate(MM.ACTIONS, start=1):
            grid.addWidget(QLabel(label), r, 0)
            row = []
            for c in range(2):
                cb = QComboBox()
                for key, txt in MM.GESTURES:
                    cb.addItem(txt, key)
                cb.setCurrentIndex([k for k, _ in MM.GESTURES].index(m[a][c]))
                cb.currentIndexChanged.connect(self._edited)
                grid.addWidget(cb, r, 1 + c)
                row.append(cb)
            self.combos[a] = row
        lay.addWidget(g)

        w = QGroupBox("Molette (zoom)")
        f = QFormLayout(w)
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.2, 5.0)
        self.speed.setSingleStep(0.1)
        self.speed.setValue(float(m["wheel_speed"]))
        self.speed.setSuffix(" ×")
        f.addRow("Vitesse du zoom", self.speed)
        self.invert = QCheckBox("Inverser le sens")
        self.invert.setChecked(bool(m["wheel_invert"]))
        f.addRow("", self.invert)
        self.to_cursor = QCheckBox("Zoomer vers le curseur (sinon vers le centre de la vue)")
        self.to_cursor.setChecked(bool(m["wheel_to_cursor"]))
        f.addRow("", self.to_cursor)
        lay.addWidget(w)

        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet("color: #e0a040")
        lay.addWidget(self.warn)
        help_ = QLabel("« Molette (clic) + clic droit » : maintenir les deux boutons (comme CATIA). "
                       "Un geste avec Maj / Ctrl / Alt non attribué retombe sur le bouton seul.")
        help_.setWordWrap(True)
        help_.setStyleSheet("color: gray")
        lay.addWidget(help_)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self._lock = True
        self.preset.setCurrentText(MM.matching_preset(m) or CUSTOM)
        self._lock = False
        self.preset.currentTextChanged.connect(self._apply_preset)
        self._edited()

    def _apply_preset(self, name):
        if self._lock or name not in MM.PRESETS:
            return
        self._lock = True
        for a, _ in MM.ACTIONS:
            for c, cb in enumerate(self.combos[a]):
                cb.setCurrentIndex([k for k, _ in MM.GESTURES].index(MM.PRESETS[name][a][c]))
        self._lock = False
        self._edited()

    def _edited(self, *_):
        m = self.value()
        if not self._lock:
            self._lock = True
            self.preset.setCurrentText(MM.matching_preset(m) or CUSTOM)
            self._lock = False
        self.warn.setText("<br>".join("⚠ " + c for c in MM.conflicts(m)))

    def value(self) -> dict:
        m = {a: [cb.currentData() for cb in self.combos[a]] for a, _ in MM.ACTIONS}
        m.update(wheel_speed=self.speed.value(), wheel_invert=self.invert.isChecked(),
                 wheel_to_cursor=self.to_cursor.isChecked(), preset=self.preset.currentText())
        return MM.normalized(m)
