"""Assistant d’orthoprothèse : fenêtre flottante qui guide pas à pas, du scan au fichier d'impression.
Chaque étape explique quoi faire et donne les boutons des commandes utiles (les commandes habituelles
d'Atlas-Fab : rien n'est caché, tout reste annulable). On peut sauter ou revenir à une étape à tout moment."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

from .icons import icon

STEPS = [
    ("Import", "import",
     "Importez le scan (STL, OBJ, PLY, 3MF) ou ouvrez un projet. Un scan très lourd peut être simplifié dès "
     "l'import (écart maximal garanti).",
     ["import", "open", "units"]),
    ("Nettoyage", "repair",
     "Lancez le <b>Diagnostic</b> : trous, faces retournées, morceaux isolés. <b>Réparer</b> corrige "
     "automatiquement ; <b>Lisser</b> atténue le bruit du scan ; <b>Simplifier</b> allège sans changer la forme.",
     ["an_diag", "repair", "fill_holes", "smooth", "simplify"]),
    ("Alignement", "align",
     "Orientez la pièce : <b>Poser Z=0</b>, <b>Centrer</b>, <b>Placer</b> (rotation précise) ou <b>Aligner</b> "
     "sur une autre pièce. <b>Couper</b> par un plan pour enlever le bord irrégulier du scan.",
     ["drop_z0", "center", "transform_precise", "align", "plane_cut"]),
    ("Rectification", "rectify",
     "Délimitez les zones avec une <b>Courbe</b> fermée ou le <b>Pinceau</b> de sélection, puis "
     "<b>Rectification par zones</b> : +3 % (radial, autour de l'axe du membre) ou −5 mm (selon la normale), "
     "transition douce. Retouches libres : pinceaux de sculpture (Gonfler, Aplatir… avec symétrie et masque).",
     ["tool_curve", "tool_brush", "curve_select_zone", "rectify"]),
    ("Épaisseur", "thicken",
     "Donnez son épaisseur à la coque : <b>Épaissir</b> (paroi vers l'intérieur ou l'extérieur) ou "
     "<b>Décaler</b>. Vérifiez ensuite avec <b>Épaisseur</b> (carte de couleurs des zones trop fines).",
     ["thicken", "offset", "an_thick", "library"]),
    ("Export", "export_stl",
     "Contrôlez (<b>Préparer</b> l'impression : orientation, surplombs), puis exportez en STL / 3MF ou "
     "envoyez directement au <b>Trancheur</b> (PrusaSlicer…). Pensez à <b>Enregistrer</b> le projet.",
     ["print_prep", "export_stl", "export_mesh", "slicer", "save"]),
]


class OrthoWizard(QDialog):
    def __init__(self, win):
        super().__init__(win, Qt.Tool)
        self.win = win
        self.setWindowTitle("Assistant d’orthoprothèse")
        self.setModal(False)
        self.resize(560, 330)
        lay = QHBoxLayout(self)
        self.list = QListWidget()
        self.list.setFixedWidth(150)
        for i, (name, ico, _t, _a) in enumerate(STEPS):
            it = QListWidgetItem(icon(ico), f"{i + 1}. {name}")
            self.list.addItem(it)
        lay.addWidget(self.list)
        right = QWidget()
        self.rv = QVBoxLayout(right)
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 12pt; font-weight: bold; color: #b9b0f0;")
        self.rv.addWidget(self.title)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.RichText)
        self.rv.addWidget(self.text)
        self.btn_host = QWidget()
        self.grid = QGridLayout(self.btn_host)
        self.grid.setContentsMargins(0, 4, 0, 4)
        self.rv.addWidget(self.btn_host)
        self.state = QLabel()
        self.state.setStyleSheet("color: #aaa;")
        self.state.setWordWrap(True)
        self.rv.addWidget(self.state)
        self.rv.addStretch(1)
        nav = QHBoxLayout()
        self.prev = QPushButton("◀ Précédent")
        self.next = QPushButton("Suivant ▶")
        self.prev.clicked.connect(lambda: self.list.setCurrentRow(max(0, self.list.currentRow() - 1)))
        self.next.clicked.connect(self._next)
        nav.addWidget(self.prev)
        nav.addStretch(1)
        nav.addWidget(self.next)
        self.rv.addLayout(nav)
        lay.addWidget(right, 1)
        self.completed: set[int] = set()
        self.list.currentRowChanged.connect(self.show_step)
        win.doc.historyChanged.connect(self._mark)
        win.doc.activeChanged.connect(lambda *_: self._state())
        self.list.setCurrentRow(0)

    def show_step(self, i: int):
        if i < 0:
            return
        name, _ico, text, keys = STEPS[i]
        self.title.setText(f"Étape {i + 1} / {len(STEPS)} — {name}")
        self.text.setText(text)
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for k, key in enumerate(keys):
            a = self.win.a.get(key)
            if a is None:
                continue
            b = QToolButton()
            b.setDefaultAction(a)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setText(a.text().rstrip("…"))
            b.setMinimumWidth(170)
            self.grid.addWidget(b, k // 2, k % 2)
        self.prev.setEnabled(i > 0)
        self.next.setText("Terminer ✓" if i == len(STEPS) - 1 else "Suivant ▶")
        self._state()

    def _next(self):
        i = self.list.currentRow()
        self.completed.add(i)
        self._paint()
        if i >= len(STEPS) - 1:
            self.hide()
            self.win.statusBar().showMessage("Assistant d’orthoprothèse terminé.", 6000)
        else:
            self.list.setCurrentRow(i + 1)

    def _mark(self):
        """Une modification pendant une étape la marque faite (coche)."""
        if self.isVisible() and self.win.doc.can_undo():
            self.completed.add(self.list.currentRow())
            self._paint()
        self._state()

    def _paint(self):
        for i in range(self.list.count()):
            it = self.list.item(i)
            name = STEPS[i][0]
            it.setText(f"{'✓' if i in self.completed else f'{i + 1}.'} {name}")

    def _state(self):
        obj = self.win.doc.active
        self.state.setText(f"Objet actif : <b>{obj.name}</b> · {obj.mesh.n_faces:,} triangles".replace(",", " ")
                           if obj is not None else "Aucun objet : commencez par l'import.")
