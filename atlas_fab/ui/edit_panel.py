"""Panneau « Édition du maillage » : type d'élément, sélection, transformations, extrusion, etc."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

from .icons import icon
from ..fmt import nb

MODES = [("vertex", "Sommets", "ed_vertex"), ("edge", "Arêtes", "ed_edge"), ("face", "Faces", "ed_face")]


def spin(lo, hi, val, step=1.0, suffix=" mm", dec=3):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    return s


class ValuesDialog(QDialog):
    """Petit dialogue de saisie : liste de (clé, libellé, widget)."""

    def __init__(self, title, rows, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        f = QFormLayout(self)
        self.w = {}
        for key, label, w in rows:
            self.w[key] = w
            f.addRow(label, w)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Appliquer")
        bb.button(QDialogButtonBox.Cancel).setText("Annuler")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def value(self, key):
        w = self.w[key]
        if isinstance(w, QComboBox):
            return w.currentText()
        if isinstance(w, QCheckBox):
            return w.isChecked()
        return w.value()


class EditPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        vp = win.viewport
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)

        h = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        for key, label, ico in MODES:
            b = QToolButton()
            b.setText(label)
            b.setIcon(icon(ico))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setCheckable(True)
            b.setProperty("mode", key)
            b.setChecked(key == vp.edit_mode)
            self.mode_group.addButton(b)
            h.addWidget(b)
        self.mode_group.buttonClicked.connect(lambda b: vp.set_edit_mode(b.property("mode")))
        lay.addLayout(h)
        self.count = QLabel()
        self.count.setStyleSheet("color: #8fb3ff;")
        lay.addWidget(self.count)

        g = QGroupBox("Sélection")
        gl = QGridLayout(g)
        for i, (text, act, ico) in enumerate([("Tout", "all", "select_all"), ("Rien", "none", "select_none"),
                                              ("Inverser", "invert", "select_invert"), ("Agrandir", "grow", "grow"),
                                              ("Pièce liée", "linked", "linked")]):
            b = QPushButton(icon(ico), text)
            b.clicked.connect(lambda _=False, a=act: win.edit_select(a))
            gl.addWidget(b, i // 3, i % 3)
        lay.addWidget(g)

        g = QGroupBox("Influence douce")
        gf = QHBoxLayout(g)
        self.soft = QCheckBox("Activer")
        self.radius = spin(0.01, 1e5, 10.0, 1.0)
        self.radius.setToolTip("Les sommets voisins, jusqu'à cette distance, suivent le mouvement en s'atténuant")
        gf.addWidget(self.soft)
        gf.addWidget(self.radius, 1)
        self.soft.toggled.connect(self._radius_changed)
        self.radius.valueChanged.connect(self._radius_changed)
        lay.addWidget(g)

        g = QGroupBox("Modifier")
        gl = QGridLayout(g)
        self.need = QLabel("Sélectionnez d'abord des sommets, arêtes ou faces dans la vue 3D "
                           "(clic, Maj+clic ou rectangle) : les boutons s'activent.")
        self.need.setWordWrap(True)
        self.need.setStyleSheet("color: #ffcf5a;")
        gl.addWidget(self.need, 0, 0, 1, 2)
        self.act_btns = []
        acts = [("Déplacer (G)", "grab", "grab"), ("Extruder (E)", "extrude", "extrude"),
                ("Déplacer de…", "move", "move_by"), ("Le long de la normale…", "normal", "along_normal"),
                ("Échelle…", "scale", "scale"), ("Rotation…", "rotate", "rotate"),
                ("Subdiviser", "subdivide", "subdivide"), ("Fusionner", "merge", "merge"),
                ("Créer une face (F)", "fill", "fill_holes"), ("Pont", "bridge", "bridge"),
                ("Supprimer (Suppr)", "delete", "delete")]
        for i, (text, act, ico) in enumerate(acts):
            b = QPushButton(icon(ico), text)
            b.setProperty("atlas_short", {"normal": "Normale…", "move": "Déplacer…", "grab": "Déplacer",
                                          "extrude": "Extruder"}.get(act))
            b.clicked.connect(lambda _=False, a=act: win.edit_action(a))
            gl.addWidget(b, 1 + i // 2, i % 2)
            self.act_btns.append(b)
        lay.addWidget(g)
        add_v = QPushButton(icon("add_vertex"), "Ajouter un sommet (clic sur la pièce)")
        add_v.clicked.connect(lambda: win.edit_action("addvert"))
        lay.addWidget(add_v)

        hint = QLabel("<b>Clic</b> : sélectionner · <b>Ctrl</b> ou <b>Maj</b> + clic : ajouter (re-clic : retirer) · <b>Alt</b> : retirer · "
                      "<b>glisser</b> : rectangle (éléments visibles) · <b>clic droit</b> : déplacer la vue · <b>molette + clic droit</b> : tourner.<br>"
                      "<b>G</b> puis souris : déplacer · <b>X / Y / Z</b> : axe · <b>N</b> : normale · "
                      "<b>chiffres</b> : valeur exacte · <b>clic / Entrée</b> : valider · <b>Échap</b> : annuler.<br>"
                      "<b>E</b> : extruder les faces (glisser pour la hauteur) · <b>F</b> : créer une face sur les "
                      "sommets choisis · <b>Pont</b> : relie deux bords choisis (arêtes).")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #aaa;")
        lay.addWidget(hint)
        lay.addStretch(1)
        vp.editChangedCallbacks.append(self.refresh)
        self.refresh()

    def _radius_changed(self, *_):
        self.win.viewport.edit_radius = self.radius.value() if self.soft.isChecked() else 0.0

    def refresh(self):
        vp = self.win.viewport
        for b in self.mode_group.buttons():
            b.setChecked(b.property("mode") == vp.edit_mode)
        obj = self.win.doc.active
        n = len(vp.edit_selection(obj)) if obj is not None else 0
        for b in self.act_btns:
            b.setEnabled(n > 0)
        self.need.setVisible(n == 0)
        if obj is None:
            self.count.setText("Aucun objet actif")
            self.need.setText("Choisissez d'abord une pièce dans la scène, puis sélectionnez des éléments.")
            return
        self.need.setText("Sélectionnez d'abord des sommets, arêtes ou faces dans la vue 3D "
                          "(clic, Maj+clic ou rectangle) : les boutons s'activent.")
        name = {"vertex": "sommet", "edge": "arête", "face": "face"}[vp.edit_mode]
        self.count.setText(f"{obj.name} : {nb(n)} {name}{'s' if n > 1 else ''} sélectionné{'e' if vp.edit_mode != 'vertex' else ''}"
                           f"{'s' if n > 1 else ''} · {nb(obj.mesh.n_vertices)} sommets, {nb(obj.mesh.n_faces)} faces"
                           .replace(",", " "))
