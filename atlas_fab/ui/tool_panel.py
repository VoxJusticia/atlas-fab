"""Panneau « Options de l'outil » : une page de réglages par outil (navigation, pinceau, zone, courbe,
mesure, édition). Toujours visible à droite : chaque bouton d'outil a ses options sous la main."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QPushButton, QSizePolicy, QSlider, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from ..core.sculpt import BRUSHES, FALLOFFS, SYMMETRY
from .icons import icon

TITLES = {"align": "Aligner", "move": "Déplacer l'objet", "rotate": "Tourner l'objet", "nav": "Navigation", "brush": "Pinceau", "region": "Zone lisse", "curve": "Courbe",
          "measure": "Mesurer", "edit": "Édition du maillage"}

BRUSH_HELP = {
    "Sélection": "Peint la sélection de faces. <b>Ctrl</b> : retirer.",
    "Masque": "Peint les zones à <b>protéger</b> (en gris) : les pinceaux de sculpture ne les modifient plus. "
              "<b>Ctrl</b> : effacer le masque.",
    "Lisser": "Adoucit le relief sous le pinceau (bosses, marches, bruit de scan).",
    "Gonfler": "Pousse la surface le long de ses normales. <b>Ctrl</b> : dégonfler.",
    "Tirer": "Ajoute de la matière (bosse) selon la normale moyenne. <b>Ctrl</b> : creuser.",
    "Creuser": "Enlève de la matière (creux). <b>Ctrl</b> : tirer.",
    "Aplatir": "Ramène la zone sur son plan moyen. <b>Ctrl</b> : accentuer le relief.",
    "Pincer": "Resserre la matière vers le centre du trait (arêtes plus vives). <b>Ctrl</b> : écarter.",
}


def _help(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setStyleSheet("color: #aaa;")
    lab.setTextFormat(Qt.RichText)
    return lab


def _action_buttons(win, keys, cols=2) -> QWidget:
    w = QWidget()
    g = QGridLayout(w)
    g.setContentsMargins(0, 0, 0, 0)
    i = 0
    for k in keys:
        a = win.a.get(k)
        if a is None:
            continue
        b = QToolButton()
        b.setDefaultAction(a)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        g.addWidget(b, i // cols, i % cols)
        i += 1
    return w


class ToolPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        vp = win.viewport
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack)
        self.pages: dict[str, QWidget] = {}

        # ------------------------------------------------------------ navigation
        p = self._page("nav")
        p.addWidget(_help("<b>Clic gauche</b> : choisir un objet et une face (référence d'esquisse).<br>"
                          "<b>Clic droit glissé</b> : déplacer · <b>molette (clic) + clic droit</b> maintenus : "
                          "tourner · <b>Ctrl + clic droit</b> : zoom · <b>molette</b> : zoom "
                          "(navigation CATIA / FreeCAD, modifiable ci-dessous)."))
        b = QPushButton(icon("mouse"), "Contrôles de la souris…")
        b.clicked.connect(win.mouse_settings)
        p.addWidget(b)
        g = QGroupBox("Face cliquée")
        gl = QVBoxLayout(g)
        self.face_lbl = _help("Aucune : cliquez sur une face de la pièce.")
        gl.addWidget(self.face_lbl)
        self.face_sketch = QPushButton(icon("sketch_new"), "Nouvelle esquisse sur cette face")
        self.face_sketch.setEnabled(False)
        self.face_sketch.clicked.connect(lambda: getattr(win, "sketch_on_face", lambda: None)())
        gl.addWidget(self.face_sketch)
        p.addWidget(g)
        vp.facePicked.connect(self._face_picked)
        p.addStretch(1)

        # ------------------------------------------------------------ pinceau
        p = self._page("brush")
        f = QFormLayout()
        self.brush_type = QComboBox()
        self.brush_type.addItems(BRUSHES)
        f.addRow("Type", self.brush_type)
        self.brush_radius = QDoubleSpinBox()
        self.brush_radius.setRange(0.05, 500)
        self.brush_radius.setDecimals(2)
        self.brush_radius.setValue(vp.brush_radius)
        self.brush_radius.setSuffix(" mm")
        f.addRow("Taille (rayon)", self.brush_radius)
        row = QHBoxLayout()
        self.brush_strength = QSlider(Qt.Horizontal)
        self.brush_strength.setRange(1, 100)
        self.brush_strength.setValue(int(vp.brush_strength * 100))
        self.strength_lbl = QLabel()
        row.addWidget(self.brush_strength, 1)
        row.addWidget(self.strength_lbl)
        f.addRow("Intensité", row)
        self.brush_falloff = QComboBox()
        self.brush_falloff.addItems(FALLOFFS)
        f.addRow("Atténuation", self.brush_falloff)
        row = QHBoxLayout()
        self.brush_sym = QComboBox()
        self.brush_sym.addItems(SYMMETRY)
        self.brush_sym.setToolTip("Chaque touche est répétée de l'autre côté du plan choisi")
        self.brush_sym_c = QComboBox()
        self.brush_sym_c.addItems(["Centre de l'objet", "Origine"])
        row.addWidget(self.brush_sym)
        row.addWidget(self.brush_sym_c, 1)
        f.addRow("Symétrie", row)
        p.addLayout(f)
        self.brush_help = _help("")
        p.addWidget(self.brush_help)
        p.addWidget(_help("<b>[ / ]</b> : taille − / + · le cercle bleu montre la zone touchée. "
                          "Chaque trait s'annule avec Ctrl+Z."))
        self.brush_sel = QGroupBox("Sélection")
        QVBoxLayout(self.brush_sel).addWidget(_action_buttons(win, ["select_all", "select_none", "select_invert",
                                                                    "grow", "shrink"]))
        p.addWidget(self.brush_sel)
        self.brush_mask = QGroupBox("Masque (zones protégées)")
        QVBoxLayout(self.brush_mask).addWidget(_action_buttons(win, ["mask_from_sel", "mask_invert",
                                                                     "mask_clear"], cols=1))
        p.addWidget(self.brush_mask)
        p.addStretch(1)
        self.brush_sym.currentTextChanged.connect(lambda t: setattr(vp, "sculpt_sym", t))
        self.brush_sym_c.currentTextChanged.connect(lambda t: setattr(vp, "sculpt_sym_center", t))
        self.brush_type.currentTextChanged.connect(self._brush_changed)
        self.brush_radius.valueChanged.connect(lambda v: setattr(vp, "brush_radius", v))
        self.brush_strength.valueChanged.connect(self._brush_changed)
        self.brush_falloff.currentTextChanged.connect(self._brush_changed)
        self._brush_changed()

        # ------------------------------------------------------------ zone lisse
        p = self._page("region")
        f = QFormLayout()
        self.region_angle = QDoubleSpinBox()
        self.region_angle.setRange(1, 90)
        self.region_angle.setValue(vp.region_angle)
        self.region_angle.setSuffix(" °")
        self.region_angle.valueChanged.connect(lambda v: setattr(vp, "region_angle", v))
        f.addRow("Angle max entre faces", self.region_angle)
        p.addLayout(f)
        p.addWidget(_help("Clic : ajoute toute la zone continue jusqu'aux arêtes plus vives que cet angle. "
                          "<b>Ctrl</b> + clic : retirer."))
        g = QGroupBox("Sélection")
        QVBoxLayout(g).addWidget(_action_buttons(win, ["select_all", "select_none", "select_invert", "grow",
                                                       "shrink"]))
        p.addWidget(g)
        p.addStretch(1)

        # ------------------------------------------------------------ courbe
        p = self._page("curve")
        p.addWidget(_help("<b>Clic</b> : ajouter un point · <b>glisser</b> un point : le déplacer · "
                          "<b>Maj+clic</b> : insérer · <b>Ctrl+clic</b> sur un point : supprimer · "
                          "<b>Entrée</b> : terminer.<br>Les coordonnées exactes se modifient dans le tableau "
                          "« Courbes » du panneau de gauche."))
        g = QGroupBox("Avec la courbe active")
        QVBoxLayout(g).addWidget(_action_buttons(win, ["curve_tube", "curve_ring", "curve_extrude_zone",
                                                       "curve_cut", "curve_select_zone", "marking"], cols=1))
        p.addWidget(g)
        p.addStretch(1)

        # ------------------------------------------------------------ mesure
        p = self._page("measure")
        from ..viewer.viewport import MEASURE_MODES
        f = QFormLayout()
        self.measure_mode = QComboBox()
        self.measure_mode.addItems(MEASURE_MODES)
        f.addRow("Type", self.measure_mode)
        p.addLayout(f)
        p.addWidget(_help("Cliquez les points sur les objets (n'importe lequel). Diamètre de trou : un clic dans "
                          "le trou. Échap : effacer."))
        self.measure_out = QLabel("—")
        self.measure_out.setWordWrap(True)
        self.measure_out.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.measure_out.setStyleSheet("color: #4DE1FF; font-size: 13px;")
        p.addWidget(self.measure_out)
        p.addWidget(_action_buttons(win, ["dim_keep"], cols=1))
        b = QPushButton(icon("an_clear"), "Effacer la mesure")
        b.clicked.connect(vp.clear_measure)
        p.addWidget(b)
        p.addWidget(_help("<b>Garder la cote</b> : la mesure reste attachée à l'objet (onglet <i>Cotes</i> : "
                          "liste, renommer, CSV). Affichage dans la vue : bouton « Cotes » du bloc Vue."))
        vp.measured.connect(lambda t: self.measure_out.setText(t))
        p.addStretch(1)

        # ------------------------------------------------------------ déplacer / tourner
        p = self._page("move")
        f = QFormLayout()
        self.move_axis = QComboBox()
        self.move_axis.addItems(["Libre", "X", "Y", "Z"])
        self.move_axis.currentTextChanged.connect(lambda t: setattr(vp, "move_axis", t))
        f.addRow("Axe", self.move_axis)
        self.move_snap = QDoubleSpinBox()
        self.move_snap.setRange(0, 1000)
        self.move_snap.setDecimals(2)
        self.move_snap.setSuffix(" mm")
        self.move_snap.setSpecialValueText("aucun")
        self.move_snap.valueChanged.connect(lambda v: setattr(vp, "move_snap", v))
        f.addRow("Pas (aimantation)", self.move_snap)
        p.addLayout(f)
        p.addWidget(_help("Cliquez-glissez un objet (il devient actif) : le déplacement est fait tout de suite "
                          "(Ctrl+Z pour annuler). Valeur exacte :"))
        f = QFormLayout()
        self.move_d = []
        for k in "XYZ":
            sp = QDoubleSpinBox()
            sp.setRange(-1e5, 1e5)
            sp.setDecimals(3)
            sp.setSuffix(" mm")
            sp.setKeyboardTracking(False)
            f.addRow(f"Δ{k}", sp)
            self.move_d.append(sp)
        p.addLayout(f)
        b = QPushButton(icon("move_by"), "Déplacer")
        b.setToolTip("Déplace l'objet actif de ΔX, ΔY, ΔZ (Entrée dans un champ fait pareil)")
        b.clicked.connect(lambda: win.translate_active([sp.value() for sp in self.move_d]))
        for sp in self.move_d:
            sp.lineEdit().returnPressed.connect(b.click)
        p.addWidget(b)
        p.addWidget(_action_buttons(win, ["drop_z0", "lay_flat", "center", "align", "bake"], cols=1))
        g = QGroupBox("Mettre à plat (objet pas droit)")
        gl = QVBoxLayout(g)
        from ..core.layflat import TARGETS
        self.flat_target = QComboBox()
        self.flat_target.addItems(list(TARGETS))
        gl.addWidget(self.flat_target)
        for text, src, tip in (("Plus grande face plane", "auto", "Trouvée seule : la base coupée d'un moignon…"),
                               ("Cliquer une face…", "pick", "Puis cliquez la face plane sur la pièce (Échap : annuler)"),
                               ("Face sélectionnée (pinceau)", "selection",
                                "Peignez d'abord la face avec le pinceau ou la Zone lisse")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, s_=src: win.lay_flat(self.flat_target.currentText(), s_))
            gl.addWidget(b)
        p.addWidget(g)
        p.addWidget(_help("<b>Appliquer la transformation</b> : intègre position, rotation et échelle dans le "
                          "maillage (facultatif : export et opérations utilisent déjà la pièce à sa place)."))
        p.addStretch(1)
        p = self._page("rotate")
        f = QFormLayout()
        self.rotate_axis = QComboBox()
        self.rotate_axis.addItems(["Vue", "X", "Y", "Z"])
        self.rotate_axis.currentTextChanged.connect(lambda t: setattr(vp, "rotate_axis", t))
        f.addRow("Axe", self.rotate_axis)
        self.rotate_snap = QDoubleSpinBox()
        self.rotate_snap.setRange(0.1, 180)
        self.rotate_snap.setValue(vp.rotate_snap)
        self.rotate_snap.setSuffix(" °")
        self.rotate_snap.valueChanged.connect(lambda v: setattr(vp, "rotate_snap", v))
        f.addRow("Pas avec Ctrl", self.rotate_snap)
        p.addLayout(f)
        p.addWidget(_help("Glisser horizontalement sur un objet : rotation autour de son centre, faite tout de "
                          "suite (Ctrl+Z pour annuler). Angle exact :"))
        row = QHBoxLayout()
        self.rotate_angle = QDoubleSpinBox()
        self.rotate_angle.setRange(-3600, 3600)
        self.rotate_angle.setDecimals(2)
        self.rotate_angle.setValue(15.0)
        self.rotate_angle.setSuffix(" °")
        self.rotate_angle.setKeyboardTracking(False)
        row.addWidget(self.rotate_angle, 1)
        go = QPushButton(icon("rotate"), "Tourner")
        go.setToolTip("Tourne l'objet actif de cet angle autour de l'axe choisi (Entrée dans le champ fait pareil)")
        go.clicked.connect(lambda: win.rotate_active(self.rotate_axis.currentText(), self.rotate_angle.value()))
        self.rotate_angle.lineEdit().returnPressed.connect(go.click)
        row.addWidget(go)
        p.addLayout(row)
        row = QHBoxLayout()
        for ang in (-90, 90, 180):
            b = QPushButton(f"{ang:+d}°")
            b.clicked.connect(lambda _=False, a=ang: win.rotate_active(self.rotate_axis.currentText(), a))
            row.addWidget(b)
        p.addLayout(row)
        p.addWidget(_action_buttons(win, ["bake"], cols=1))
        p.addWidget(_help("<b>Appliquer la transformation</b> : intègre la rotation dans le maillage (facultatif : "
                          "export et opérations utilisent déjà la pièce tournée)."))
        p.addStretch(1)

        # ------------------------------------------------------------ alignement
        from .align_panel import AlignPanel
        self.align_panel = AlignPanel(win)
        self.stack.addWidget(self.align_panel)
        self.pages["align"] = self.align_panel

        # ------------------------------------------------------------ édition
        from .edit_panel import EditPanel
        self.edit_panel = EditPanel(win)
        self.stack.addWidget(self.edit_panel)
        self.pages["edit"] = self.edit_panel
        self._shown = None
        self.show_tool("nav")

    def _page(self, key) -> QVBoxLayout:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(w)
        self.pages[key] = w
        return lay

    def show_tool(self, tool: str):
        cur = self.pages.get(tool, self.pages["nav"])
        for w in self.pages.values():       # la pile ne prend que la taille de la page affichée
            w.setSizePolicy(QSizePolicy.Preferred if w is cur else QSizePolicy.Ignored,
                            QSizePolicy.Preferred if w is cur else QSizePolicy.Ignored)
        if getattr(self, "_shown", None) == "align" and tool != "align":
            self.align_panel.leave()
        if tool == "align" and self._shown != "align":
            self.align_panel.start()
        self._shown = tool
        self.stack.setCurrentWidget(cur)
        self.stack.adjustSize()
        if tool == "edit":
            self.edit_panel.refresh()

    def _brush_changed(self, *_):
        vp = self.win.viewport
        vp.brush_type = self.brush_type.currentText()
        vp.brush_strength = self.brush_strength.value() / 100
        vp.brush_falloff = self.brush_falloff.currentText()
        self.strength_lbl.setText(f"{self.brush_strength.value()} %")
        self.brush_help.setText(BRUSH_HELP.get(vp.brush_type, ""))
        sculpt = vp.brush_type != "Sélection"
        deform = sculpt and vp.brush_type != "Masque"
        self.brush_strength.setEnabled(deform)
        self.brush_falloff.setEnabled(deform)
        self.brush_sel.setVisible(not sculpt)
        self.brush_mask.setVisible(sculpt)

    def _face_picked(self, pick):
        if not pick or pick.get("cell", -1) < 0:
            self.face_lbl.setText("Aucune : cliquez sur une face de la pièce.")
            self.face_sketch.setEnabled(False)
            return
        p, n = pick["point"], pick["normal"]
        self.face_lbl.setText(f"<b>{pick['obj'].name}</b>, face {pick['cell']}<br>"
                              f"point ({p[0]:.2f}, {p[1]:.2f}, {p[2]:.2f}) mm<br>"
                              f"normale ({n[0]:.3f}, {n[1]:.3f}, {n[2]:.3f})")
        self.face_sketch.setEnabled(True)
