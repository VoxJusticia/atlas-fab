"""Paramètres d'Atlas-Fab, regroupés en une seule fenêtre (Ctrl+,) : souris et navigation, affichage et
panneaux, aperçu en direct, sauvegarde automatique, annulation, journaux."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QLabel, QListWidget, QPushButton, QSpinBox, QStackedWidget,
                               QHBoxLayout, QVBoxLayout, QWidget)

from .icons import icon

DEFAULTS = {"ui/options_panel": "auto", "ui/live_preview": True, "autosave/minutes": 3,
            "undo/limit": 50, "undo/memory_gb": 1.5,
            "import/unit": "auto", "ui/theme": "dark",
            "tol/simplify": 0.01, "compare/tol": 0.2, "print/angle": 45.0, "step/sharp": 30.0, "step/fit_tol": 0.05,
            "import/big_faces": 2_000_000, "import/big_target": 1_000_000, "import/big_tol": 0.02,
            "view/lod_faces": 1_500_000, "print/slicer": "", "ui/view_band": "auto"}


def get(settings, key):
    v = settings.value(key, DEFAULTS[key])
    d = DEFAULTS[key]
    if isinstance(d, bool):
        return v in (True, "true", "1", 1)
    return type(d)(v)


def apply(win):
    """Applique les réglages enregistrés (démarrage et validation de la fenêtre)."""
    s = win.settings
    win.doc.UNDO_LIMIT = get(s, "undo/limit")
    win.doc.UNDO_MEMORY = int(get(s, "undo/memory_gb") * 1e9)
    win.doc._trim()
    win.viewport.lod_faces = get(s, "view/lod_faces")
    if hasattr(win, "ribbon") and hasattr(win, "set_view_band"):
        win.set_view_band(get(s, "ui/view_band"))
    if hasattr(win, "recovery"):
        m = get(s, "autosave/minutes")
        if m > 0:
            win.recovery.timer.start(m * 60 * 1000)
        else:
            win.recovery.timer.stop()


def _help(text):
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color: #aaa;")
    return lbl


class SettingsDialog(QDialog):
    def __init__(self, win, page: str | None = None):
        super().__init__(win)
        self.win = win
        s = win.settings
        self.setWindowTitle("Paramètres")
        self.resize(640, 420)
        lay = QVBoxLayout(self)
        body = QHBoxLayout()
        self.nav = QListWidget()
        self.nav.setFixedWidth(215)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pages = QStackedWidget()
        body.addWidget(self.nav)
        body.addWidget(self.pages, 1)
        lay.addLayout(body, 1)

        # -------------------------------------------------- souris
        p, f = self._page("Souris et navigation", "mouse")
        f.addRow(_help("<b>Clic gauche</b> : choisir un objet et une face · <b>clic droit glissé</b> : déplacer · "
                       "<b>molette (clic) + clic droit</b> : tourner · <b>Ctrl + clic droit</b> : zoom · "
                       "<b>molette</b> : zoom.<br>Repère en haut à droite de la vue : clic sur un axe = vue "
                       "alignée. Touches 7 / 1 / 3 / 0 : dessus / face / côté / iso · F : tout afficher."))
        b = QPushButton(icon("mouse"), "Contrôles de la souris…")
        b.clicked.connect(win.mouse_settings)
        f.addRow(b)

        # -------------------------------------------------- affichage
        p, f = self._page("Affichage et panneaux", "disp_solid")
        self.bg = win.viewport.bg_color
        self.bg_btn = QPushButton()
        self._bg_text()
        self.bg_btn.clicked.connect(self._pick_bg)
        f.addRow("Couleur du fond", self.bg_btn)
        self.options_panel = QComboBox()
        self.options_panel.addItem("Seulement pour les outils qui en ont", "auto")
        self.options_panel.addItem("Toujours affiché", "always")
        self.options_panel.setCurrentIndex(0 if get(s, "ui/options_panel") == "auto" else 1)
        f.addRow("Panneau d'options", self.options_panel)
        f.addRow(_help("En Navigation, le panneau d'options est masqué : la vue 3D prend toute la largeur. "
                       "Il s'ouvre pour le pinceau, la courbe, la mesure, l'édition…"))
        self.view_band = QComboBox()
        self.view_band.addItem("À droite, ou dessous si la place manque", "auto")
        self.view_band.addItem("Toujours sur un second bandeau", "second")
        self.view_band.addItem("Toujours à droite", "right")
        self.view_band.addItem("Barre verticale à droite de la vue 3D", "vertical")
        self.view_band.setCurrentIndex(max(0, self.view_band.findData(get(s, "ui/view_band"))))
        f.addRow("Bloc Vue du ruban", self.view_band)
        f.addRow(_help("Outils de vue, affichage et coupe. Sur un second bandeau, les onglets (CAO…) gardent "
                       "toute la largeur pour leurs libellés."))
        self.theme = QComboBox()
        self.theme.addItem("Sombre", "dark")
        self.theme.addItem("Clair", "light")
        self.theme.setCurrentIndex(max(0, self.theme.findData(get(s, "ui/theme"))))
        f.addRow("Thème", self.theme)
        f.addRow(_help("Le violet d'Atlas-Fab est gardé dans les deux thèmes. Pris en compte au prochain "
                       "lancement d'Atlas-Fab."))
        self.lod = QSpinBox()
        self.lod.setRange(100_000, 50_000_000)
        self.lod.setSingleStep(250_000)
        self.lod.setGroupSeparatorShown(True)
        self.lod.setSuffix(" triangles")
        self.lod.setValue(get(s, "view/lod_faces"))
        f.addRow("Affichage allégé au-delà de", self.lod)
        f.addRow(_help("Pendant qu'on tourne ou zoome la vue, un objet plus lourd est affiché en version "
                       "allégée (≈ 300 000 triangles) ; la version complète revient à l'arrêt. Les calculs "
                       "utilisent toujours le maillage complet."))

        # -------------------------------------------------- import
        p, f = self._page("Import et unités", "import")
        from ..core.formats import UNIT_NAMES
        self.unit = QComboBox()
        self.unit.addItem("Automatique (mm, et question si la taille est invraisemblable)", "auto")
        for k in ("mm", "cm", "m", "in"):
            self.unit.addItem(UNIT_NAMES[k].capitalize(), k)
        self.unit.setCurrentIndex(max(0, self.unit.findData(get(s, "import/unit"))))
        f.addRow("Unité des STL / OBJ / PLY", self.unit)
        f.addRow(_help("Ces formats n'enregistrent pas d'unité. Le STEP et le 3MF la précisent : ils sont "
                       "toujours convertis en millimètres. Un objet déjà importé dans la mauvaise unité se "
                       "corrige avec Édition › Convertir les unités."))
        self.big_faces = QSpinBox()
        self.big_faces.setRange(100_000, 100_000_000)
        self.big_faces.setSingleStep(500_000)
        self.big_faces.setGroupSeparatorShown(True)
        self.big_faces.setSuffix(" triangles")
        self.big_faces.setValue(get(s, "import/big_faces"))
        f.addRow("Proposer de simplifier au-delà de", self.big_faces)
        self.big_target = QSpinBox()
        self.big_target.setRange(50_000, 50_000_000)
        self.big_target.setSingleStep(250_000)
        self.big_target.setGroupSeparatorShown(True)
        self.big_target.setSuffix(" triangles")
        self.big_target.setValue(get(s, "import/big_target"))
        f.addRow("Simplifier à", self.big_target)
        self.big_tol = QDoubleSpinBox()
        self.big_tol.setRange(0.001, 1.0)
        self.big_tol.setDecimals(3)
        self.big_tol.setSingleStep(0.005)
        self.big_tol.setSuffix(" mm")
        self.big_tol.setValue(get(s, "import/big_tol"))
        f.addRow("Écart maximal", self.big_tol)
        f.addRow(_help("Un très gros scan ralentit tout. À l'import, Atlas-Fab propose de le simplifier : d'abord "
                       "sans dépasser l'écart maximal, puis jusqu'au nombre de triangles visé. On peut toujours "
                       "garder le fichier tel quel."))

        # -------------------------------------------------- tolérances
        p, f = self._page("Tolérances par défaut", "tolerance")
        self.tols = {}
        for key, label, lo, hi, dec, step, suf, tip in [
                ("tol/simplify", "Simplification (écart max)", 0.0, 1.0, 3, 0.005, " mm",
                 "Valeur de départ de « Simplifier ensuite » (congés, décalage…)"),
                ("compare/tol", "Tolérance de comparaison", 0.001, 10.0, 3, 0.01, " mm",
                 "Analyse › Comparer à une référence"),
                ("print/angle", "Angle des surplombs", 10.0, 89.0, 0, 1, " °", "Impression › Préparer"),
                ("step/sharp", "Angle des arêtes vives", 5.0, 89.0, 0, 1, " °",
                 "Export STEP et Analyse › Formes : au-delà, deux faces voisines sont séparées"),
                ("step/fit_tol", "Tolérance des formes", 0.001, 5.0, 3, 0.01, " mm",
                 "Écart admis entre le maillage et un plan / cylindre / cône / sphère / tore reconnu")]:
            w = QDoubleSpinBox()
            w.setRange(lo, hi)
            w.setDecimals(dec)
            w.setSingleStep(step)
            w.setSuffix(suf)
            w.setValue(get(s, key))
            w.setToolTip(tip)
            f.addRow(label, w)
            self.tols[key] = w
        f.addRow(_help("Valeurs de départ de tous les dialogues concernés. Une valeur changée dans un "
                       "dialogue est reprise la fois suivante, jusqu'à la prochaine modification ici."))

        # -------------------------------------------------- impression
        p, f = self._page("Impression et trancheur", "slicer")
        from ..core import slicer
        self.slicer = QComboBox()
        self.slicer.setEditable(True)
        found = slicer.find_all()
        for name, path in found:
            self.slicer.addItem(f"{name} — {path}", path)
        cur = get(s, "print/slicer")
        if cur and self.slicer.findData(cur) < 0:
            self.slicer.addItem(cur, cur)
        if cur:
            self.slicer.setCurrentIndex(self.slicer.findData(cur))
        row = QHBoxLayout()
        row.addWidget(self.slicer, 1)
        b = QPushButton("Parcourir…")
        b.clicked.connect(self._pick_slicer)
        row.addWidget(b)
        f.addRow("Trancheur", row)
        f.addRow(_help("« Ouvrir dans le trancheur » (onglet Impression) exporte les objets visibles en 3MF "
                       "et les ouvre dans ce logiciel (PrusaSlicer par défaut : supports, tranchage, envoi à "
                       "l'imprimante)." + ("" if found else " Aucun trancheur trouvé sur cet ordinateur : "
                                          "indiquez son programme avec « Parcourir ».")))

        # -------------------------------------------------- aperçu
        p, f = self._page("Aperçu en direct", "preview")
        self.preview = QCheckBox("Montrer le résultat pendant le réglage des opérations")
        self.preview.setChecked(get(s, "ui/live_preview"))
        f.addRow(self.preview)
        f.addRow(_help("Le résultat s'affiche en transparence sur la pièce, recalculé à chaque changement de "
                       "réglage. Désactivez-le sur un ordinateur lent ou un très gros maillage."))

        # -------------------------------------------------- sauvegarde
        p, f = self._page("Sauvegarde automatique", "save")
        self.autosave = QSpinBox()
        self.autosave.setRange(0, 60)
        self.autosave.setSuffix(" min")
        self.autosave.setSpecialValueText("désactivée")
        self.autosave.setValue(get(s, "autosave/minutes"))
        f.addRow("Intervalle", self.autosave)
        f.addRow(_help("Copie de secours du projet, proposée au redémarrage après un plantage."))

        # -------------------------------------------------- annulation
        p, f = self._page("Annulation", "undo")
        self.undo_limit = QSpinBox()
        self.undo_limit.setRange(5, 500)
        self.undo_limit.setValue(get(s, "undo/limit"))
        f.addRow("Étapes au plus", self.undo_limit)
        self.undo_mem = QDoubleSpinBox()
        self.undo_mem.setRange(0.25, 32)
        self.undo_mem.setSingleStep(0.25)
        self.undo_mem.setSuffix(" Go")
        self.undo_mem.setValue(get(s, "undo/memory_gb"))
        f.addRow("Mémoire au plus", self.undo_mem)
        f.addRow(_help("Au-delà, les plus anciennes étapes sont oubliées (les 3 dernières sont toujours "
                       "gardées)."))

        # -------------------------------------------------- journaux
        p, f = self._page("Journaux", "open")
        b = QPushButton(icon("open"), "Ouvrir le dossier des journaux")
        b.clicked.connect(win.open_log_dir)
        f.addRow(b)
        f.addRow(_help("Un fichier par jour, gardé 10 jours : calculs, durées, erreurs."))

        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.nav.setCurrentRow(0)
        if page:
            for i in range(self.nav.count()):
                if self.nav.item(i).text() == page:
                    self.nav.setCurrentRow(i)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Cancel).setText("Annuler")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _page(self, title, ico):
        self.nav.addItem(title)
        self.nav.item(self.nav.count() - 1).setIcon(icon(ico))
        w = QWidget()
        f = QFormLayout(w)
        f.addRow(QLabel(f"<b>{title}</b>"))
        self.pages.addWidget(w)
        return w, f

    def _pick_slicer(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, "Programme du trancheur", "C:/Program Files",
                                              "Programmes (*.exe);;Tous les fichiers (*)")
        if path:
            self.slicer.addItem(path, path)
            self.slicer.setCurrentIndex(self.slicer.count() - 1)

    def _bg_text(self):
        self.bg_btn.setText(self.bg.upper())
        self.bg_btn.setStyleSheet(f"QPushButton {{ border-left: 18px solid {self.bg}; }}")

    def _pick_bg(self):
        c = QColorDialog.getColor(QColor(self.bg), self, "Couleur du fond")
        if c.isValid():
            self.bg = c.name()
            self._bg_text()

    def accept(self):
        s, w = self.win.settings, self.win
        if self.bg != w.viewport.bg_color:
            w.viewport.set_background_color(self.bg)
            s.setValue("background", self.bg)
        s.setValue("ui/options_panel", self.options_panel.currentData())
        s.setValue("ui/view_band", self.view_band.currentData())
        s.setValue("ui/live_preview", self.preview.isChecked())
        s.setValue("import/unit", self.unit.currentData())
        s.setValue("autosave/minutes", self.autosave.value())
        s.setValue("undo/limit", self.undo_limit.value())
        s.setValue("undo/memory_gb", self.undo_mem.value())
        if self.theme.currentData() != get(s, "ui/theme"):
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(self, "Thème", "Le nouveau thème sera appliqué au prochain lancement d'Atlas-Fab.")
        s.setValue("ui/theme", self.theme.currentData())
        s.setValue("view/lod_faces", self.lod.value())
        s.setValue("import/big_faces", self.big_faces.value())
        s.setValue("import/big_target", self.big_target.value())
        s.setValue("import/big_tol", self.big_tol.value())
        for key, wdg in self.tols.items():
            s.setValue(key, wdg.value())
        from . import op_dialog
        op_dialog.forget_defaults()          # les dialogues repartent des nouvelles tolérances
        data = self.slicer.currentData() or self.slicer.currentText().split(" — ")[-1].strip()
        s.setValue("print/slicer", data or "")
        apply(w)
        w.set_tool(w.viewport.tool)          # panneau d'options selon le nouveau réglage
        super().accept()
