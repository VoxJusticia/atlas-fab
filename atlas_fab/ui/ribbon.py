"""Ruban à onglets (comme Fusion 360 / Office) : les commandes rangées par métier, chaque bouton avec un
libellé court sous l'icône, regroupées en blocs titrés. Remplace la barre d'icônes unique qui débordait."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget

VIOLET = "#7768D0"          # couleur d'Atlas-Fab (objets, sélection, logo)
VIOLET_DARK = "#3d3670"

# libellés courts des boutons (le menu garde le libellé complet)
SHORT = {
    "new": "Nouveau", "open": "Ouvrir", "save": "Enregistrer", "import": "Importer", "export_stl": "STL",
    "export_step": "STEP", "export_mesh": "3MF / OBJ", "units": "Unités", "undo": "Annuler", "redo": "Rétablir", "duplicate": "Dupliquer", "delete": "Supprimer",
    "drop_z0": "Poser Z=0", "lay_flat": "Mettre droit", "center": "Centrer", "bake": "Appliquer",
    "tool_brush": "Pinceau", "tool_region": "Zone lisse", "tool_curve": "Courbe", "tool_edit": "Sommets / faces",
    "select_all": "Tout", "select_none": "Aucun", "select_invert": "Inverser", "grow": "Agrandir",
    "shrink": "Réduire", "select_near": "Près d'un objet", "delete_faces": "Supprimer", "extract_faces": "Extraire", "edit_grab": "Déplacer (G)",
    "edit_extrude": "Extruder (E)", "curve_done": "Terminer",
    "curve_cut": "Découper", "curve_tube": "Tube", "curve_ring": "Anneau", "curve_extrude_zone": "Extruder zone",
    "curve_select_zone": "Choisir zone",
    "offset": "Décaler", "thicken": "Épaissir", "drill": "Percer", "fillet": "Congés", "symmetry": "Symétrie",
    "graded_scale": "Paliers", "plane_cut": "Couper", "thickness_blend": "Ép. variable", "transform_precise": "Placer", "extend_to_plane": "Prolonger",
    "marking": "Marquage", "align": "Aligner",
    "repair": "Réparer", "fill_holes": "Trous", "fold_clean": "Plis", "smooth": "Lisser", "remesh_uniform": "Uniformiser",
    "refine": "Raffiner", "simplify": "Simplifier",
    "bool_union": "Union", "bool_difference": "Différence", "bool_intersection": "Intersection",
    "sketch": "Esquisse", "sketch_face": "Sur face", "sketch_edit": "Modifier", "cad_extrude": "Extrusion",
    "cad_pocket": "Poche", "cad_revolve": "Révolution", "cad_groove": "Rainure", "cad_hole": "Perçage",
    "cad_fillet": "Congé", "cad_chamfer": "Chanfrein", "cad_shell": "Coque", "cad_pattern": "Répétition",
    "cad_plane": "Plan", "cad_vars": "Variables", "cad_dxf_in": "DXF →", "cad_dxf_out": "→ DXF",
    "cad_mass": "Masse", "cad_drawing": "Mise en plan", "cad_asm": "Assemblage", "cad_bom": "Nomenclature",
    "an_diag": "Diagnostic", "an_thick": "Épaisseur", "an_shapes": "Formes", "an_sections": "Sections",
    "an_interf": "Interférence", "an_dist": "Distances", "an_compare": "Comparer", "print_prep": "Préparer", "print_hollow": "Creuser", "an_clear": "Effacer",
    "grid": "Grille", "bed": "Plateau", "dims": "Cotes", "viewcube": "Cube", "dim_keep": "Garder cote",
    "slicer": "Trancheur", "rectify": "Rectifier", "library": "Bibliothèque", "library_add": "Ajouter",
    "wizard": "Assistant", "quad_subd": "Quads SubD", "mask_from_sel": "Masquer", "mask_invert": "Inv. masque",
    "mask_clear": "Sans masque", "tour": "Visite", "about": "À propos",
}

LAYOUT = [
    ("Accueil", [("Fichier", ["new", "open", "save", "import"]), ("Exporter", ["export_stl", "export_step", "export_mesh"]),
                 ("Historique", ["undo", "redo"]),
                 ("Objet", ["duplicate", "delete", "drop_z0", "lay_flat", "center", "bake", "units"]),
                 ("Insérer", ["library"])]),
    ("Sélection", [("Outils", ["tool_brush", "tool_region", "tool_curve", "tool_edit"]),
                   ("Sélection", ["select_all", "select_none", "select_invert", "grow", "shrink", "select_near"]),
                   ("Faces choisies", ["delete_faces", "extract_faces"]),
                   ("Édition", ["edit_grab", "edit_extrude"])]),
    ("Modifier", [("Forme", ["offset", "thicken", "thickness_blend", "drill", "fillet"]),
                  ("Coupe et placement", ["plane_cut", "extend_to_plane", "transform_precise", "symmetry",
                                          "graded_scale", "align"]),
                  ("Surface", ["marking"])]),
    ("Courbes", [("Courbe", ["tool_curve", "curve_done"]),
                 ("Opérations", ["curve_cut", "curve_tube", "curve_ring", "curve_extrude_zone",
                                 "curve_select_zone"])]),
    ("Maillage", [("Réparer", ["repair", "fill_holes", "fold_clean", "smooth"]),
                  ("Remaillage", ["remesh_uniform", "refine", "simplify", "quad_subd"]),
                  ("Booléens", ["bool_union", "bool_difference", "bool_intersection"])]),
    ("CAO", [("Esquisse", ["sketch", "sketch_face", "sketch_edit"]),
             ("Fonctions", ["cad_extrude", "cad_pocket", "cad_revolve", "cad_groove", "cad_hole"]),
             ("Pièce", ["cad_fillet", "cad_chamfer", "cad_shell", "cad_pattern"]),
             ("Paramètres", ["cad_plane", "cad_vars"]), ("DXF", ["cad_dxf_in", "cad_dxf_out"]),
             ("Fabrication", ["cad_mass", "cad_drawing"]), ("Assemblage", ["cad_asm", "cad_bom"])]),
    ("Impression", [("Préparer", ["print_prep", "print_hollow"]), ("Contrôle", ["an_diag", "an_thick", "repair"]),
                    ("Exporter", ["export_mesh", "export_stl"]), ("Trancheur", ["slicer"])]),
    ("Orthoprothèse", [("Guide", ["wizard"]), ("Préparer", ["repair", "smooth", "plane_cut"]),
                    ("Rectifier", ["tool_curve", "curve_select_zone", "rectify", "tool_brush"]),
                    ("Coque", ["thicken", "thickness_blend", "an_thick"]), ("Bibliothèque", ["library", "library_add"]),
                    ("Sortie", ["export_stl", "slicer"])]),
    ("Analyse", [("Contrôle", ["an_diag", "an_thick", "an_shapes"]),
                 ("Mesures", ["an_sections", "an_interf", "an_dist", "dim_keep", "dims"]), ("Contrôle qualité", ["an_compare"]), ("", ["an_clear"])]),
]


def _button(a, text=True) -> QToolButton:
    b = QToolButton()
    b.setDefaultAction(a)
    b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon if text else Qt.ToolButtonIconOnly)
    b.setIconSize(QSize(24, 24) if text else QSize(20, 20))
    b.setAutoRaise(True)
    if text:
        b.setMinimumWidth(50)
    return b


def _label_width(b) -> int:
    """Largeur d'un bouton du ruban avec son libellé sous l'icône (texte entier)."""
    a = b.defaultAction()
    text = a.iconText() if a is not None else b.text()
    return max(50, b.fontMetrics().horizontalAdvance(text) + 16, b.iconSize().width() + 16)


def _page_width(page, labels: bool) -> int:
    """Largeur voulue d'une page du ruban, calculée à partir des textes (et non des layouts, mis à jour en retard)."""
    lay = page.layout()
    total, n = 0, 0
    for i in range(lay.count()):
        w = lay.itemAt(i).widget()
        if w is None:
            continue
        btns = getattr(w, "_btns", None)
        if btns is not None:
            bw = [(_label_width(b) if labels else b.iconSize().width() + 12) for b in btns]
            inner = sum(bw) + 4 * max(len(bw) - 1, 0)
            cap = w._cap.fontMetrics().horizontalAdvance(w._cap.text()) + 6
            total += max(inner, cap) + 8
        else:
            total += 3                                   # séparateur
        n += 1
    return total + lay.spacing() * max(n - 1, 0) + 4


def _invalidate(widget):
    """Invalide toutes les mises en page, sous-layouts compris (sinon sizeHint garde l'ancien style des boutons)."""
    def rec(lay):
        lay.invalidate()
        for i in range(lay.count()):
            sub = lay.itemAt(i).layout()
            if sub is not None:
                rec(sub)
    for w in [widget] + widget.findChildren(QWidget):
        if w.layout() is not None:
            rec(w.layout())


def _group(title: str, actions) -> QWidget:
    box = QWidget()
    v = QVBoxLayout(box)
    v.setContentsMargins(4, 2, 4, 0)
    v.setSpacing(0)
    row = QHBoxLayout()
    row.setSpacing(4)                            # boutons moins serrés
    box._btns = []
    for a in actions:
        bt = _button(a)
        box._btns.append(bt)
        row.addWidget(bt)
    v.addLayout(row)
    cap = QLabel(title)
    box._cap = cap
    cap.setAlignment(Qt.AlignCenter)
    cap.setStyleSheet("color: #8a8a96; font-size: 8pt;")
    v.addWidget(cap)
    return box


def _vsep() -> QFrame:
    sep = QFrame()
    sep.setFrameShape(QFrame.VLine)
    sep.setStyleSheet(f"color: {VIOLET_DARK};")
    return sep


class Ribbon(QWidget):
    """En haut : bouton Menu (toutes les commandes, comme l'ancienne barre de menus), onglets, accès rapide.
    En dessous : les commandes de l'onglet, et à droite le bloc « Vue » toujours présent (navigation,
    affichage, coupe) — la vue 3D garde toute la hauteur. Fenêtre étroite : boutons en icônes seules."""

    currentChanged = None  # remplacé par le signal du QTabBar

    def __init__(self, actions: dict, menu, quick=(), right: QWidget | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("ribbon")
        self.setStyleSheet(
            f"QWidget#ribbon {{ border-bottom: 1px solid {VIOLET_DARK}; }}"
            "QTabBar::tab { padding: 4px 14px; background: transparent; border: none;"
            " border-bottom: 2px solid transparent; color: #b8b8c4; }"
            f"QTabBar::tab:selected {{ color: white; border-bottom: 2px solid {VIOLET}; }}"
            f"QTabBar::tab:hover:!selected {{ color: white; border-bottom: 2px solid {VIOLET_DARK}; }}"
            "QToolButton { padding: 2px 3px; font-size: 8.5pt; border-radius: 3px; }"
            f"QToolButton:hover {{ background: {VIOLET_DARK}; }}"
            f"QToolButton:checked, QToolButton:pressed {{ background: {VIOLET}; }}"
            f"QToolButton#menuButton {{ background: {VIOLET}; color: white; padding: 3px 12px; font-size: 9pt; }}"
            "QToolButton#menuButton::menu-indicator { image: none; }")
        from PySide6.QtWidgets import QStackedWidget, QTabBar
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 2)
        v.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(4, 2, 4, 0)
        top.setSpacing(4)
        mb = QToolButton()
        mb.setObjectName("menuButton")
        mb.setText("☰  Menu")
        mb.setToolTip("Toutes les commandes (Fichier, Édition, Affichage, Aide…)")
        mb.setMenu(menu)
        mb.setPopupMode(QToolButton.InstantPopup)
        top.addWidget(mb)
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        top.addWidget(self.tabs)
        top.addStretch(1)
        for a in quick:
            top.addWidget(_button(a, text=False))
        v.addLayout(top)

        body = QHBoxLayout()
        body.setContentsMargins(2, 2, 2, 0)
        body.setSpacing(2)
        self.stack = QStackedWidget()
        self.pages = []
        for tab, groups in LAYOUT:
            page = QWidget()
            h = QHBoxLayout(page)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(2)
            first = True
            for title, keys in groups:
                acts = [actions[k] for k in keys if k in actions]
                if not acts:
                    continue
                if not first:
                    h.addWidget(_vsep())
                first = False
                h.addWidget(_group(title, acts))
            h.addStretch(1)
            self.stack.addWidget(page)
            self.pages.append(page)
            self.tabs.addTab(tab)
        body.addWidget(self.stack, 1)
        self.right = right
        # le contenu défile horizontalement si la fenêtre est trop étroite (écran 1366 px, Windows à 125–150 %) :
        # sans cela le ruban imposait ~1 300 px de large à la fenêtre, qui débordait de l'écran (panneaux coupés)
        from PySide6.QtWidgets import QFrame, QScrollArea
        self.content = QWidget()
        self.content.setLayout(body)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.content)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        # bloc « Vue » : à droite des commandes s'il y a la place, sinon sur un second bandeau (qui défile aussi :
        # la fenêtre peut toujours être rétrécie, et l'onglet garde toute la largeur pour ses libellés)
        self.row = QHBoxLayout()
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(0)
        self.row.addWidget(self.scroll, 1)
        self._sep = _vsep()
        self.row.addWidget(self._sep)
        v.addLayout(self.row)
        holder = QWidget()
        self._slot2 = QHBoxLayout(holder)
        self._slot2.setContentsMargins(2, 0, 2, 0)
        self._slot2.addStretch(1)
        self.scroll2 = QScrollArea()
        self.scroll2.setWidget(holder)
        self.scroll2.setWidgetResizable(True)
        self.scroll2.setFrameShape(QFrame.NoFrame)
        self.scroll2.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll2.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll2.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.scroll2.setStyleSheet(f"QScrollArea {{ border-top: 1px solid {VIOLET_DARK}; }}")
        v.addWidget(self.scroll2)
        self.view_band = "auto"                  # « auto » | « second » (toujours dessous) | « right » (toujours à droite)
        self._second = None
        self._fitting = False
        if right is not None:
            right.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        self._place_right(False)
        self.tabs.currentChanged.connect(self._tab)
        self.currentChanged = self.tabs.currentChanged
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def setCurrentIndex(self, i: int):
        self.tabs.setCurrentIndex(max(0, min(i, self.tabs.count() - 1)))
        self._tab(self.tabs.currentIndex())

    def currentIndex(self) -> int:
        return self.tabs.currentIndex()

    def count(self) -> int:
        return self.tabs.count()

    def tabText(self, i: int) -> str:
        return self.tabs.tabText(i)

    def _tab(self, i: int):
        self.stack.setCurrentIndex(i)
        self._fit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def set_view_band(self, mode: str):
        self.view_band = mode if mode in ("auto", "second", "right", "vertical") else "auto"
        self._fit()

    def _place_right(self, second: bool):
        if self._second == second:
            return
        self._second = second
        r = self.right
        if r is not None:
            if second:
                self._slot2.insertWidget(0, r)
            else:
                self.row.addWidget(r)
        self._sep.setVisible(r is not None and not second)
        self.scroll2.setVisible(r is not None and second)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._fit)              # tailles justes une fois la mise en page refaite

    def _fit(self):
        """Libellés sous les icônes si la place suffit, sinon icônes seules (texte en infobulle)."""
        if self._fitting:
            return
        self._fitting = True
        try:
            self._fit_inner()
        finally:
            self._fitting = False

    def _fit_inner(self):
        page = self.stack.currentWidget()
        if page is None:
            return
        buttons = page.findChildren(QToolButton)
        need_page = _page_width(page, labels=True)       # calcul direct : ne dépend pas de l'état des layouts
        total = max(self.width(), 1) - 8
        rw = self.right.sizeHint().width() + 8 if self.right is not None else 0
        if self.view_band == "second":
            second = True
        elif self.view_band == "right":
            second = False
        else:                                    # marge à la remontée : pas de va-et-vient à la limite
            second = need_page + rw > total - (40 if self._second else 0)
        vert = self.view_band == "vertical"              # bloc déplacé dans une barre à droite de la vue 3D
        if vert:
            second, rw = False, 0
        self._place_right(second)
        if self.right is not None:
            self.right.setVisible(not vert)
            self._sep.setVisible(not second and not vert)
            self.scroll2.setVisible(second and not vert)
        avail = total - (0 if second else rw)
        labels = need_page <= avail
        for b in buttons:
            if labels:
                b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                b.setMinimumWidth(_label_width(b))           # libellé entier : jamais « Rév…ion »
            else:
                b.setToolButtonStyle(Qt.ToolButtonIconOnly)
                b.setMinimumWidth(0)
        _invalidate(page)
        for i in range(self.stack.count()):            # seule la page affichée compte dans la taille du ruban
            pg = self.stack.widget(i)
            pg.setSizePolicy(QSizePolicy.Preferred if pg is page else QSizePolicy.Ignored,
                             QSizePolicy.Preferred if pg is page else QSizePolicy.Ignored)
        self.content.layout().invalidate()
        need = self.content.sizeHint()
        bar = self.scroll.horizontalScrollBar().sizeHint().height() if need.width() > self.scroll.viewport().width() + 1 else 0
        self.scroll.setFixedHeight(need.height() + bar)
        if self._second and self.right is not None:
            hold = self.scroll2.widget()
            hold.layout().invalidate()
            hn = hold.sizeHint()
            bar2 = (self.scroll2.horizontalScrollBar().sizeHint().height()
                    if hn.width() > self.scroll2.viewport().width() + 1 else 0)
            self.scroll2.setFixedHeight(hn.height() + bar2)


def apply_short_labels(actions: dict):
    """Libellé court sur les boutons (iconText) ; le menu garde le libellé complet (text)."""
    for k, a in actions.items():
        if k in SHORT:
            a.setIconText(SHORT[k])
