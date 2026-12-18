"""Fenêtre principale d'Atlas-Fab."""
from __future__ import annotations

import os
import sys
from pathlib import Path
import re

import numpy as np
from PySide6.QtCore import QEvent, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDockWidget,
                               QDoubleSpinBox, QFileDialog, QInputDialog, QLabel, QMainWindow, QMessageBox, QSlider,
                               QScrollArea, QToolBar, QHBoxLayout, QVBoxLayout, QWidget)

from . import __version__
from .core import io, project
from .core import selection as sel
from .core.document import Document, SceneObject
from . import gpu
from .native import HAS_NATIVE
from .ops import REGISTRY, Operation
from .ops.base import run_locked
from .ops.mesh_ops import suggest_lengths
from .ui.icons import icon
from .ui.object_panel import ObjectPanel
from .ui.op_dialog import OperationDialog
from .ui.tasks import TaskRunner
from .viewer.viewport import Viewport
from .fmt import nb

MODEL_EXT = io.MODEL_EXT
MAX_RECENT = 8


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.resize(1500, 900)
        self.setAcceptDrops(True)
        self.settings = QSettings("Atlas", "Atlas")
        self.project_path: Path | None = None

        self.doc = Document()
        self.tasks = TaskRunner(self)
        from .ui import expr_spin
        expr_spin.VALUES["get"] = lambda: self.doc.param_values()

        self.viewport = Viewport(self.doc, self)
        from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget
        self._view_container = QWidget()
        from PySide6.QtWidgets import QHBoxLayout as _QHB
        vl = _QHB(self._view_container)          # vue 3D | barre « Vue » verticale (option)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)
        vl.addWidget(self.viewport, 1)
        self._view_h = vl
        self._side_view = None
        self._center = QStackedWidget()          # vue 3D  |  éditeur d'esquisse intégré
        self._center.addWidget(self._view_container)
        self.setCentralWidget(self._center)
        self.sketch_editor = None
        from .ui import theme
        bg = self.settings.value("background") or ("#D6D5DD" if theme.current == "light" else None)
        if bg:
            self.viewport.set_background_color(bg)
        from .viewer import mouse_map as MM
        if self.settings.value("mouse/scheme_v", 0, type=int) < 3:      # navigation CAO (CATIA / FreeCAD) par défaut
            self.settings.setValue("mouse/map", MM.dumps(None))
            self.settings.setValue("mouse/scheme_v", 3)
        self.viewport.set_mouse_map(MM.loads(self.settings.value("mouse/map")))
        self.viewport.objectPicked.connect(lambda o: o and self.doc.set_active(o))

        self.panel = ObjectPanel(self.doc, self)
        self.viewport.on_add_vertex = self.edit_add_vertex_at
        self.panel.deleteRequested.connect(self.delete_active)
        self.panel.multiAction.connect(self.objects_action)
        self.panel.curve_length = lambda o, c: (lambda cd: cd.length() if cd else None)(self.viewport.curve_data(o, c))
        dock = QDockWidget("Scène", self)
        from PySide6.QtWidgets import QScrollArea
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(self.panel)
        from .ui.compact import install as compact
        compact(scroll)
        dock.setWidget(scroll)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self.resizeDocks([dock], [330], Qt.Horizontal)
        self.scene_dock = dock

        self._build_menus()
        self._build_toolbars()
        from .ui.tool_panel import ToolPanel
        self.tool_panel = ToolPanel(self)
        self.edit_panel = self.tool_panel.edit_panel
        self.measure_mode = self.tool_panel.measure_mode
        self.measure_mode.currentTextChanged.connect(self._measure_mode_changed)
        self.brush_radius = self.tool_panel.brush_radius
        self.region_angle = self.tool_panel.region_angle
        self.tool_dock = QDockWidget("Options : Navigation", self)
        from PySide6.QtWidgets import QScrollArea
        tscroll = QScrollArea()
        tscroll.setWidgetResizable(True)
        tscroll.setFrameShape(QScrollArea.NoFrame)
        tscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        tscroll.setWidget(self.tool_panel)
        self.tool_scroll = tscroll
        self.tool_compact = compact(tscroll)
        self.tool_dock.setWidget(tscroll)
        self.tool_dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.addDockWidget(Qt.RightDockWidgetArea, self.tool_dock)
        self.resizeDocks([self.tool_dock], [300], Qt.Horizontal)
        self.edit_dock = self.tool_dock
        self.tool_dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable |
                                   QDockWidget.DockWidgetClosable)
        if self.settings.value("ui/options_panel", "auto") != "always":
            self.tool_dock.hide()
        from .ui.cad_panel import CadPanel
        self.cad_panel = CadPanel(self)
        self.cad_dock = QDockWidget("Atelier CAO", self)
        cscroll = QScrollArea()
        cscroll.setWidgetResizable(True)
        cscroll.setFrameShape(QScrollArea.NoFrame)
        cscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        cscroll.setWidget(self.cad_panel)
        compact(cscroll)
        self.cad_dock.setWidget(cscroll)
        self.cad_dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.cad_dock)
        self.tabifyDockWidget(self.scene_dock, self.cad_dock)
        from .ui.history_panel import HistoryPanel
        self.history_panel = HistoryPanel(self.doc, self)
        self.history_dock = QDockWidget("Historique", self)
        self.history_dock.setObjectName("Historique")
        self.history_dock.setWidget(self.history_panel)
        self.history_dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.history_dock)
        self.tabifyDockWidget(self.cad_dock, self.history_dock)
        from .ui.dims_panel import DimsPanel
        self.dims_panel = DimsPanel(self)
        self.dims_dock = QDockWidget("Cotes", self)
        self.dims_dock.setObjectName("Cotes")
        self.dims_dock.setWidget(self.dims_panel)
        self.dims_dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.dims_dock)
        self.tabifyDockWidget(self.history_dock, self.dims_dock)
        from PySide6.QtWidgets import QTabWidget
        self.setTabPosition(Qt.LeftDockWidgetArea, QTabWidget.North)      # onglets Scène / Atelier CAO en haut
        self.scene_dock.raise_()
        self.doc.sketchesChanged.connect(lambda: self.viewport.draw_sketches(self.doc.sketches))
        for seq, f in (("[", 1 / 1.15), ("]", 1.15)):
            act = QAction(self)
            act.setShortcut(QKeySequence(seq))
            act.triggered.connect(lambda _=False, k=f: self.brush_radius.setValue(self.brush_radius.value() * k))
            self.addAction(act)
        self.viewport.editApplied.connect(self._apply_edit)
        self.viewport.sculptApplied.connect(lambda o, m, label: self.doc.apply_result(o, m, label, False))
        self.doc.activeChanged.connect(lambda *_: self.edit_panel.refresh())
        self.doc.objectChanged.connect(lambda *_: self.edit_panel.refresh())
        self.statusBar().addPermanentWidget(self.sec_lbl)
        self.sel_label = QLabel()
        self.statusBar().addPermanentWidget(self.sel_label)
        self.measure_label = QLabel()
        self.measure_label.setStyleSheet("color: #4DE1FF;")
        self.measure_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.statusBar().addPermanentWidget(self.measure_label)
        self.viewport.measured.connect(self._show_measure)
        self.statusBar().showMessage(
            "Prêt" + (" · module C++ Atlas-Fab actif" if HAS_NATIVE else
                      " · module C++ optionnel : version numpy utilisée (mêmes résultats)"))
        self.gpu_label = QLabel(gpu.status() + "  ")
        self.gpu_label.setToolTip("Calculs voxel / champs de distance sur carte graphique (CUDA).\n"
                                  "Repli automatique sur le processeur si indisponible." +
                                  (f"\nRaison : {gpu.ERROR}" if gpu.ERROR else ""))
        self.statusBar().addPermanentWidget(self.gpu_label)
        gpu.warm_up()

        for sig in (self.doc.activeChanged, self.doc.objectAdded, self.doc.objectRemoved,
                    self.doc.objectChanged, self.doc.selectionChanged):
            sig.connect(lambda *_: self._update_actions())
        self.doc.selectionChanged.connect(lambda *_: self.doc.set_modified(True))
        self.doc.modifiedChanged.connect(lambda *_: self._update_title())
        self._update_actions()
        self._update_title()
        # sauvegarde automatique + récupération après plantage
        from .ui.recovery import Recovery
        self.recovery = Recovery(self)
        QTimer.singleShot(800, self.recovery.offer_restore)
        from .ui import settings_dialog
        settings_dialog.apply(self)
        self._restore_view_toggles()
        if self.settings.value("ui/tour_done", False) not in (True, "true", "1", 1):
            QTimer.singleShot(1500, self._first_tour)

    def _first_tour(self):
        if self.isVisible() and not getattr(self, "_tour", None):
            self.settings.setValue("ui/tour_done", True)
            self.start_tour()

    # ================================================================ fenêtre
    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.WindowStateChange and hasattr(self, "viewport"):
            QTimer.singleShot(150, self.viewport.resync_size)      # agrandie <-> normale

    def moveEvent(self, e):
        super().moveEvent(e)
        if hasattr(self, "viewport"):
            QTimer.singleShot(200, self.viewport.resync_size)      # passage sur un écran à une autre échelle

    # ================================================================ construction
    def _act(self, menu, text, slot, shortcut=None, needs_obj=False, tip="", ico=None):
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setStatusTip(tip)
            a.setToolTip(f"{text.rstrip('…')}\n{tip}")
        if ico:
            a.setIcon(icon(ico))
        a.setData("needs_obj" if needs_obj else None)
        if menu is not None:
            menu.addAction(a)
        self.addAction(a)          # raccourci actif même sans barre de menus visible
        return a

    def _build_menus(self):
        # plus de barre de menus : le même arbre est derrière le bouton « Menu » du ruban
        from PySide6.QtWidgets import QMenu
        mb = self.main_menu = QMenu(self)
        A = self.a = {}

        m = mb.addMenu("&Fichier")
        A["new"] = self._act(m, "Nouveau projet", self.new_project, "Ctrl+N", ico="new")
        A["open"] = self._act(m, "Ouvrir un projet…", self.open_dialog, "Ctrl+O", ico="open")
        self.recent_menu = m.addMenu(icon("open"), "Projets récents")
        A["save"] = self._act(m, "Enregistrer", self.save_project, "Ctrl+S", ico="save")
        A["save_as"] = self._act(m, "Enregistrer sous…", self.save_project_as, "Ctrl+Shift+S", ico="save_as")
        m.addSeparator()
        A["import"] = self._act(m, "Importer STL / STEP…", self.import_dialog, "Ctrl+I", ico="import",
                                tip="Ajoute des fichiers au projet")
        A["export_stl"] = self._act(m, "Exporter en STL…", lambda: self.export_dialog("stl"), "Ctrl+E",
                                    needs_obj=True, ico="export_stl")
        A["export_step"] = self._act(m, "Exporter en STEP…", lambda: self.export_dialog("step"),
                                     "Ctrl+Shift+E", needs_obj=True, ico="export_step")
        A["export_mesh"] = self._act(m, "Exporter en 3MF / OBJ / PLY…", lambda: self.export_dialog("mesh"),
                                     "Ctrl+Alt+E", needs_obj=True, ico="export_mesh",
                                     tip="3MF (impression 3D : unité et couleurs), OBJ (+ .mtl), PLY")
        from .integrations import moule as _moule   # lien Moule manchon (atlas_fab/integrations/moule.py)
        _moule.install(self, m)
        m.addSeparator()
        self._act(m, "Quitter", self.close, "Ctrl+Q", ico="quit")
        self._refresh_recent()

        m = mb.addMenu("&Édition")
        A["undo"] = self._act(m, "Annuler", self.undo, "Ctrl+Z", ico="undo")
        A["redo"] = self._act(m, "Rétablir", self.redo, "Ctrl+Y", ico="redo")
        A["redo"].setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        m.addSeparator()
        A["duplicate"] = self._act(m, "Dupliquer", self.duplicate_active, "Ctrl+D", needs_obj=True, ico="duplicate")
        A["delete"] = self._act(m, "Supprimer l'objet", self.delete_active, "Del", needs_obj=True, ico="delete")
        A["drop_z0"] = self._act(m, "Poser sur Z = 0", lambda: self.panel.drop_to_z0(), needs_obj=True, ico="drop_z0")
        A["center"] = self._act(m, "Centrer en X / Y", lambda: self.panel.center_xy(), needs_obj=True, ico="center")
        A["lay_flat"] = self._act(m, "Mettre droit et poser sur Z = 0",
                                  lambda: self.lay_flat("Posée sur Z = 0 (face en dessous)", "auto"),
                                  needs_obj=True, ico="lay_flat",
                                  tip="La plus grande face plane (base d'un moignon coupé…) passe dessous, à plat sur "
                                      "Z = 0. Autres faces et plans : outil Déplacer › Mettre à plat")
        A["bake"] = self._act(m, "Appliquer la transformation", self.bake_active, needs_obj=True, ico="bake",
                              tip="Intègre position / échelle dans le maillage")
        A["units"] = self._act(m, "Convertir les unités…", self.convert_units, needs_obj=True, ico="units",
                               tip="Objet importé dans la mauvaise unité (pouces, mètres, cm…) : le remet en mm")

        m = mb.addMenu("&Sélection")
        self.tool_group = QActionGroup(self)
        for key, label, sc, tip in [
                ("nav", "Navigation", "Esc", "Clic gauche : choisir un objet / une face · clic droit : déplacer · molette + clic droit : tourner · molette : zoom"),
                ("brush", "Pinceau", "B", "Clic gauche : peindre la sélection · Ctrl : retirer · molette + clic droit : tourner la vue"),
                ("region", "Zone lisse", "R", "Clic : sélectionne la zone continue jusqu'aux arêtes vives · Ctrl : retirer"),
                ("curve", "Courbe", "C", "Clic : ajouter un point · glisser un point : le déplacer · Maj+clic : insérer · "
                                         "Ctrl+clic sur un point : supprimer · Entrée : terminer"),
                ("measure", "Mesurer", "M", "Distance / diamètre / angle par clics sur les objets, ou trou en 1 clic · "
                                            "Échap : terminer"),
                ("move", "Déplacer l'objet", "T", "Glisser un objet : il suit la souris (plan de la vue ou axe "
                                                "imposé dans les options) · une annulation par geste"),
                ("rotate", "Tourner l'objet", "O", "Glisser horizontalement : rotation autour du centre de l'objet "
                                                 "(axe de la vue ou X / Y / Z) · Ctrl : par pas de 15°"),
                ("edit", "Édition (sommets / arêtes / faces)", "Tab",
                 "Sélection de sommets, arêtes ou faces et modification directe : G déplacer, E extruder, Suppr…")]:
            a = self._act(m, label, lambda _=False, k=key: self.set_tool(k), sc, ico=key, tip=tip)
            a.setCheckable(True)
            self.tool_group.addAction(a)
            A["tool_" + key] = a
        A["tool_nav"].setChecked(True)
        A["edit_grab"] = self._act(m, "Déplacer les éléments (G)", lambda: self.edit_action("grab"), "G", ico="grab",
                                   needs_obj=True, tip="Outil Édition : déplace la sélection à la souris")
        A["edit_extrude"] = self._act(m, "Extruder les faces (E)", lambda: self.edit_action("extrude"), "E",
                                      ico="extrude", needs_obj=True, tip="Outil Édition : extrude les faces sélectionnées")
        A["edit_fill"] = self._act(m, "Créer une face (F)", lambda: self.edit_action("fill"), "F", ico="fill_holes",
                                   needs_obj=True, tip="Outil Édition : face sur les sommets choisis (3 ou plus)")
        A["edit_bridge"] = self._act(m, "Pont entre deux bords", lambda: self.edit_action("bridge"), ico="bridge",
                                     needs_obj=True, tip="Outil Édition : relie deux suites d'arêtes par des faces")
        A["edit_addvert"] = self._act(m, "Ajouter un sommet (clic)", lambda: self.edit_action("addvert"), ico="add_vertex",
                                      needs_obj=True, tip="Outil Édition : le prochain clic sur la pièce ajoute un sommet")
        A["mask_from_sel"] = self._act(m, "Masquer la sélection", lambda: self.mask_action("from_sel"),
                                       needs_obj=True, ico="mask",
                                       tip="Sculpture : les faces sélectionnées deviennent protégées (grises)")
        A["mask_invert"] = self._act(m, "Inverser le masque", lambda: self.mask_action("invert"), needs_obj=True,
                                     ico="select_invert", tip="Sculpture : protège tout le reste")
        A["mask_clear"] = self._act(m, "Effacer le masque", lambda: self.mask_action("clear"), needs_obj=True,
                                    ico="an_clear", tip="Sculpture : plus aucune zone protégée")
        A["curve_done"] = self._act(m, "Terminer la courbe", lambda: self.doc.set_active_curve(None), "Return",
                                    ico="curve_done", tip="Le prochain clic avec l'outil Courbe commence une nouvelle courbe")
        m.addSeparator()
        A["select_all"] = self._act(m, "Tout sélectionner", lambda: self.edit_selection("all"), "Ctrl+A",
                                    needs_obj=True, ico="select_all")
        A["select_none"] = self._act(m, "Tout désélectionner", lambda: self.edit_selection("none"),
                                     "Ctrl+Shift+A", needs_obj=True, ico="select_none")
        A["select_invert"] = self._act(m, "Inverser la sélection", lambda: self.edit_selection("invert"),
                                       "Ctrl+Shift+I", needs_obj=True, ico="select_invert")
        A["grow"] = self._act(m, "Agrandir", lambda: self.edit_selection("grow"), "Ctrl++", needs_obj=True, ico="grow")
        A["shrink"] = self._act(m, "Réduire", lambda: self.edit_selection("shrink"), "Ctrl+-", needs_obj=True,
                                ico="shrink")
        A["select_near"] = self._act(m, "Près d'un objet…", lambda: self.edit_selection("near"), needs_obj=True,
                                     ico="linked", tip="Sélectionne les faces à moins d'une distance d'un autre objet "
                                                       "(ex. pied d'un ergot, zone de contact)")

        menus = {}
        for name in ("Modifier", "Courbes", "Maillage", "Remaillage", "Booléens", "Impression"):
            menus[name] = mb.addMenu(name)
        for op in REGISTRY.values():
            if op.menu not in menus:
                menus[op.menu] = mb.addMenu(op.menu)
            A[op.key] = self._act(menus[op.menu], op.label, lambda _=False, o=op: self.run_operation(o),
                                  needs_obj=True, tip=op.description, ico=op.key)

        A["marking"] = self._act(menus["Modifier"], "Marquage (image / texte)…", self.run_marking, "Ctrl+M",
                                 needs_obj=True, ico="marking",
                                 tip="Grave ou embosse un PNG / un texte. Placé sur la sélection, "
                                     "sinon au centre de la vue")

        menus["Impression"].clear()        # « Préparer » en tête, puis « Creuser »
        A["print_prep"] = self._act(menus["Impression"], "Préparer l'impression (orientation, surplombs)…",
                                    self.run_print_prep, "Ctrl+P", needs_obj=True, ico="print_prep",
                                    tip="Orientation automatique (le moins de support), surplombs colorés, "
                                        "taille du plateau, volume de matière")
        menus["Impression"].addAction(A["print_hollow"])
        A["slicer"] = self._act(menus["Impression"], "Ouvrir dans le trancheur (PrusaSlicer…)", self.open_in_slicer,
                                "Ctrl+Shift+P", needs_obj=True, ico="slicer",
                                tip="Exporte les objets visibles en 3MF et les ouvre dans le trancheur (supports, "
                                    "réglages d'impression). Trancheur : Paramètres › Impression")
        mo = mb.addMenu("Orthoprothèse")
        A["wizard"] = self._act(mo, "Assistant d’orthoprothèse…", self.open_wizard, ico="wizard",
                                tip="Étape par étape : import, nettoyage, alignement, rectification, épaisseur, export")
        A["rectify"] = self._act(mo, "Rectification par zones…", self.run_rectify, "Ctrl+Shift+R", needs_obj=True,
                                 ico="rectify", tip="Grossir / rétrécir des zones en % (radial) ou en mm, "
                                                    "avec transition douce")
        mo.addSeparator()
        A["library"] = self._act(mo, "Bibliothèque de formes et modèles…", self.open_library, "Ctrl+Shift+B",
                                 ico="library", tip="Formes paramétriques (base, pièces pratiques, orthoprothèse) "
                                                    "et vos modèles enregistrés")
        A["library_add"] = self._act(mo, "Ajouter l'objet actif à la bibliothèque…", self.add_to_library,
                                     needs_obj=True, ico="library_add",
                                     tip="Enregistre l'objet dans « Mes modèles », réutilisable dans tout projet")
        A["align"] = self._act(menus["Modifier"], "Aligner sur un autre objet…", self.run_align, "Ctrl+L",
                               needs_obj=True, ico="align",
                               tip="Par axes de trous, points caractéristiques ou recalage des surfaces (ICP)")

        m = mb.addMenu("&CAO")
        A["sketch"] = self._act(m, "Nouvelle esquisse…", lambda: self.new_sketch(None), "Ctrl+K", ico="sketch",
                                tip="Atelier CAO : esquisse paramétrique (contraintes, cotes) sur un plan ou sur la "
                                    "face cliquée")
        A["sketch_face"] = self._act(m, "Esquisse sur la face (cliquée ou sélectionnée)", lambda: self.sketch_on_face(),
                                     "Ctrl+Shift+F", ico="sketch_new")
        A["sketch_edit"] = self._act(m, "Modifier l'esquisse choisie", lambda: self.edit_sketch(None), ico="edit")
        m.addSeparator()
        from .core.cad import FEATURES
        for key, ico in [("extrude", "cad_extrude"), ("pocket", "cad_pocket"), ("revolve", "cad_revolve"),
                         ("groove", "cad_groove")]:
            A["cad_" + key] = self._act(m, FEATURES[key] + "…", lambda _=False, k=key: self.run_feature(k, None),
                                        ico=ico)
        A["cad_hole"] = self._act(m, "Perçage…", lambda: self.run_hole(None), ico="cad_hole",
                                  tip="Trous aux points de l'esquisse : simple, lamage, fraisage, taraudé (M2–M20)")
        m.addSeparator()
        A["cad_fillet"] = self._act(m, "Congé 3D…", lambda: self.run_modifier("fillet"), ico="cad_fillet",
                                    tip="Arrondit les arêtes cliquées d'une pièce CAO (rayon exact)")
        A["cad_chamfer"] = self._act(m, "Chanfrein 3D…", lambda: self.run_modifier("chamfer"), ico="cad_chamfer",
                                     tip="Chanfreine les arêtes cliquées d'une pièce CAO")
        A["cad_shell"] = self._act(m, "Coque…", lambda: self.run_modifier("shell"), ico="cad_shell",
                                   tip="Évide la pièce en gardant une épaisseur ; les faces cliquées sont ouvertes")
        A["cad_pattern"] = self._act(m, "Répétition / symétrie 3D…", lambda: self.run_pattern(), ico="cad_pattern",
                                     tip="Copies de fonctions (trous, bossages…) en ligne, grille, cercle ou symétrie")
        m.addSeparator()
        A["cad_plane"] = self._act(m, "Plan de construction…", self.new_plane, ico="cad_plane",
                                   tip="Plan décalé, incliné, par 3 points ou sur une face : support d'esquisses")
        A["cad_vars"] = self._act(m, "Variables de conception…", self.open_variables, "Ctrl+Alt+V", ico="cad_vars",
                                  tip="Dimensions nommées (L, e…) utilisables dans les cotes et les fonctions")
        m.addSeparator()
        A["cad_dxf_in"] = self._act(m, "Importer un DXF (nouvelle esquisse)…", self.import_dxf_sketch,
                                    ico="cad_dxf", tip="Dessin 2D (LibreCAD, AutoCAD, Inkscape…) -> esquisse "
                                                       "contraignable, prête à extruder")
        A["cad_dxf_out"] = self._act(m, "Exporter l'esquisse en DXF…", self.export_dxf_sketch, ico="export_stl",
                                     tip="Esquisse choisie -> DXF R12 (découpe laser, fraisage, autre CAO)")
        A["cad_mass"] = self._act(m, "Propriétés de masse…", self.open_mass, "Ctrl+Alt+M", needs_obj=True,
                                  ico="cad_mass", tip="Matière, masse, centre de gravité, inertie")
        A["cad_drawing"] = self._act(m, "Mise en plan (PDF / DXF)…", self.open_drawing, "Ctrl+Alt+P",
                                     needs_obj=True, ico="cad_drawing",
                                     tip="Vues de face, dessus, gauche et isométrique, cotes, cartouche")
        A["cad_asm"] = self._act(m, "Assemblage (contraintes)…", self.open_assembly, ico="cad_asm",
                                 tip="Plaquer, aligner, axes confondus entre pièces ; export STEP de l'ensemble")
        A["cad_bom"] = self._act(m, "Nomenclature…", self.open_bom, ico="cad_bom",
                                 tip="Liste des pièces visibles : quantités, matières, masses (CSV)")
        m.addSeparator()
        self._act(m, "Ancien outil « esquisse rapide »…", self.run_sketch)

        m = mb.addMenu("&Analyse")
        A["an_sections"] = self._act(m, "Analyse par sections…", self.run_sections, "Ctrl+Shift+K", needs_obj=True,
                                     ico="an_sections", tip="Aire, périmètre et étendue des coupes le long d'un axe")
        A["an_interf"] = self._act(m, "Interférences / jeu entre 2 objets…", self.run_interference, "Ctrl+Shift+J",
                                   needs_obj=True, ico="an_interf",
                                   tip="Volume commun (affiché en rouge) ou jeu minimal s'ils ne se touchent pas")
        A["an_compare"] = self._act(m, "Comparer à une référence (rapport)…", self.run_compare, "Ctrl+Shift+Q",
                                    needs_obj=True, ico="an_compare",
                                    tip="Écarts colorés selon une tolérance, statistiques et rapport PDF "
                                        "(contrôle d'un scan ou d'une pièce imprimée face à la CAO)")
        A["an_dist"] = self._act(m, "Carte des distances…", self.run_distance_map, needs_obj=True, ico="an_dist",
                                 tip="Colore l'objet actif selon sa distance à un autre objet "
                                     "(rouge = pénètre, bleu = écarté)")
        m.addSeparator()
        A["an_diag"] = self._act(m, "Diagnostic du maillage…", self.run_diagnostic, "Ctrl+Shift+D", needs_obj=True,
                                 ico="an_diag", tip="Trous, non-manifold, normales, doublons, auto-intersections, "
                                                    "parois fines : montrés sur la pièce, réparés en un clic")
        A["an_thick"] = self._act(m, "Épaisseur de paroi…", self.run_thickness, "Ctrl+Shift+T", needs_obj=True,
                                  ico="an_thick", tip="Colore la pièce selon l'épaisseur locale "
                                                      "(rouge = sous le minimum)")
        A["an_shapes"] = self._act(m, "Reconnaître les formes…", self.run_shapes, needs_obj=True,
                                   ico="an_shapes", tip="Colore la pièce par forme reconnue (plan, cylindre, "
                                                        "cône, sphère, tore) et donne les diamètres : ce que l'export "
                                                        "STEP « Formes exactes » écrira")
        A["dim_keep"] = self._act(m, "Garder la cote mesurée", self.keep_dim, "Ctrl+Shift+M", ico="dim_keep",
                                  tip="Outil Mesurer : garde la dernière mesure comme cote, rattachée à l'objet "
                                      "(onglet Cotes : liste, CSV)")
        m.addSeparator()
        A["an_clear"] = self._act(m, "Effacer l'analyse", self.viewport.clear_analysis, ico="an_clear")

        m = mb.addMenu("&Affichage")
        A["fit"] = self._act(m, "Tout afficher", self.viewport.fit_all, "F", ico="fit")
        for label, view, key, ico in [("Vue de dessus", "xy", "7", "view_top"), ("Vue de face", "xz", "1", "view_front"),
                                      ("Vue de côté", "yz", "3", "view_side"),
                                      ("Vue isométrique", "isometric", "0", "view_iso")]:
            A[ico] = self._act(m, label, lambda _=False, v=view: self.viewport.set_view(v, animate=True), key, ico=ico)
        m.addSeparator()
        A["grid"] = self._act(m, "Grille au sol", self.toggle_grid, "Ctrl+Shift+G", ico="grid",
                              tip="Grille sur Z = 0, graduée en mm ; le pas suit le zoom (1, 10, 100 mm…)")
        A["bed"] = self._act(m, "Plateau d'impression", self.toggle_bed, ico="bed",
                             tip="Rectangle aux dimensions de l'imprimante (Impression › Préparer), centré sur "
                                 "l'origine : la pièce tient-elle ?")
        A["dims"] = self._act(m, "Afficher les cotes", self.toggle_dims, ico="dims",
                              tip="Cotes gardées avec l'outil Mesurer (« Garder la cote »), affichées dans la vue")
        A["viewcube"] = self._act(m, "Cube de vue", self.toggle_viewcube, ico="viewcube",
                                  tip="Cube d'orientation en haut à droite : clic sur une face, une arête ou un coin")
        for k in ("grid", "bed", "dims", "viewcube"):
            A[k].setCheckable(True)
        m.addSeparator()
        from .viewer.transform_tool import DISPLAY_MODES
        self.disp_group = QActionGroup(self)
        for i, (key, label) in enumerate(DISPLAY_MODES):
            a = self._act(m, label, lambda _=False, k=key: self.set_display_mode(k), f"Alt+{i + 1}", ico="disp_" + key)
            a.setCheckable(True)
            self.disp_group.addAction(a)
            A["disp_" + key] = a
        A["disp_solid"].setChecked(True)
        A["projection"] = self._act(m, "Projection orthogonale", self.toggle_projection, "5", ico="projection",
                                    tip="Bascule perspective / orthogonale (sans déformation, pour mesurer à l'œil)")
        A["projection"].setCheckable(True)

        m = mb.addMenu("Ai&de")
        self.help_menu = m
        A["tour"] = self._act(m, "Visite guidée", self.start_tour, ico="tour",
                              tip="Les 5 endroits à connaître : ruban, vue et souris, Scène, Historique, Aide")
        self._act(m, "Ouvrir le dossier des journaux", self.open_log_dir,
                  tip="Journal des calculs et des erreurs (utile pour comprendre un problème)")
        m.addSeparator()
        A["about"] = self._act(m, "À propos d'Atlas-Fab…", self.open_about, ico="about")

    def open_log_dir(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from .log import log_dir
        d = log_dir()
        d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def _toolbar(self, name: str, area=Qt.TopToolBarArea) -> QToolBar:
        tb = QToolBar(name, self)
        tb.setObjectName(name)
        tb.setIconSize(QSize(22, 22))
        tb.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.addToolBar(area, tb)
        return tb

    def _build_toolbars(self):
        A = self.a
        # ruban à onglets (une seule rangée de commandes, libellées) ; navigation, vues et coupe sont dans la
        # barre intégrée à la vue 3D — plus de doublons
        from .ui.ribbon import Ribbon, apply_short_labels, _button
        apply_short_labels(A)
        A["settings"] = self._act(None, "Paramètres…", self.open_settings, "Ctrl+,", ico="settings",
                                  tip="Souris, affichage, panneaux, sauvegarde automatique, annulation")
        A["help"] = self._act(None, "Aide", self.open_help, "F1", ico="help", tip="Guide d'Atlas-Fab et raccourcis")
        self.main_menu.addSeparator()
        self.main_menu.addAction(A["settings"])
        self.main_menu.addAction(A["help"])

        # bloc « Vue » à droite du ruban, présent sur tous les onglets : la vue 3D garde toute la hauteur
        view = QWidget()
        vl = QVBoxLayout(view)
        vl.setContentsMargins(4, 0, 4, 0)
        vl.setSpacing(1)
        row = QHBoxLayout()
        row.setSpacing(0)
        for k in ("tool_nav", "tool_move", "tool_rotate", "tool_measure", None, "disp_solid", "disp_edges",
                  "disp_wire", "disp_xray", "projection", None, "fit", "view_iso", None, "grid", "dims"):
            if k is None:
                row.addSpacing(8)
            else:
                row.addWidget(_button(A[k], text=False))
        vl.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.sec_on = QCheckBox("Coupe")
        self.sec_on.setIcon(icon("section"))
        self.sec_axis = QComboBox()
        self.sec_axis.addItems(["X", "Y", "Z"])
        self.sec_axis.setCurrentIndex(2)
        self.sec_slider = QSlider(Qt.Horizontal)
        self.sec_slider.setRange(0, 1000)
        self.sec_slider.setValue(500)
        self.sec_slider.setFixedWidth(130)
        self.sec_flip = QCheckBox("Inverser")
        for w in (self.sec_on, self.sec_axis, self.sec_slider, self.sec_flip):
            row.addWidget(w)
        self._sec_row = row
        self._view_keys = ("tool_nav", "tool_move", "tool_rotate", "tool_measure", None, "disp_solid", "disp_edges",
                           "disp_wire", "disp_xray", "projection", None, "fit", "view_iso", None, "grid", "dims")
        vl.addLayout(row)
        cap = QLabel("Vue")
        cap.setAlignment(Qt.AlignCenter)
        cap.setStyleSheet("color: #8a8a96; font-size: 8pt;")
        vl.addWidget(cap)
        self.sec_lbl = QLabel()                 # position de coupe : dans la barre d'état
        self.sec_lbl.setStyleSheet("color: #b9b0f0;")

        self.ribbon = Ribbon(A, self.main_menu, quick=[A["save"], A["undo"], A["redo"], A["settings"], A["help"]],
                             right=view, parent=self)
        self.ribbon.setCurrentIndex(int(self.settings.value("ui/ribbon_tab", 0)))
        self.ribbon.currentChanged.connect(lambda i: self.settings.setValue("ui/ribbon_tab", i))
        tb = QToolBar("Ruban", self)
        self.menuBar().hide()
        tb.setObjectName("Ruban")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setStyleSheet("QToolBar { border: none; padding: 0; spacing: 0; }")
        tb.addWidget(self.ribbon)
        self.addToolBar(Qt.TopToolBarArea, tb)

        self._sec_info = ""

        def info(text):
            self._sec_info = text

        self.viewport.sectionInfo.connect(info)

        def apply(*_):
            self.viewport.set_section(self.sec_on.isChecked(), self.sec_axis.currentIndex(),
                                      self.sec_slider.value() / 1000, self.sec_flip.isChecked())
            self.sec_lbl.setText(f"  {'XYZ'[self.sec_axis.currentIndex()]} = "
                                 f"{self.viewport.section_position():.2f} mm   {self._sec_info}"
                                 if self.sec_on.isChecked() else "")
            on = self.sec_on.isChecked()
            self._sec_badge.setText(f"✂ Coupe active ({'XYZ'[self.sec_axis.currentIndex()]} = "
                                    f"{self.viewport.section_position():.1f} mm) · cliquer pour l'enlever")
            self._sec_badge.setVisible(on)

        from PySide6.QtWidgets import QPushButton as _QPB
        self._sec_badge = _QPB()
        self._sec_badge.setToolTip("La vue en coupe cache une partie des pièces. Cliquez pour la désactiver "
                                   "(ruban Vue › Coupe).")
        self._sec_badge.setStyleSheet("QPushButton { background: #c0392b; color: white; font-weight: bold; "
                                      "border-radius: 4px; padding: 2px 10px; }")
        self._sec_badge.clicked.connect(lambda: self.sec_on.setChecked(False))
        self._sec_badge.hide()
        self.statusBar().addPermanentWidget(self._sec_badge)

        self.sec_on.toggled.connect(apply)
        self.sec_axis.currentIndexChanged.connect(apply)
        self.sec_slider.valueChanged.connect(apply)
        self.sec_flip.toggled.connect(apply)

    def _update_actions(self):
        obj = self.doc.active
        for a in self.findChildren(QAction):
            if a.data() == "needs_obj":
                a.setEnabled(obj is not None)
        self.a["undo"].setEnabled(self.doc.can_undo())
        self.a["redo"].setEnabled(self.doc.can_redo())
        n = obj.selected_count() if obj else 0
        for k in ("delete_faces", "extract_faces", "select_none", "grow", "shrink"):
            self.a[k].setEnabled(n > 0)
        self.sel_label.setText(f"Sélection : {nb(n)} / {nb(obj.mesh.n_faces)} faces  ".replace(",", " ")
                               if obj is not None and n else "")

    def _update_title(self):
        name = self.project_path.stem if self.project_path else "Sans titre"
        self.setWindowTitle(f"{'● ' if self.doc.modified else ''}{name} — Atlas-Fab {__version__}")

    # ================================================================ sélection
    def set_tool(self, tool: str):
        self.viewport.set_tool(tool)
        self.panel.set_curve_tool(tool == "curve")
        if "tool_" + tool in self.a:
            self.a["tool_" + tool].setChecked(True)
        elif self.tool_group.checkedAction() is not None:
            self.tool_group.setExclusive(False)
            self.tool_group.checkedAction().setChecked(False)
            self.tool_group.setExclusive(True)
        hints = {"nav": "Navigation : clic gauche choisit l'objet et la face · clic droit : déplacer · molette + clic droit : tourner", "brush": "Pinceau : clic gauche peint, Ctrl retire, molette + clic droit : tourner la vue",
                 "region": "Zone lisse : clic gauche ajoute la zone, Ctrl retire, molette + clic droit : tourner la vue",
                 "measure": "Mesure : cliquez les points sur les objets (molette + clic droit : tourner la vue)",
                 "curve": "Courbe : clic ajoute un point, glisser déplace, Maj+clic insère, Ctrl+clic supprime, "
                          "Entrée termine, molette + clic droit : tourner la vue",
                 "align": "Aligner : cliquez dans la vue (paroi des trous, points ou cible) puis « Aligner »",
                 "move": "Déplacer : glisser un objet (axe et pas d'aimantation dans les options)",
                 "rotate": "Tourner : glisser horizontalement (Ctrl : pas de 15°)",
                 "edit": "Édition : clic sélectionne (Ctrl/Maj ajoute, Alt retire), glisser = rectangle, G déplace, "
                         "E extrude, Suppr supprime, molette + clic droit : tourner la vue"}
        self.statusBar().showMessage(hints[tool])
        if hasattr(self, "tool_panel"):
            from .ui.tool_panel import TITLES
            self.tool_panel.show_tool(tool)
            self.tool_dock.setWindowTitle(f"Options : {TITLES.get(tool, tool)}")
            self.tool_compact.refresh()            # boutons en icônes seules si le panneau est étroit
            self._fit_tool_dock()
            # panneau d'options : seulement pour les outils qui en ont (Navigation : la vue prend toute la place)
            if self.settings.value("ui/options_panel", "auto") == "always" or tool != "nav":
                self.tool_dock.show()
            else:
                self.tool_dock.hide()

    def _fit_tool_dock(self):
        """Le panneau d'options n'est jamais plus étroit que son contenu (sinon texte et boutons coupés à droite)."""
        self.tool_panel.adjustSize()
        need = (self.tool_panel.minimumSizeHint().width()
                + self.tool_scroll.verticalScrollBar().sizeHint().width() + 4)
        self.tool_scroll.setMinimumWidth(need)
        if self.tool_dock.isVisible() and not self.tool_dock.isFloating() and self.tool_dock.width() < need:
            self.resizeDocks([self.tool_dock], [need], Qt.Horizontal)

    def _measure_mode_changed(self, mode: str):
        self.viewport.measure_mode = mode
        self.viewport.clear_measure()
        if self.viewport.tool != "measure":
            self.set_tool("measure")

    def _show_measure(self, text: str):
        self.statusBar().showMessage(text)
        self.measure_label.setText(text if len(text) < 90 else text[:87] + "…")
        self.measure_label.setToolTip(text)

    def edit_selection(self, action: str):
        obj = self.doc.active
        if obj is None:
            return
        cur = obj.selection if obj.selection is not None else np.zeros(obj.mesh.n_faces, bool)
        if action == "near":
            return self._select_near(obj, cur)
        new = {"all": lambda: np.ones(obj.mesh.n_faces, bool),
               "none": lambda: None,
               "invert": lambda: ~cur,
               "grow": lambda: sel.grow(obj.mesh, cur),
               "shrink": lambda: sel.shrink(obj.mesh, cur)}[action]()
        self.doc.set_selection(obj, new)

    def _select_near(self, obj, cur):
        from .ui.edit_panel import ValuesDialog, spin
        others = [o for o in self.doc.objects if o is not obj]
        if not others:
            QMessageBox.information(self, "Atlas-Fab", "Il faut un deuxième objet : les faces proches de lui seront "
                                                       "sélectionnées.")
            return
        box = QComboBox()
        for o in others:
            box.addItem(o.name, o.id)
        mode = QComboBox()
        mode.addItems(["Remplacer la sélection", "Ajouter à la sélection", "Retirer de la sélection"])
        d = ValuesDialog("Sélectionner près d'un objet", [("obj", "Objet", box), ("d", "Distance", spin(0.0, 1e4, 0.5)),
                                                          ("mode", "Sélection", mode)], self)
        if d.exec() != QDialog.Accepted:
            return
        other = self.doc.get(box.currentData())
        if other is None:
            return
        m = sel.near_object(obj.world_mesh(), other.world_mesh(), d.value("d"))
        m = {0: m, 1: cur | m, 2: cur & ~m}[mode.currentIndex()]
        self.doc.set_selection(obj, m)
        self.statusBar().showMessage(f"{int(m.sum())} faces sélectionnées près de « {other.name} ».")

    # ================================================================ projet
    def restore_autosave(self, path, original, after=None):
        """Recharge la sauvegarde automatique d'une session plantée ; le projet reste « modifié »."""
        def done(result, seconds):
            objects, active, view = result
            self.doc.clear()
            for o in objects:
                self.doc.add(o, undoable=False)
            if active is not None and active < len(objects):
                self.doc.set_active(objects[active])
            self._apply_view(view)
            self.doc.clear_history()
            self.project_path = Path(original) if original else None
            self.doc.set_modified(True)
            self._update_title()
            self._update_actions()
            self.statusBar().showMessage(f"Travail récupéré : {len(objects)} objet(s) — pensez à enregistrer (Ctrl+S)",
                                         15000)
            if after:
                after()

        self.tasks.run("Récupération de la sauvegarde automatique…", lambda: project.load(path), done, self._error)

    def maybe_save(self) -> bool:
        """True si on peut abandonner le projet courant."""
        if not self.doc.modified or not self.doc.objects:
            return True
        r = QMessageBox.question(self, "Atlas-Fab", "Enregistrer les modifications du projet ?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save_project(blocking=True)
        return r == QMessageBox.Discard

    def new_project(self):
        if not self.maybe_save():
            return
        self.doc.clear()
        self.project_path = None
        self._update_title()

    def open_dialog(self):
        if not self.maybe_save():
            return
        start = self.settings.value("last_dir", str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir un projet", start,
                                              f"{project.FILE_FILTER};;Tous les fichiers 3D (*.atlas *.stl *.step *.stp *.obj *.ply *.3mf)")
        if path:
            if Path(path).suffix.lower() == project.EXTENSION:
                self.open_project(path)
            else:
                self.import_files([path])

    def open_project(self, path: str | Path):
        path = Path(path)

        def done(result, seconds):
            objects, active, view = result
            self.doc.clear()
            for o in objects:
                self.doc.add(o, undoable=False)
            if active is not None and active < len(objects):
                self.doc.set_active(objects[active])
            self._apply_view(view)
            self.doc.clear_history()
            self.doc.set_modified(False)
            self.project_path = path
            self._add_recent(path)
            self._update_title()
            self._update_actions()
            self.statusBar().showMessage(f"Projet ouvert : {path.name} · {len(objects)} objet(s) · {seconds:.2f} s")

        self.tasks.run(f"Ouverture de {path.name}…", lambda: project.load(path), done, self._error)

    def save_project(self, blocking: bool = False) -> bool:
        if self.project_path is None:
            return self.save_project_as(blocking)
        path = self.project_path
        objects, active, view = list(self.doc.objects), self.doc.active, self._view_state()

        if blocking:  # fermeture de l'appli : on attend la fin de l'écriture
            try:
                project.save(path, objects, active, view)
            except Exception as exc:  # noqa: BLE001
                self._error(str(exc), "")
                return False
            self.doc.set_modified(False)
            return True

        def done(p, seconds):
            self.doc.set_modified(False)
            self._add_recent(p)
            self.statusBar().showMessage(f"Projet enregistré : {p} · {seconds:.2f} s")

        self.tasks.run(f"Enregistrement de {path.name}…", lambda: project.save(path, objects, active, view),
                       done, self._error)
        return True

    def save_project_as(self, blocking: bool = False) -> bool:
        start = str(self.project_path or Path(self.settings.value("last_dir", str(Path.home()))) / "projet.atlas")
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le projet", start, project.FILE_FILTER)
        if not path:
            return False
        p = Path(path)
        if p.suffix.lower() != project.EXTENSION:
            p = p.with_suffix(project.EXTENSION)
        self.project_path = p
        self.settings.setValue("last_dir", str(p.parent))
        self._update_title()
        return self.save_project(blocking)

    def _view_state(self) -> dict:
        cam = self.viewport.camera
        return dict(background=self.viewport.bg_color, camera=dict(
            position=list(cam.GetPosition()), focal_point=list(cam.GetFocalPoint()),
            view_up=list(cam.GetViewUp()), view_angle=cam.GetViewAngle()),
            sketches=[sk.to_dict() for sk in self.doc.sketches], features=list(self.doc.features),
            params=[dict(r) for r in self.doc.params], planes=[dict(q) for q in self.doc.planes],
            mates=self._mates_out())

    def _mates_out(self) -> list:
        """Contraintes d'assemblage, pièces repérées par leur rang (les id changent au rechargement)."""
        import copy as _c
        idx = {o.id: i for i, o in enumerate(self.doc.objects)}
        out = []
        for m in self.doc.mates:
            if m["a"]["obj"] in idx and m["b"]["obj"] in idx:
                d = _c.deepcopy(m)
                d["a"]["obj"], d["b"]["obj"] = idx[m["a"]["obj"]], idx[m["b"]["obj"]]
                out.append(d)
        return out

    def _apply_view(self, view: dict):
        from .core.cad import SketchObject
        self.doc.sketches = [SketchObject.from_dict(d) for d in view.get("sketches", [])]
        self.doc.features = list(view.get("features", []))
        self.doc.params = [dict(r) for r in view.get("params", [])]
        self.doc.planes = [dict(q) for q in view.get("planes", [])]
        self.doc.mates = []
        for d in view.get("mates", []):
            try:
                d["a"]["obj"] = self.doc.objects[d["a"]["obj"]].id
                d["b"]["obj"] = self.doc.objects[d["b"]["obj"]].id
                self.doc.mates.append(d)
            except (IndexError, KeyError, TypeError):
                pass
        self.doc.sketchesChanged.emit()
        self.draw_planes()
        if view.get("background"):
            self.viewport.set_background_color(view["background"])
        cam = view.get("camera")
        if cam:
            c = self.viewport.camera
            c.SetPosition(*cam["position"])
            c.SetFocalPoint(*cam["focal_point"])
            c.SetViewUp(*cam["view_up"])
            self.viewport.renderer.ResetCameraClippingRange()
            self.viewport.render()
        else:
            self.viewport.fit_all()

    def _add_recent(self, path: Path):
        items = [p for p in (self.settings.value("recent") or []) if p != str(path)]
        items.insert(0, str(path))
        self.settings.setValue("recent", items[:MAX_RECENT])
        self._refresh_recent()

    def _refresh_recent(self):
        self.recent_menu.clear()
        items = [p for p in (self.settings.value("recent") or []) if Path(p).exists()]
        for p in items:
            self.recent_menu.addAction(Path(p).name, lambda p=p: self.maybe_save() and self.open_project(p))
        self.recent_menu.setEnabled(bool(items))

    # ================================================================ import / export
    def import_dialog(self):
        start = self.settings.value("last_dir", str(Path.home()))
        paths, _ = QFileDialog.getOpenFileNames(self, "Importer", start, io.MESH_FILTER)
        if paths:
            self.settings.setValue("last_dir", str(Path(paths[0]).parent))
            self.import_files(paths)

    def import_files(self, paths: list[str]):
        paths = list(paths)
        if not paths:
            return
        path = paths.pop(0)

        def done(parts, seconds):
            unit, note = self._import_unit(path, parts)
            if unit is None:                    # import annulé au choix de l'unité
                self.import_files(paths)
                return
            from .core.formats import UNITS
            items = []
            for p in parts:
                u = p.unit or unit
                mesh = p.mesh
                if UNITS[u] != 1.0:
                    mesh = type(mesh)(mesh.vertices * UNITS[u], mesh.faces)
                name = Path(path).stem if len(parts) == 1 else f"{Path(path).stem} · {p.name}"
                items.append(dict(name=name, mesh=mesh, brep=p.brep if UNITS[u] == 1.0 else None, color=p.color))
            self._import_big(path, items, seconds, note, lambda: self.import_files(paths))

        self.tasks.run(f"Import de {Path(path).name}…", lambda: io.load_parts(path), done, self._error)

    def _import_big(self, path, items, seconds, note, then):
        """Très gros maillage : proposer de le simplifier avant de l'ajouter (Paramètres › Import)."""
        from .ui.settings_dialog import get as setting
        limit = setting(self.settings, "import/big_faces")
        big = [it for it in items if it["mesh"].n_faces > limit and it["brep"] is None]
        if not big:
            self._add_imported(path, items, seconds, note)
            then()
            return
        target = setting(self.settings, "import/big_target")
        tol = setting(self.settings, "import/big_tol")
        n = sum(it["mesh"].n_faces for it in big)
        box = QMessageBox(QMessageBox.Question, "Gros maillage",
                          f"« {Path(path).name} » compte {nb(n)} triangles : l'affichage et les calculs seront "
                          "lents.", parent=self)
        b_simpl = box.addButton(f"Simplifier à {nb(target)} triangles (écart max {f'{tol:g}'.replace('.', ',')} mm)",
                                QMessageBox.AcceptRole)
        box.addButton("Garder tel quel", QMessageBox.RejectRole)
        box.setDefaultButton(b_simpl)
        box.setInformativeText("La simplification ne dépasse pas l'écart maximal tant que c'est possible, puis "
                               "réduit jusqu'au nombre visé ; l'écart réel est indiqué ensuite. Réglages : "
                               "Paramètres › Import et unités.")
        box.exec()
        if box.clickedButton() is not b_simpl:
            self._add_imported(path, items, seconds, note)
            then()
            return
        from .core import bigmesh

        def job():
            return [bigmesh.reduce(it["mesh"], target, tol) if it in big else (it["mesh"], None) for it in items]

        def done(res, sec):
            infos = []
            for it, (m, info) in zip(items, res):
                it["mesh"] = m
                if info:
                    infos.append(info)
            extra = " · simplifié " + ", ".join(
                f"{nb(i['before'])} → {nb(i['after'])} triangles (écart max mesuré {f"{i['deviation']:.3f}".replace('.', ',')} mm)"
                for i in infos)
            self._add_imported(path, items, seconds + sec, note + extra)
            then()

        def failed(msg, tb):
            self._error(msg, tb)
            self._add_imported(path, items, seconds, note)
            then()

        self.tasks.run(f"Simplification de {Path(path).name}…", job, done, failed)

    def _add_imported(self, path, items, seconds, note):
        n = 0
        with self.doc.labelled(f"Import · {Path(path).name}"), self.doc.group():
            for it in items:
                obj = SceneObject(name=it["name"], mesh=it["mesh"], source_brep=it["brep"])
                if it["color"]:
                    obj.color = it["color"]
                self.doc.add(obj)
                n += it["mesh"].n_faces
        self.statusBar().showMessage(
            f"Importé {Path(path).name}" + (f" · {len(items)} objets" if len(items) > 1 else "") +
            f" · {nb(n)} triangles · {seconds:.2f} s" + note, 20000)

    def _import_unit(self, path, parts):
        """Unité des fichiers qui n'en déclarent pas (STL / OBJ / PLY). Réglage Paramètres › Import ;
        en automatique, une taille invraisemblable en mm (< 0,5 mm ou > 20 m) fait demander."""
        from .core.formats import UNIT_NAMES, UNITS, guess_unit
        from .ui.settings_dialog import get as setting
        declared = [p.unit for p in parts if p.unit]
        if len(declared) == len(parts):
            u = declared[0]
            return u, (f" · unité du fichier : {UNIT_NAMES[u]} (converti en mm)" if u != "mm" else "")
        pref = setting(self.settings, "import/unit")
        if pref != "auto":
            return pref, (f" · lu en {UNIT_NAMES[pref]} (Paramètres)" if pref != "mm" else "")
        guess = guess_unit(parts[0].mesh)
        if guess is None:
            return "mm", ""
        size = np.ptp(parts[0].mesh.vertices, axis=0)
        items, keys = [], []
        for u in ("mm", "cm", "m", "in", "µm"):
            d = size * UNITS[u]
            items.append(f"{UNIT_NAMES[u]} → {d[0]:.4g} × {d[1]:.4g} × {d[2]:.4g} mm")
            keys.append(u)
        from PySide6.QtWidgets import QInputDialog
        choice, ok = QInputDialog.getItem(
            self, "Unité du fichier",
            f"« {Path(path).name} » ne précise pas son unité et mesure {size.max():.4g} dans sa plus grande "
            "dimension — peu probable en millimètres.\nDans quelle unité le fichier a-t-il été enregistré ?",
            items, keys.index(guess), False)
        if not ok:
            return None, ""
        u = keys[items.index(choice)]
        return u, (f" · lu en {UNIT_NAMES[u]}" if u != "mm" else "")

    def convert_units(self):
        """Corrige un objet importé dans la mauvaise unité (agrandit / réduit autour de l'origine)."""
        obj = self.doc.active
        if obj is None:
            return
        from PySide6.QtWidgets import QInputDialog
        from .core.formats import UNIT_NAMES, UNITS
        m = obj.world_mesh()
        size = np.ptp(m.vertices, axis=0)
        keys = ["cm", "m", "in", "µm", "mm"]
        items = []
        for u in keys:
            d = size * UNITS[u]
            items.append(f"Il était en {UNIT_NAMES[u]} → {d[0]:.4g} × {d[1]:.4g} × {d[2]:.4g} mm")
        choice, ok = QInputDialog.getItem(self, "Convertir les unités",
                                          f"{obj.name} mesure actuellement {size[0]:.4g} × {size[1]:.4g} × "
                                          f"{size[2]:.4g} (lu comme des mm).", items, 0, False)
        if not ok:
            return
        k = UNITS[keys[items.index(choice)]]
        if k == 1.0:
            return
        obj_new = self.doc.apply_result(obj, type(m)(m.vertices * k, m.faces), f"en {keys[items.index(choice)]}", False)
        self.statusBar().showMessage(f"{obj_new.name} : × {k:g}")

    def export_dialog(self, fmt: str):
        obj = self.doc.active
        if obj is None:
            return
        if fmt == "mesh":
            ext = self.settings.value("export/mesh_ext", ".3mf")
            filters = {".3mf": "3MF (*.3mf)", ".obj": "OBJ (*.obj)", ".ply": "PLY (*.ply)"}
            filt = ";;".join([filters[ext]] + [v for k, v in filters.items() if k != ext])
        else:
            ext = ".stl" if fmt == "stl" else ".step"
            filt = "STL (*.stl)" if fmt == "stl" else "STEP (*.step *.stp)"
        start = str(Path(self.settings.value("last_dir", str(Path.home()))) / f"{obj.name}{ext}")
        path, chosen = QFileDialog.getSaveFileName(self, f"Exporter {obj.name}", start, filt)
        if not path:
            return
        self.settings.setValue("last_dir", str(Path(path).parent))
        if fmt in ("stl", "mesh"):
            if fmt == "mesh":
                if Path(path).suffix.lower() not in (".3mf", ".obj", ".ply"):
                    path = str(Path(path).with_suffix(re.search(r"\*(\.\w+)", chosen).group(1)))
                self.settings.setValue("export/mesh_ext", Path(path).suffix.lower())
            self._export_parts(obj, path)
            return
        mesh = obj.world_mesh()
        brep = obj.source_brep
        if fmt == "step" and brep is None and mesh.n_faces > 200_000:
            if QMessageBox.question(self, "Atlas-Fab", f"{nb(mesh.n_faces)} triangles → fichier STEP très lourd.\n"
                                    "Annuler pour simplifier d'abord ?") == QMessageBox.Yes:
                return
        matrix = obj.matrix() if obj.has_transform() else None
        mode, sharp, fit_tol = None, 30.0, None
        if fmt == "step" and brep is None:
            choice = self._step_mode_dialog(mesh)
            if choice is None:
                return
            mode, sharp, fit_tol = choice

        def job():
            if mode in (1, 2, 3):
                # conversion en surfaces dans un processus à part : un plantage d'OpenCASCADE n'emporte pas Atlas-Fab
                from .core.step_worker import convert_isolated
                return convert_isolated(mesh, path, mode, sharp, fit_tol)
            b = io.transform_brep(brep, matrix) if (brep is not None and matrix is not None) else brep
            io.save(path, mesh, b)
            return ""

        self.tasks.run(f"Export de {Path(path).name}…", job,
                       lambda r, s: self.statusBar().showMessage(
                           f"Exporté {path} · {s:.2f} s" + (f" · {r}" if r else ""), 15000), self._error)

    def _export_parts(self, obj, path):
        """STL / 3MF / OBJ / PLY : l'objet actif, ou tous les objets visibles en un seul fichier."""
        from .core.formats import Part
        visible = [o for o in self.doc.objects if o.visible]
        objs = [obj]
        if len(visible) > 1:
            box = QMessageBox(QMessageBox.Question, "Exporter", f"{len(visible)} objets sont visibles.",
                              parent=self)
            b_one = box.addButton(f"Seulement « {obj.name} »", QMessageBox.AcceptRole)
            b_all = box.addButton(f"Les {len(visible)} objets visibles", QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Cancel)
            box.setInformativeText("3MF et OBJ gardent chaque objet séparé (avec sa couleur) ; "
                                   "STL et PLY les réunissent en un seul maillage.")
            box.exec()
            if box.clickedButton() not in (b_one, b_all):
                return
            if box.clickedButton() is b_all:
                objs = visible
        parts = [Part(o.name, o.world_mesh(), o.color) for o in objs]
        n = sum(p.mesh.n_faces for p in parts)
        self.tasks.run(f"Export de {Path(path).name}…", lambda: io.save_parts(path, parts),
                       lambda r, s: self.statusBar().showMessage(
                           f"Exporté {path} · {len(parts)} objet(s) · {nb(n)} triangles · {s:.2f} s", 15000),
                       self._error)

    def _step_mode_dialog(self, mesh):
        """Choix de la conversion maillage -> STEP. Renvoie (mode, angle arêtes vives, tolérance formes) ou None."""
        from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel
        from .core.step_export import MODES
        dlg = QDialog(self)
        dlg.setWindowTitle("Export STEP")
        form = QFormLayout(dlg)
        info = QLabel(f"Cet objet est un maillage ({nb(mesh.n_faces)} triangles), sans B-rep d'origine. "
                      "Choisissez comment le convertir en surfaces pour la CAO :")
        info.setWordWrap(True)
        form.addRow(info)
        combo = QComboBox()
        combo.addItems(MODES)
        combo.setCurrentIndex(min(int(self.settings.value("step/mode", 3)), len(MODES) - 1))
        form.addRow("Conversion", combo)
        angle = QDoubleSpinBox()
        angle.setRange(5, 89)
        angle.setSuffix(" °")
        angle.setValue(float(self.settings.value("step/sharp", 30.0)))
        angle.setToolTip("Au-delà de cet angle entre faces voisines, l'arête est vive : elle sépare deux surfaces.")
        form.addRow("Arêtes vives à partir de", angle)
        size = float(np.linalg.norm(np.ptp(mesh.vertices, axis=0))) if mesh.n_vertices else 1.0
        ftol = QDoubleSpinBox()
        ftol.setRange(0.001, 5.0)
        ftol.setDecimals(3)
        ftol.setSingleStep(0.01)
        ftol.setSuffix(" mm")
        ftol.setValue(float(self.settings.value("step/fit_tol", max(0.01, round(2e-4 * size, 3)))))
        ftol.setToolTip("Écart maximal admis entre le maillage et un plan, cylindre, cône ou sphère reconnu.\n"
                        "Maillage issu de CAO : 0,01 à 0,02 mm. Scan ou pièce imprimée : 0,05 à 0,2 mm.")
        form.addRow("Tolérance des formes", ftol)
        help_ = QLabel("Formes exactes : les plans, perçages, alésages, chanfreins coniques, calottes et congés toriques sont "
                       "reconnus (diamètres arrondis s'ils sont à moins d'1/4 de la tolérance d'une cote ronde) "
                       "et écrits en vraies surfaces, éditables dans la CAO ; le reste en B-spline.\n"
                       "B-spline : chaque zone lisse devient une surface B-spline, les zones planes des plans "
                       "exacts ; une zone trop mal approchée (> 0,5 % de la taille) reste en facettes.")
        help_.setWordWrap(True)
        help_.setStyleSheet("color: gray")
        form.addRow(help_)
        def sync(i):
            angle.setEnabled(i >= 2)
            ftol.setEnabled(i == 3)
        sync(combo.currentIndex())
        combo.currentIndexChanged.connect(sync)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.Accepted:
            return None
        self.settings.setValue("step/mode", combo.currentIndex())
        self.settings.setValue("step/sharp", angle.value())
        self.settings.setValue("step/fit_tol", ftol.value())
        return combo.currentIndex(), angle.value(), ftol.value()

    # ================================================================ opérations
    def _op_context(self, op: Operation, target, rec=None, idmap=None, quiet=False):
        """Entrées d'une opération : sélection, courbe, point d'application. `rec` : celles d'une étape de
        l'historique (rejeu). Renvoie un dict, ou None (message déjà affiché, sauf quiet) / une chaîne d'erreur."""
        idmap = idmap or {}
        if rec is not None:
            sel_ = rec.get("selection")
            if sel_ is not None and len(sel_) != target.mesh.n_faces:
                return "la sélection de faces ne correspond plus à la pièce (nombre de faces changé)"
            curve_data = None
            if op.uses_curve:
                curve = next((c for c in target.curves if c.id == rec.get("curve_id")), None)
                if curve is None or len(curve.points) < 2:
                    return "la courbe utilisée n'existe plus"
                curve_data = self.viewport.curve_data(target, curve)
            return dict(selection=sel_, curve_data=curve_data, curve_id=rec.get("curve_id"),
                        placement=rec.get("placement"))
        selection = target.selection if op.uses_selection else None
        if op.requires_selection and selection is None:
            if not quiet:
                QMessageBox.information(self, "Atlas-Fab", "Sélectionnez d'abord des faces (pinceau B ou zone lisse R).")
            return None
        curve_data, curve_id = None, None
        if op.uses_curve:
            curve = self.doc.active_curve if self.doc.owner_of(self.doc.active_curve) is target else None
            if curve is None and len(target.curves) == 1:
                curve = target.curves[0]
            if curve is None or len(curve.points) < 2:
                if not quiet:
                    QMessageBox.information(self, "Atlas-Fab", "Dessinez d'abord une courbe sur cet objet (outil Courbe, "
                                            "touche C) et sélectionnez-la dans le panneau Courbes.")
                return None
            curve_data = self.viewport.curve_data(target, curve)
            curve_id = curve.id
        placement = None
        if op.uses_placement:
            placement = self._placement(target, target.world_mesh())
            if placement is None:
                if not quiet:
                    QMessageBox.information(self, "Atlas-Fab", "Orientez la vue pour que l'endroit visé soit au centre "
                                            "de l'écran (sur la pièce), ou sélectionnez une zone (R / B).")
                return None
        return dict(selection=None if selection is None else selection.copy(), curve_data=curve_data,
                    curve_id=curve_id, placement=placement)

    @staticmethod
    def _op_fn(op: Operation, mesh_a, ctx, params, other=None):
        if op.needs_second:
            if other is None:
                return None
            mesh_b = other.world_mesh()
            return lambda: run_locked(op.func, mesh_a, mesh_b, **params)
        if op.uses_curve:
            return lambda: run_locked(op.func, mesh_a, curve=ctx["curve_data"], **params)
        pl = ctx.get("placement")
        if pl is not None:
            return lambda: run_locked(op.func, mesh_a, center=pl["center"], view_dir=pl["view_dir"],
                                   surface_normal=pl["surf_normal"], **params)
        if op.uses_selection:
            return lambda: run_locked(op.func, mesh_a, selection=ctx["selection"], **params)
        return lambda: run_locked(op.func, mesh_a, **params)

    def run_operation(self, op: Operation, preset: dict | None = None, rec=None, on_applied=None,
                      on_cancel=None):
        """Dialogue de l'opération puis calcul. preset / rec : rejeu d'une étape de l'historique (réglages et
        entrées d'origine) ; on_applied(obj) est appelé une fois le résultat appliqué."""
        if getattr(self, "_region_pick_finish", None) is not None:
            self._region_pick_finish(True)           # choix de zone en cours : validé avant l'opération
        if op.key in ("bool_union", "bool_difference", "bool_intersection") and rec is None and preset is None:
            sel = self.panel.selected_objects()
            if len(sel) > 2:                         # plus de deux objets choisis dans la liste : tous ensemble
                return self.boolean_objects(op.key[5:], sel)
        target = self.doc.active
        if target is None:
            return
        if op.key == "curve_select_zone" and rec is None and preset is None:
            return self.pick_zone_between_curves(on_applied)      # tracés géodésiques, comme Silicast
        ctx = self._op_context(op, target, rec)
        if not isinstance(ctx, dict):
            if isinstance(ctx, str):
                QMessageBox.warning(self, "Atlas-Fab", f"Impossible de refaire cette étape : {ctx}.")
            if on_cancel:
                on_cancel()
            return
        selection, curve_data, placement = ctx["selection"], ctx["curve_data"], ctx["placement"]
        mesh_a = target.world_mesh()

        live_sel = op.live_selection and rec is None and preset is None and not op.quick

        def make_fn(params, other=None):
            if live_sel:                           # zone repeinte pendant le réglage : relue à chaque calcul
                sel_now = target.selection
                c2 = dict(ctx, selection=None if sel_now is None or not sel_now.any() else sel_now.copy())
                return self._op_fn(op, mesh_a, c2, params, other)
            return self._op_fn(op, mesh_a, ctx, params, other)

        if live_sel:
            self._prefill_live_selection(op, target, mesh_a)

        new_object, params, copy_curves, dlg = op.always_new, {}, False, None
        if preset is not None:
            from .ui import op_dialog as OD
            OD._last_values[op.key] = dict(preset.get("params", {}))
            OD._last_new_object[op.key] = bool(preset.get("new_object", False))
            new_object, params, copy_curves = preset.get("new_object", op.always_new), dict(preset.get("params", {})), \
                preset.get("copy_curves", False)
        if not op.quick:
            hints = {}
            if rec is not None:
                hints["Historique"] = "nouveaux réglages de cette étape ; les suivantes seront recalculées"
            if curve_data is not None:
                hints["Courbe"] = (f"{len(curve_data.controls)} points, {curve_data.length():.1f} mm, "
                                   f"{'fermée' if curve_data.closed else 'ouverte'}")
            if placement is not None:
                c = placement["center"]
                hints["Position"] = f"{placement['text']} : ({c[0]:.2f}, {c[1]:.2f}, {c[2]:.2f}) mm"
            if op.uses_selection:
                hints["Zone"] = (f"sélection ({nb(int(selection.sum()))} faces)".replace(",", " ")
                                 if selection is not None else "tout l'objet")
            if op.menu == "Remaillage":
                s = suggest_lengths(target.world_mesh())
                if s:
                    hints.update({"arête moy.": f"{s['mean']:.3f} mm", "max": f"{s['max']:.3f} mm",
                                  "STL": f"{target.world_mesh().stl_size_bytes() / 1e6:.2f} Mo"})
            from .ui.settings_dialog import get as setting
            dlg = OperationDialog(op, self.doc, target, self, hints or None, preview=make_fn,
                                  viewport=self.viewport, live=setting(self.settings, "ui/live_preview"))
            prev_tool = self.viewport.tool
            if live_sel:
                msg = self.statusBar().currentMessage()
                self.set_tool("brush")
                if msg.startswith(("Marche trouvée", "Pas de marche")):
                    self.statusBar().showMessage(msg)
                on_sel = (lambda o: dlg.selection_changed() if o is target else None)
                self.doc.selectionChanged.connect(on_sel)
            if rec is not None and rec.get("other") is not None and dlg.second is not None:
                k = dlg.second.findData(rec["other"])
                if k >= 0:
                    dlg.second.setCurrentIndex(k)
            elif dlg.second is not None:          # plusieurs objets sélectionnés : l'autre est pris d'office
                others = [o for o in self.panel.selected_objects(fallback=False) if o is not target]
                k = dlg.second.findData(others[0].id) if others else -1
                if k >= 0:
                    dlg.second.setCurrentIndex(k)
            accepted = self._exec_beside_view(dlg, keep_tools=live_sel)
            if live_sel:
                self.doc.selectionChanged.disconnect(on_sel)
                self.set_tool(prev_tool)
                sel_now = target.selection
                selection = None if sel_now is None or not sel_now.any() else sel_now.copy()
                ctx = dict(ctx, selection=selection)
            if not accepted:
                if on_cancel:
                    on_cancel()
                return
            params = dlg.values()
            new_object = op.always_new or dlg.new_object.isChecked()
            copy_curves = dlg.copy_curves.isChecked() and not dlg.copy_curves.isHidden()

        other = dlg.second_object() if (op.needs_second and dlg is not None) else None
        if op.needs_second and other is None and rec is not None:
            other = self.doc.get(rec.get("other"))
        fn = make_fn(params, other)
        if fn is None:
            if on_cancel:
                on_cancel()
            return
        recipe = dict(op=op.key, params=dict(params), new_object=new_object, copy_curves=copy_curves,
                      target=target.id, other=other.id if other is not None else None, selection=selection,
                      curve_id=ctx.get("curve_id"), placement=placement)

        def done(result, seconds):
            before = mesh_a.n_faces
            with self.doc.recipe(recipe):
                obj = self.doc.apply_result(target, result, op.short, new_object, copy_curves)
            recipe["created"] = list(self.doc.last_created)
            after = sum(m.n_faces for m in getattr(result, "meshes", [result]))
            extra = f" · sélection {nb(obj.selected_count())} faces" if obj.selection is not None else ""
            self.statusBar().showMessage(
                f"{op.label.rstrip('…')} : {nb(before)} → {nb(after)} triangles · {seconds:.2f} s → {obj.name}{extra}")
            if on_applied:
                on_applied(obj)

        def failed(msg, tb):
            self._error(msg, tb)
            if on_cancel:
                on_cancel()

        cached = dlg.cached_result(params) if dlg is not None else None
        if cached is not None:              # l'aperçu affiché est exactement le résultat : pas de recalcul
            done(*cached)
            return
        self.tasks.run(f"{op.label.rstrip('…')} en cours…", fn, done, failed)

    # ---------------------------------------------------------------- historique rejouable
    def replay_step(self, i: int):
        """Refaire l'étape i de l'historique avec d'autres réglages, puis recalculer les étapes suivantes."""
        rec = self.doc.step_recipe(i)
        if rec is None or rec.get("op") not in REGISTRY:
            QMessageBox.information(self, "Historique", "Cette étape n'est pas une opération réglable (retouche "
                                    "manuelle, déplacement, import…) : elle ne peut pas être refaite avec d'autres "
                                    "réglages. Un clic sur l'étape permet toujours d'y revenir.")
            return
        if self.tasks.busy:
            return
        doc = self.doc
        n_done = len(doc._undo)
        later = [doc.step_recipe(k) for k in range(i + 1, n_done)]
        labels = doc.history()[0][i + 1:n_done]
        doc.goto(i)
        saved = (list(doc._redo), list(doc._redo_lbl), list(doc._redo_meta))     # pour tout remettre
        start = len(doc._undo)

        def restore(msg=None):
            while len(doc._undo) > start:
                doc.undo()
            doc._redo[:], doc._redo_lbl[:], doc._redo_meta[:] = saved
            doc.goto(n_done)
            doc.historyChanged.emit()
            if msg:
                self.statusBar().showMessage(msg, 10000)

        target = doc.get(rec["target"])
        if target is None:
            restore("Étape impossible à refaire : l'objet n'existe plus.")
            return
        doc.set_active(target)
        idmap: dict[int, int] = {}

        def first_done(obj):
            for old, new in zip(rec.get("created") or [], doc.last_created):
                idmap[old] = new
            self._replay_rest(later, labels, 0, idmap, restore, start)

        self.run_operation(REGISTRY[rec["op"]], preset=rec, rec=rec, on_applied=first_done,
                           on_cancel=lambda: restore("Historique : rien n'a changé."))

    def _replay_rest(self, later, labels, k, idmap, restore, start):
        doc = self.doc
        if k >= len(later):
            self.statusBar().showMessage(f"Historique : étape refaite, {len(later)} étape(s) suivante(s) "
                                         "recalculée(s).", 10000)
            return
        rec = later[k]
        label = labels[k] if k < len(labels) else f"étape {k + 1}"

        def stop(reason):
            box = QMessageBox(QMessageBox.Warning, "Historique",
                              f"L'étape « {label} » n'a pas pu être recalculée : {reason}.", parent=self)
            box.setInformativeText(f"Les {k} étape(s) précédente(s) ont été recalculées ; "
                                   f"{len(later) - k} étape(s) ne sont pas rejouées.")
            keep = box.addButton("Garder le résultat jusqu'ici", QMessageBox.AcceptRole)
            box.addButton("Revenir comme avant", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is not keep:
                restore("Historique : retour à l'état d'avant.")

        if rec is None or rec.get("op") not in REGISTRY:
            stop("ce n'est pas une opération réglable (retouche manuelle, déplacement…)")
            return
        op = REGISTRY[rec["op"]]
        target = doc.get(idmap.get(rec["target"], rec["target"]))
        if target is None:
            stop("son objet n'existe plus")
            return
        ctx = self._op_context(op, target, rec, idmap)
        if isinstance(ctx, str):
            stop(ctx)
            return
        other = doc.get(idmap.get(rec.get("other"), rec.get("other"))) if rec.get("other") is not None else None
        fn = self._op_fn(op, target.world_mesh(), ctx, rec["params"], other)
        if fn is None:
            stop("le second objet n'existe plus")
            return
        new_rec = dict(rec, target=target.id, other=other.id if other is not None else None)

        def done(result, seconds):
            with doc.recipe(new_rec):
                doc.apply_result(target, result, op.short, rec.get("new_object", False), rec.get("copy_curves", False))
            for old, new in zip(rec.get("created") or [], doc.last_created):
                idmap[old] = new
            new_rec["created"] = list(doc.last_created)
            self._replay_rest(later, labels, k + 1, idmap, restore, start)

        self.tasks.run(f"Historique : {label}…", fn, done, lambda msg, tb: stop(msg))

    def _prefill_live_selection(self, op, target, mesh_w):
        """Épaisseur variable sans zone : sur une coque fermée, la marche d'épaisseur est cherchée toute seule ;
        la zone trouvée est affichée (modifiable au pinceau) et les épaisseurs mesurées pré-remplies."""
        if op.key != "thickness_blend":
            return
        sel = target.selection
        if (sel is not None and sel.any()) or mesh_w.boundary_edge_count() > 0:
            return
        from PySide6.QtWidgets import QApplication
        from .ops.region_ops import detect_step
        from .ui import op_dialog as OD
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self.statusBar().showMessage("Recherche d'une marche d'épaisseur…")
        QApplication.processEvents()
        try:
            st = detect_step(mesh_w)
        except Exception:  # noqa: BLE001
            st = None
        finally:
            QApplication.restoreOverrideCursor()
        if st is None:
            self.statusBar().showMessage("Pas de marche d'épaisseur trouvée : peignez la zone épaisse au pinceau "
                                         "(le dialogue reste ouvert, l'aperçu suit).")
            return
        self.doc.set_selection(target, st["zone"])
        vals = OD._last_values.setdefault(op.key, {})
        vals.update(t_zone=round(st["t_zone"], 1), t_rest=round(st["t_rest"], 1))
        self.statusBar().showMessage(f"Marche trouvée : {st['t_zone']:.1f} mm → {st['t_rest']:.1f} mm. Zone épaisse "
                                     "en orange : corrigez-la au pinceau si besoin (Ctrl : retirer).")

    def _exec_beside_view(self, dlg, keep_tools: bool = False) -> bool:
        """Ouvre un dialogue sans bloquer la vue 3D (on peut tourner autour de l'aperçu), le reste de la
        fenêtre étant figé le temps du réglage."""
        from PySide6.QtCore import QEventLoop
        saved = [(a, a.isEnabled()) for a in self.actions()]
        for a, _ in saved:
            a.setEnabled(False)
        frozen = [w for w in (self.ribbon, self.scene_dock, self.cad_dock, self.tool_dock, self.history_dock)
                  if w.isEnabled() and not (keep_tools and w is self.tool_dock)]
        for w in frozen:
            w.setEnabled(False)
        dlg.setWindowModality(Qt.NonModal)
        loop = QEventLoop()
        dlg.finished.connect(loop.quit)
        dlg.show()
        loop.exec()
        for a, on in saved:
            a.setEnabled(on)
        for w in frozen:
            w.setEnabled(True)
        self.viewport.clear_op_preview()
        self._update_actions()
        return dlg.result() == QDialog.Accepted

    def _placement(self, target, mesh_w, selection="target"):
        """Point d'application : centre de la sélection, sinon point visé au centre de la vue.

        Renvoie dict(center, view_dir, normal, surf_normal, up, text, from_selection) ou None.
        normal = direction de projection conseillée (normale de la sélection, ou opposée au regard) ;
        surf_normal = normale réelle du triangle au point.
        """
        from .core.curves import SurfaceProjector
        from .core.selection import face_normals

        cam = self.viewport.camera
        up = np.array(cam.GetViewUp())
        view_dir = np.array(cam.GetFocalPoint()) - np.array(cam.GetPosition())
        view_dir /= max(np.linalg.norm(view_dir), 1e-30)
        if isinstance(selection, str):
            selection = target.selection
        pr = SurfaceProjector(mesh_w)
        if selection is not None:
            v, f = mesh_w.vertices, mesh_w.faces[selection]
            area_n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
            area = np.linalg.norm(area_n, axis=1)
            centroid = (v[f].mean(axis=1) * area[:, None]).sum(0) / max(area.sum(), 1e-30)
            normal = area_n.sum(0)
            if np.linalg.norm(normal) < 1e-9:
                normal = face_normals(mesh_w)[selection].mean(0)
            normal = normal / max(np.linalg.norm(normal), 1e-30)
            q, _, sn = pr.project(centroid[None])
            return dict(center=q[0], view_dir=view_dir, normal=normal, surf_normal=sn[0], up=up,
                        from_selection=True,
                        text=f"centre de la sélection ({nb(int(selection.sum()))} faces)".replace(",", " "))
        center, view, up = self.viewport.pick_view_center(target)
        if center is None:
            return None
        _, _, sn = pr.project(np.asarray(center)[None])
        return dict(center=np.asarray(center), view_dir=np.asarray(view), normal=-np.asarray(view),
                    surf_normal=sn[0], up=np.asarray(up), from_selection=False, text="point visé au centre de la vue")

    def _picked_placement(self, target, mesh_w, point):
        """Point cliqué : centre = point, normale = moyenne des faces proches (surface bruitée lissée)."""
        from .core.curves import SurfaceProjector
        from .core.selection import face_normals
        v, f = mesh_w.vertices, mesh_w.faces
        q, _, sn = SurfaceProjector(mesh_w).project(np.asarray(point, float)[None])
        lo, hi = mesh_w.bounds()
        r = float(min(5.0, max(0.5, 0.02 * np.linalg.norm(hi - lo))))
        c = v[f].mean(axis=1)
        near = np.linalg.norm(c - q[0], axis=1) <= r
        fn = face_normals(mesh_w)
        normal = sn[0] if not near.any() else fn[near].mean(0)
        if np.dot(normal, sn[0]) < 0 or np.linalg.norm(normal) < 1e-9:
            normal = sn[0]
        normal = normal / max(np.linalg.norm(normal), 1e-30)
        cam = self.viewport.camera
        return dict(center=q[0], normal=normal, surf_normal=sn[0], up=np.array(cam.GetViewUp()), from_selection=True,
                    text=f"point cliqué, perpendiculaire à la surface (normale moyennée sur {r:.1f} mm)")

    def _curves_on(self, target, mesh0):
        """Courbes 3D posées sur la pièce : (nom, contrôles monde, fermée, courbe). Les courbes d'objets masqués
        comptent aussi (après une union ou un épaississement, la courbe reste sur l'ancienne version, masquée)."""
        from .core.curves import SurfaceProjector
        lo, hi = mesh0.bounds()
        tol = 0.05 * float(np.linalg.norm(hi - lo)) + 2.0     # une pièce épaissie s'écarte de la courbe
        pr0 = SurfaceProjector(mesh0)
        curves = []
        for o in self.doc.objects:
            if not o.curves:
                continue
            m = o.matrix()
            for c in o.curves:
                if len(c.points) < 2:
                    continue
                ctrl = c.points @ m[:3, :3].T + m[:3, 3]
                q, _, _ = pr0.project(ctrl)
                if np.median(np.linalg.norm(q - ctrl, axis=1)) > tol:
                    continue          # courbe d'une autre pièce, loin de celle-ci
                name = c.name if o is target else f"{c.name} ({o.name}{'' if o.visible else ', masqué'})"
                curves.append((name, ctrl, bool(c.closed) and len(c.points) >= 3, c))
        return curves

    @staticmethod
    def _region_key(target, mesh0, curves):
        return (id(target), mesh0.n_vertices, mesh0.n_faces, float(mesh0.vertices.sum()),
                tuple((c[2], np.asarray(c[1]).round(6).tobytes()) for c in curves))

    def _region_cut(self, target, mesh0, curves):
        """Pièce découpée par toutes les courbes à la fois (mise en cache) : (maillage, régions, arêtes)."""
        from .core import curves as crv
        from .ops.curve_ops import cut_with_curves
        key = self._region_key(target, mesh0, curves)
        cache = getattr(self, "_region_cache", None)
        if cache is not None and cache[0] == key:
            return cache[1]
        cds = [cd for cd in (crv.evaluate(c[1], c[2], mesh0) for c in curves) if cd is not None]
        res = cut_with_curves(mesh0, cds)
        self._region_cache = (key, res)
        return res

    def _start_region_pick(self, chosen=None, done=None, label="Marquage", pre=None):
        """Clic des régions délimitées par les courbes 3D. Par défaut pour le dialogue de marquage (fermé le temps
        du choix) ; `done(maillage coupé, régions, choisies)` sinon (ex. « Choisir zone » entre deux courbes)."""
        from PySide6.QtGui import QShortcut
        from PySide6.QtWidgets import QApplication
        from .core.curves import SurfaceProjector
        target = self.doc.active
        if target is None:
            return
        mesh0 = target.world_mesh()
        curves = self._curves_on(target, mesh0) if pre is None else []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            cut, labels, edges = pre if pre is not None else self._region_cut(target, mesh0, curves)
        except ValueError as exc:
            QApplication.restoreOverrideCursor()
            self._error(str(exc), "")
            if done is None:
                QTimer.singleShot(0, self.run_marking)
            return
        finally:
            if QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()
        proj = SurfaceProjector(cut)
        vp = self.viewport
        prev = vp.tool
        chosen = set(chosen or ())
        n_reg = int(labels.max()) + 1

        def status():
            self.statusBar().showMessage(
                f"{label} : {len(chosen)} région(s) choisie(s) sur {n_reg} · clic : cette région seule · "
                "Ctrl/Maj+clic : ajouter / retirer · Alt+clic : retirer · Entrée : valider · Échap : revenir")

        def click(obj=None, cell=-1, point=None):
            if point is None or obj is not target:
                return
            _, face, _ = proj.project(np.asarray(point, float)[None])
            r = int(labels[int(face[0])])
            mods = QApplication.keyboardModifiers()
            if mods & Qt.AltModifier:
                chosen.discard(r)
            elif mods & (Qt.ControlModifier | Qt.ShiftModifier):
                chosen.symmetric_difference_update({r})
            else:
                chosen.clear()
                chosen.add(r)
            vp.show_regions(cut, labels, chosen, edges)
            if done is not None:                      # « Choisir zone » : la sélection suit chaque clic
                done(cut, labels, set(chosen))
            status()

        sel_before = None if target.selection is None else target.selection.copy()

        def finish(ok):
            if getattr(self, "_region_pick_finish", None) is finish:
                self._region_pick_finish = None
            try:
                vp.pointPicked.disconnect(click)
            except (RuntimeError, TypeError):
                pass
            for sc in shortcuts:
                sc.setEnabled(False)
                sc.deleteLater()
            vp.clear_regions()
            self.set_tool(prev)
            if done is not None:
                if not ok:                            # Échap : sélection d'avant
                    self.doc.set_selection(target, sel_before)
                    self.statusBar().showMessage(f"{label} : annulé.", 5000)
                return
            if ok and chosen:
                reg = dict(target=target, mesh=cut, labels=labels, chosen=set(chosen),
                           key=self._region_key(target, mesh0, curves))
                self._mark_regions = reg
                QTimer.singleShot(0, lambda: self.run_marking(zone="regions", regions=reg))
            else:
                QTimer.singleShot(0, lambda: self.run_marking(regions=getattr(self, "_mark_regions", None)))

        shortcuts = []
        for key, ok in (("Return", True), ("Enter", True), ("Escape", False)):
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(lambda ok=ok: finish(ok))
            shortcuts.append(sc)
        vp.pointPicked.connect(click)
        vp.set_tool("pick")
        if done is not None:
            self._region_pick_finish = finish
        vp.show_regions(cut, labels, chosen, edges)
        status()

    def pick_zone_between_curves(self, on_applied=None):
        """« Choisir zone » : les courbes de la pièce deviennent des tracés sur ses arêtes (méthode de Silicast) ;
        une courbe fermée seule -> la plus petite zone directement ; sinon on clique la ou les zones voulues."""
        from PySide6.QtWidgets import QApplication
        from .core import curves as crv
        from .core import zones as Z
        target = self.doc.active
        if target is None:
            return
        mesh0 = target.world_mesh()
        m = target.matrix()
        src = [c for c in target.curves if len(c.points) >= 2]
        if src:
            ctrl = [(c.points @ m[:3, :3].T + m[:3, 3], bool(c.closed) and len(c.points) >= 3) for c in src]
        else:
            ctrl = [(k[1], k[2]) for k in self._curves_on(target, mesh0)]
        if not ctrl:
            QMessageBox.information(self, "Atlas-Fab", "Dessinez d'abord une ou deux courbes sur la pièce (outil Courbe, "
                                    "touche C) : la zone choisie est celle qu'elles délimitent.")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            polys = []
            for P, closed in ctrl:
                cd = crv.evaluate(P, closed, mesh0)
                polys.append((cd.points if cd is not None else P, closed))
            flab, vlab, barrier, edges, n = Z.zones(mesh0, polys)
        except ValueError as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Atlas-Fab", str(exc))
            return
        QApplication.restoreOverrideCursor()
        if n < 2:
            QMessageBox.warning(self, "Atlas-Fab", "Les courbes ne séparent pas la surface en plusieurs zones : une "
                                "courbe doit faire le tour (fermée), ou deux courbes encadrer la zone.")
            return

        def apply(chosen):
            chosen = {c for c in chosen if c >= 0}
            if not chosen:
                return
            mask = Z.selection_mask(mesh0.faces, vlab, barrier, chosen)
            self.doc.set_selection(target, mask)
            self.statusBar().showMessage(f"Zone sélectionnée : {nb(int(mask.sum()))} faces.".replace(",", " "), 6000)
            if on_applied:
                on_applied(target)

        if n == 2 and len(polys) == 1:                 # une courbe fermée : la plus petite des deux zones
            areas = np.bincount(np.maximum(flab, 0), weights=np.linalg.norm(np.cross(
                mesh0.vertices[mesh0.faces[:, 1]] - mesh0.vertices[mesh0.faces[:, 0]],
                mesh0.vertices[mesh0.faces[:, 2]] - mesh0.vertices[mesh0.faces[:, 0]]), axis=1), minlength=2)
            return apply({int(np.argmin(areas[:2]))})
        self._start_region_pick(done=lambda _cut, _lab, chosen: apply(chosen), label="Choisir zone",
                                pre=(mesh0, flab, edges))
        self.statusBar().showMessage(
            f"Choisir zone : {n} zones · cliquez la zone voulue (par ex. la bande entre deux courbes), elle est "
            "sélectionnée aussitôt · Ctrl/Maj+clic : ajouter · Entrée : terminer · Échap : annuler")

    def _start_mark_pick(self):
        """Ferme le dialogue de marquage le temps de cliquer le point sur la pièce."""
        from PySide6.QtGui import QShortcut
        vp = self.viewport
        prev = vp.tool

        def finish(obj=None, cell=-1, point=None):
            try:
                vp.pointPicked.disconnect(finish)
            except (RuntimeError, TypeError):
                pass
            esc.setEnabled(False)
            esc.deleteLater()
            self.set_tool(prev)
            if obj is None or point is None:
                if obj is None and point is None and cell == -2:
                    self.statusBar().showMessage("Marquage annulé.")
                    return
                self.statusBar().showMessage("Aucune pièce sous le clic : cliquez sur la pièce à marquer.")
                QTimer.singleShot(0, self._start_mark_pick)
                return
            self.doc.set_active(obj)
            QTimer.singleShot(0, lambda: self.run_marking(picked=np.asarray(point, float)))

        esc = QShortcut(QKeySequence("Escape"), self)
        esc.activated.connect(lambda: finish(None, -2, None))
        vp.pointPicked.connect(finish)
        vp.set_tool("pick")
        self.statusBar().showMessage("Marquage : cliquez l'endroit à marquer sur la pièce (clic gauche) · "
                                     "clic droit / molette : bouger la vue · Échap : annuler")

    def run_marking(self, picked=None, zone=None, regions=None):
        from .ops.marking import make_decal, mark, mark_through
        from .ui.marking_dialog import MarkingDialog

        target = self.doc.active
        if target is None:
            return
        win = self
        mesh0 = target.world_mesh()
        sel0 = target.selection if target.selection is not None and target.selection.any() else None
        from .core import curves as crv
        curves = self._curves_on(target, mesh0)
        if regions is None:
            regions = getattr(self, "_mark_regions", None)     # régions cliquées la dernière fois
        if regions is not None and regions.get("key") != self._region_key(target, mesh0, curves):
            regions = None                                     # pièce ou courbes modifiées depuis
        ac = self.doc.active_curve
        active_curve = next((k for k in curves if k[3] is ac), None)

        class Ctx:
            """Zones proposées par la fenêtre de marquage, placement et aperçu de chacune."""
            zones = [("point", "Autour du point cliqué (taille de l'image)" if picked is not None
                      else "Autour du point visé au centre de la vue (taille de l'image)")]
            if sel0 is not None:
                zones.append(("selection", f"Faces sélectionnées ({nb(int(sel0.sum()))} faces)".replace(",", " ")))
            for i, c in enumerate(curves):
                if len(c[1]) < 3:
                    continue
                zones.append((f"curve:{i}", f"Intérieur de la courbe 3D « {c[0]} »"
                              + ("" if c[2] else " (fermée automatiquement)")))
            if not curves:
                zones.append(("nocurve", "Intérieur d'une courbe 3D : aucune courbe sur cette pièce "
                                         "(tracez-en une avec l'outil Courbe, touche C)"))
            if curves:
                zones.append(("regions", f"Régions entre les courbes 3D : {len(regions['chosen'])} cliquée(s)"
                              if regions is not None else
                              "Régions entre les courbes 3D (à cliquer sur la pièce…)"))
            cache: dict = {}

            def regions_needed(self):
                return regions is None

            def default(self):
                keys = [k for k, _ in self.zones]
                if zone in keys:
                    return zone
                if picked is not None:
                    return "point"
                if active_curve is not None:
                    return f"curve:{curves.index(active_curve)}"
                if curves:
                    return "curve:0"
                return "selection" if sel0 is not None else "point"

            def state(self, key):
                """dict(mesh, selection, pl, text) pour la zone ; lève ValueError si impossible."""
                if key in self.cache:
                    return self.cache[key]
                if key == "point":
                    mesh, sel = mesh0, None
                    pl = win._picked_placement(target, mesh0, picked) if picked is not None                         else win._placement(target, mesh0, None)
                    if pl is None:
                        raise ValueError("Aucun point de la pièce au centre de la vue : « Choisir le point sur la "
                                         "pièce… » ou orientez la vue.")
                    text = (f"Centré au {pl['text']}." if picked is not None else
                            "Centré au point visé au centre de la vue, projeté dans la direction du regard.")
                elif key == "selection":
                    mesh, sel = mesh0, sel0
                    pl = win._placement(target, mesh0, sel0)
                    text = f"Centré au {pl['text']} ; le marquage s'arrête au bord de la sélection."
                elif key.startswith("curve:"):
                    from .ops.curve_ops import cut_with_curve
                    c = curves[int(key.split(":")[1])]
                    mesh, sel = cut_with_curve(mesh0, crv.evaluate(c[1], True, mesh0))
                    pl = win._placement(target, mesh, sel)
                    text = f"Centré dans la courbe « {c[0]} » ; le marquage s'arrête exactement sur la courbe."
                else:
                    if regions is None:
                        raise ValueError("Cliquez « Choisir les régions… » : toutes les courbes découpent la pièce, "
                                         "puis cliquez la ou les régions à marquer (Ctrl+clic pour en ajouter).")
                    from .ops.curve_ops import region_mask
                    mesh, sel = regions["mesh"], region_mask(regions["labels"], regions["chosen"])
                    pl = win._placement(target, mesh, sel)
                    text = (f"Centré dans {'la région cliquée' if len(regions['chosen']) == 1 else 'les régions cliquées'}"
                            " ; le marquage s'arrête exactement sur les courbes.")
                st = dict(mesh=mesh, selection=sel, pl=pl, text=text + " Haut de l'image = haut de la vue.")
                self.cache[key] = st
                return st

            def decal(self, key, p):
                pl = self.state(key)["pl"]
                return make_decal(pl["center"], pl["normal"], pl["up"], p["rotation"], (p["off_x"], p["off_y"]))

            def preview(self, dlg):
                from .ops.marking import preview_polylines
                p = dlg.values()
                st = self.state(p["zone"])
                lines, frame = preview_polylines(st["mesh"], dlg.image, self.decal(p["zone"], p), p["width"],
                                                 p["invert"], p["repeat"], p["gap"], st["selection"],
                                                 p["threshold"] if dlg.through() else 0.5)
                win.viewport.show_mark_preview(lines, frame)

            def clear(self):
                win.viewport.clear_mark_preview()

        ctx = Ctx()
        dlg = MarkingDialog(target.name, ctx, self)
        res = dlg.exec()
        ctx.clear()
        if res == MarkingDialog.PICK:
            self._start_mark_pick()
            return
        if res == MarkingDialog.REGIONS:
            self._start_region_pick(regions["chosen"] if regions is not None else None)
            return
        if res != MarkingDialog.Accepted or dlg.image is None:
            return
        p = dlg.values()
        image = dlg.image
        try:
            st = ctx.state(p["zone"])
        except ValueError as exc:
            self._error(str(exc), "")
            return
        mesh_w, selection = st["mesh"], st["selection"]   # zone « point » : pas de limite
        decal = ctx.decal(p["zone"], p)

        def fn():
            if dlg.through():
                return mark_through(mesh_w, image, decal, p["width"], p["depth"], p["invert"], p["repeat"],
                                    p["gap"], p["threshold"], p["resolution"], selection)
            return mark(mesh_w, image, decal, p["width"], p["depth"], p["mode"], p["invert"], p["repeat"],
                        p["gap"], p["resolution"], selection)

        def done(result, seconds):
            obj = self.doc.apply_result(target, result, "marqué", p["new_object"])
            self.statusBar().showMessage(f"Marquage : {nb(mesh0.n_faces)} → {nb(result.n_faces)} triangles · "
                                         f"{seconds:.2f} s → {obj.name} (déjà simplifié)".replace(",", " "))

        self.tasks.run("Marquage en cours…", fn, done, self._error)

    def run_sketch(self):
        from .core.mesh import Mesh
        from .ui.sketch_dialog import RESULTS, SketchDialog

        target = self.doc.active
        mesh_w = target.world_mesh() if target is not None else None
        placement = None
        if target is not None:
            try:
                placement = self._placement(target, mesh_w)
            except Exception:  # noqa: BLE001
                placement = None
        vp = self.viewport

        def preview(solid, outline):
            import pyvista as pv
            actors = []
            if solid is not None:
                m = Mesh.from_manifold(solid)
                if m.n_faces:
                    actors.append(vp._m_add(m.to_pyvista(), color="#7CF29A", opacity=0.55, lighting=True,
                                            show_edges=False))
            for q in outline:
                pts = np.vstack([q, q[:1]])
                actors.append(vp._m_add(pv.lines_from_points(pts), color="#FFE14D", line_width=3))
            vp.set_overlay("sketch", actors)

        dlg = SketchDialog(target, mesh_w, placement, preview, self)
        ok = dlg.exec() == SketchDialog.Accepted
        dlg._timer.stop()                    # un aperçu en attente ne doit pas revenir après la fermeture
        vp.clear_overlay("sketch")
        if not ok or dlg.solid is None:
            return
        solid = dlg.solid
        mode = dlg.result.currentIndex()
        label = "révolution" if dlg.r_rev.isChecked() else "extrusion"
        new_object = dlg.new_obj.isChecked()

        def fn():
            if mode == 0:
                return Mesh.from_manifold(solid)
            base = mesh_w.to_manifold()
            out = (base + solid) if mode == 1 else (base - solid) if mode == 2 else (base ^ solid)
            res = Mesh.from_manifold(out)
            if res.n_faces == 0:
                raise ValueError("Le résultat est vide.")
            return res

        def done(result, seconds):
            if mode == 0:
                obj = self.doc.add(SceneObject(name=f"Esquisse · {label}", mesh=result))
            else:
                obj = self.doc.apply_result(target, result, {1: label, 2: "poche", 3: "intersection"}[mode],
                                            new_object)
            self.statusBar().showMessage(f"Esquisse ({RESULTS[mode].split(' (')[0].lower()}) : "
                                         f"{nb(result.n_faces)} triangles · {seconds:.2f} s → {obj.name}"
                                         .replace(",", " "))

        self.tasks.run("Esquisse en cours…", fn, done, self._error)

    # ================================================================ édition du maillage
    def edit_add_vertex_at(self, obj, cell, point):
        """Clic de l'outil « Ajouter un sommet » : nouveau sommet sélectionné (mode Sommets)."""
        from .core import editmesh as em
        wm = self.viewport.world_mesh_cached(obj)
        try:
            res, k = em.add_vertex(wm, int(cell), point)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Atlas-Fab", f"Impossible d'ajouter le sommet : {exc}")
            return
        self.viewport.edit_mode = "vertex"
        self._apply_edit(obj, res, "sommet ajouté", np.array([k]), new_mode="vertex")

    def _apply_edit(self, obj, mesh, label, new_sel=None, new_mode=None):
        vp = self.viewport
        prev = vp.edit_selection(obj).copy()
        if obj not in self.doc.objects:
            return
        self.doc.apply_result(obj, mesh, label, False)
        if new_mode:
            vp.edit_mode = new_mode
        sel = prev if new_sel is None else new_sel
        try:
            vp.set_edit_selection(obj, sel)
        except IndexError:
            vp.set_edit_selection(obj, np.zeros(0, np.int64))
        self.statusBar().showMessage(f"Édition : {label} · {nb(mesh.n_vertices)} sommets, {nb(mesh.n_faces)} faces"
                                     .replace(",", " "))

    def edit_select(self, action: str):
        from .core import editmesh as em
        vp = self.viewport
        obj = self.doc.active
        if obj is None:
            return
        if vp.tool != "edit":
            self.set_tool("edit")
        wm = vp.world_mesh_cached(obj)
        mode, cur = vp.edit_mode, vp.edit_selection(obj)
        if action == "all":
            new = em.convert(wm, "vertex", np.arange(wm.n_vertices), mode) if mode != "face" else np.arange(wm.n_faces)
        elif action == "none":
            new = cur[:0]
        elif action == "invert":
            if mode == "vertex":
                new = np.setdiff1d(np.arange(wm.n_vertices), cur)
            elif mode == "face":
                new = np.setdiff1d(np.arange(wm.n_faces), cur)
            else:
                e = em.unique_edges(wm.faces)
                k = lambda a: a[:, 0] * wm.n_vertices + a[:, 1]  # noqa: E731
                new = e[~np.isin(k(e), k(cur))] if len(cur) else e
        elif action == "grow":
            new = em.grow(wm, mode, cur)
        else:
            new = em.linked(wm, mode, cur)
        vp.set_edit_selection(obj, new)

    def edit_action(self, action: str):
        from .core import editmesh as em
        from .ui.edit_panel import ValuesDialog, spin
        vp = self.viewport
        obj = self.doc.active
        if obj is None:
            return
        if vp.tool != "edit":
            self.set_tool("edit")
            if action in ("grab", "extrude"):
                self.statusBar().showMessage("Outil Édition activé : sélectionnez d'abord des éléments, puis G / E.")
                return
        wm = vp.world_mesh_cached(obj)
        vm = vp.edit_vertex_mask(obj)
        fm = vp.edit_face_mask(obj)
        r = vp.edit_radius
        if action == "addvert":
            if getattr(vp, "edit_add_vertex", False):
                vp.edit_add_vertex = False
                self.statusBar().showMessage("Ajout de sommet annulé.")
                return
            vp.edit_add_vertex = True
            self.statusBar().showMessage("Ajouter un sommet : cliquez sur la pièce (sur une arête : l'arête est coupée ; "
                                         "dans une face : la face est coupée en trois). Re-cliquer le bouton : annuler.")
            return
        if not vm.any() and action != "delete":
            self.statusBar().showMessage("Rien de sélectionné (outil Édition : clic, Maj+clic ou rectangle).")
            return
        try:
            if action == "grab":
                vp.start_grab()
                return
            if action == "extrude":
                if not fm.any():
                    self.statusBar().showMessage("Extruder demande des faces : passez en mode Faces ou sélectionnez "
                                                 "tous les sommets d'au moins une face.")
                    return
                out, top = em.extrude_faces(wm, fm, 0.0)
                f = wm.faces[fm]
                n = np.cross(wm.vertices[f[:, 1]] - wm.vertices[f[:, 0]], wm.vertices[f[:, 2]] - wm.vertices[f[:, 0]]).sum(0)
                if np.linalg.norm(n) < 1e-12:
                    n = np.array([0.0, 0, 1])
                nvm = np.zeros(out.n_vertices, bool)
                nvm[wm.n_vertices:] = True
                vp.start_grab(base=out, vm=nvm, axis=n, label="extrusion", new_sel=top, new_mode="face")
                self.statusBar().showMessage("Extrusion : bougez la souris (ou tapez la hauteur), clic / Entrée pour "
                                             "valider, Échap pour annuler")
                return
            if action == "move":
                d = ValuesDialog("Déplacer la sélection", [(k, f"Δ{k.upper()}", spin(-1e5, 1e5, 0.0)) for k in "xyz"], self)
                if d.exec() != QDialog.Accepted:
                    return
                res, label = em.translate(wm, vm, [d.value(k) for k in "xyz"], r), "déplacement"
            elif action == "normal":
                d = ValuesDialog("Le long de la normale", [("d", "Distance", spin(-1e5, 1e5, 1.0))], self)
                if d.exec() != QDialog.Accepted:
                    return
                res, label = em.along_normal(wm, vm, d.value("d"), r), "normale"
            elif action == "scale":
                d = ValuesDialog("Échelle de la sélection", [(k, f"Facteur {k.upper()}", spin(-100, 100, 1.0, 0.1, "", 4))
                                                             for k in "xyz"], self)
                if d.exec() != QDialog.Accepted:
                    return
                res, label = em.scale(wm, vm, [d.value(k) for k in "xyz"], None, r), "échelle"
            elif action == "rotate":
                ax = QComboBox()
                ax.addItems(["X", "Y", "Z", "Direction de la vue"])
                ax.setCurrentIndex(2)
                d = ValuesDialog("Rotation de la sélection", [("axis", "Axe", ax),
                                                               ("a", "Angle", spin(-3600, 3600, 90.0, 15, " °", 3))], self)
                if d.exec() != QDialog.Accepted:
                    return
                axis = {"X": [1, 0, 0], "Y": [0, 1, 0], "Z": [0, 0, 1]}.get(
                    d.value("axis"), list(vp.camera.GetDirectionOfProjection()))
                res, label = em.rotate(wm, vm, axis, d.value("a"), None, r), "rotation"
            elif action == "subdivide":
                if not fm.any():
                    self.statusBar().showMessage("Subdiviser demande des faces entièrement sélectionnées.")
                    return
                res, flag = em.subdivide(wm, fm)
                new = np.nonzero(flag)[0]
                if vp.edit_mode != "face":
                    new = em.convert(res, "face", new, vp.edit_mode)
                self._apply_edit(obj, res, "subdivision", new)
                return
            elif action in ("fill", "bridge"):
                if action == "fill":
                    res, new = em.make_face(wm, vm)
                else:
                    res, new = em.bridge(wm, vp.edit_mode, vp.edit_selection(obj))
                if vp.edit_mode != "face":
                    new = em.convert(res, "face", new, vp.edit_mode)
                self._apply_edit(obj, res, "face créée" if action == "fill" else "pont", new)
                return
            elif action == "merge":
                res = em.merge(wm, vm)
                self._apply_edit(obj, res, "fusion", np.zeros(0, np.int64))
                if res.boundary_edge_count():
                    self.statusBar().showMessage("Fusion faite · attention : le maillage a maintenant des bords ouverts "
                                                 "(Réparer / Remplir les trous)")
                return
            elif action == "delete":
                if vp.edit_mode == "face":
                    dm = fm
                else:
                    dm = vm[wm.faces].sum(1) >= (1 if vp.edit_mode == "vertex" else 2)
                if not dm.any():
                    return
                res = em.delete_faces(wm, dm)
                self._apply_edit(obj, res, "suppression", np.zeros(0, np.int64))
                self.statusBar().showMessage(f"{int(dm.sum())} faces supprimées · le maillage est ouvert : "
                                             "Remplir les trous pour le refermer")
                return
            else:
                return
        except ValueError as exc:
            QMessageBox.warning(self, "Atlas-Fab", str(exc))
            return
        self._apply_edit(obj, res, label)

    def run_align(self):
        """Alignement interactif : outil « Aligner » (sélection graphique des trous / points / cible)."""
        if self.doc.active is None:
            return
        if len(self.doc.objects) < 2:
            QMessageBox.information(self, "Atlas-Fab", "Il faut au moins deux objets pour aligner.")
            return
        self.set_tool("align")

    def run_align_dialog(self):
        from .ui.align_dialog import AlignDialog

        target = self.doc.active
        if target is None:
            return
        if len(self.doc.objects) < 2:
            QMessageBox.information(self, "Atlas-Fab", "Il faut au moins deux objets pour aligner.")
            return
        dlg = AlignDialog(self.doc, target, self)
        if dlg.exec() != AlignDialog.Accepted:
            return
        fn = dlg.compute()
        dest = dlg.target_obj()

        def done(result, seconds):
            mat, text = result
            if target not in self.doc.objects:
                return
            self.doc.push_transform_undo(target)
            target.apply_world(mat)
            self.doc.notify(target)
            self.statusBar().showMessage(f"Aligné {target.name} sur {dest.name} : {text} · {seconds:.2f} s")

        self.tasks.run("Alignement en cours…", fn, done, self._error)

    # ================================================================ analyse
    def _pick_other(self, title: str):
        from PySide6.QtWidgets import QInputDialog
        target = self.doc.active
        others = [o for o in self.doc.objects if o is not target]
        if target is None or not others:
            QMessageBox.information(self, "Atlas-Fab", "Il faut au moins deux objets.")
            return None, None
        names = [o.name for o in others]
        name, ok = QInputDialog.getItem(self, title, f"{target.name} avec :", names, 0, False)
        if not ok:
            return None, None
        return target, others[names.index(name)]

    def _bounds_of(self, objs):
        b = [o.world_mesh().bounds() for o in objs]
        return np.min([x[0] for x in b], 0), np.max([x[1] for x in b], 0)

    def run_sections(self):
        from .core import analysis as an
        from .ui.analysis_dialog import SectionResultDialog, SectionSetupDialog

        target = self.doc.active
        if target is None:
            return
        dlg = SectionSetupDialog(self.doc, target, self._bounds_of, self)
        if dlg.exec() != SectionSetupDialog.Accepted:
            return
        objs = [(o.name, o.world_mesh()) for o in dlg.objects()]
        axis, pos, show = dlg.axis.currentIndex(), dlg.positions(), dlg.show3d.isChecked()

        def fn():
            head, rows = an.sections_table(objs, axis, pos)
            contours = []
            if show:
                for _, m in objs:
                    mf = an.to_axis_z(m.to_manifold(), axis)
                    for p in pos:
                        contours += an.section(mf, axis, p)["contours"]
            return head, rows, contours

        def done(res, seconds):
            head, rows, contours = res
            if contours:
                import pyvista as pv
                pts, cells, k = [], [], 0
                for c in contours:
                    pts.append(np.vstack([c, c[:1]]))
                    cells += [len(c) + 1] + list(range(k, k + len(c) + 1))
                    k += len(c) + 1
                poly = pv.PolyData(np.vstack(pts), lines=np.array(cells))
                self.viewport.set_overlay("sections", [self.viewport._m_add(poly, line_width=2, color="#FFE14D")])
            self.statusBar().showMessage(f"Analyse par sections : {len(rows)} coupes · {seconds:.2f} s")
            self._section_result = SectionResultDialog(
                f"Sections selon {'XYZ'[axis]} — " + " / ".join(n for n, _ in objs), head, rows, self)
            self._section_result.show()

        self.tasks.run("Analyse par sections…", fn, done, self._error)

    def run_interference(self):
        from .core import analysis as an
        a, b = self._pick_other("Interférences")
        if a is None:
            return
        ma, mb = a.world_mesh(), b.world_mesh()

        def done(r, seconds):
            import pyvista as pv
            vp = self.viewport
            if r["mesh"] is not None:
                obj = SceneObject(name=self.doc.unique_name(f"Interférence {a.name} × {b.name}"),
                                  mesh=r["mesh"], color="#E53935")
                self.doc.add(obj)
                lo, hi = r["bounds"]
                size = hi - lo
                text = (f"Interférence : {r['volume']:.2f} mm³ · zone {size[0]:.2f} × {size[1]:.2f} × "
                        f"{size[2]:.2f} mm (objet rouge ajouté) · pour supprimer le contact : "
                        "Booléens > Différence avec marge")
            else:
                p, q = r["gap_points"]
                vp.set_overlay("gap", [vp._m_add(pv.lines_from_points(np.array([p, q])), line_width=4,
                                                 color="#59FF8F"),
                                       vp._m_add(pv.PolyData(np.array([p, q])), point_size=10,
                                                 render_points_as_spheres=True, color="#59FF8F")])
                text = f"Aucune interférence · jeu minimal {r['gap']:.3f} mm (tracé en vert)"
            self.statusBar().showMessage(f"{text} · {seconds:.2f} s")
            self._show_measure(text)

        self.tasks.run("Calcul des interférences…", lambda: an.interference(ma, mb), done, self._error)

    def run_print_prep(self):
        from .ui.print_panel import PrintPrepDialog
        obj = self.doc.active
        if obj is None:
            return
        old = getattr(self, "_print_dlg", None)
        if old is not None and old.isVisible():
            old.close()
        self._print_dlg = PrintPrepDialog(self, obj)
        self._print_dlg.show()

    # ---------------------------------------------------------------- trancheur, orthoprothèse, bibliothèque
    def open_in_slicer(self):
        from .core import slicer
        from .core.formats import Part
        from .ui.settings_dialog import get as setting
        exe = slicer.default_slicer(setting(self.settings, "print/slicer"))
        if exe is None:
            box = QMessageBox(QMessageBox.Information, "Trancheur",
                              "Aucun trancheur trouvé (PrusaSlicer, OrcaSlicer, Bambu Studio, SuperSlicer, Cura).",
                              parent=self)
            box.setInformativeText("Installez-en un, ou indiquez son emplacement dans Paramètres › Impression et "
                                   "trancheur.")
            b = box.addButton("Ouvrir les paramètres", QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Close)
            box.exec()
            if box.clickedButton() is b:
                self.open_settings("Impression et trancheur")
            return
        objs = [o for o in self.doc.objects if o.visible] or ([self.doc.active] if self.doc.active else [])
        if not objs:
            return
        parts = [Part(o.name, o.world_mesh(), o.color) for o in objs]
        name = Path(self.doc.path).stem if getattr(self.doc, "path", None) else objs[0].name

        def job():
            path = slicer.write_3mf(parts, name)
            slicer.launch(exe, [path])
            return path

        self.tasks.run(f"Envoi vers {slicer.slicer_name(exe)}…", job,
                       lambda path, s: self.statusBar().showMessage(
                           f"{len(parts)} objet(s) envoyé(s) à {slicer.slicer_name(exe)} ({path.name}). Les supports "
                           "et réglages d'impression se font dans le trancheur.", 15000), self._error)

    def run_rectify(self, _=False, on_done=None):
        from .core import rectify as R
        from .ui.rectify_dialog import RectifyDialog
        target = self.doc.active
        if target is None:
            return
        dlg = RectifyDialog(self, target)
        ok = self._exec_beside_view(dlg)
        self.viewport.clear_op_preview()
        if not ok:
            return
        zones = [z for z in dlg.zones if z.enabled]
        mesh, axis, new_object = dlg.mesh, dlg.axis, dlg.new_object.isChecked()
        cached = dlg.result_mesh

        def done(out, seconds):
            obj = self.doc.apply_result(target, out, "rectifié", new_object, False)
            txt = ", ".join(f"{z.name} {z.value:+g} {z.unit}" for z in zones)
            self.statusBar().showMessage(f"Rectification : {txt} → {obj.name}", 15000)
            if on_done:
                on_done(obj)

        if cached is not None:
            done(cached, 0.0)
        else:
            self.tasks.run("Rectification…", lambda: R.rectify(mesh, zones, axis), done, self._error)

    def open_library(self):
        from .ui.library_dialog import LibraryDialog
        dlg = LibraryDialog(self)
        dlg.exec()

    def add_to_library(self):
        from PySide6.QtWidgets import QInputDialog
        from .core import library as L
        obj = self.doc.active
        if obj is None:
            return
        name, ok = QInputDialog.getText(self, "Bibliothèque", "Nom du modèle :", text=obj.name)
        if not ok or not name.strip():
            return
        path = L.save_user_model(name.strip(), obj.world_mesh(), obj.color)
        self.statusBar().showMessage(f"« {name.strip()} » ajouté à Mes modèles ({path.parent})", 10000)

    def insert_mesh(self, name: str, mesh, color=None, at_view=True):
        """Ajoute un objet (bibliothèque) : posé sur Z = 0, centré sur le point visé de la vue s'il y en a un."""
        obj = SceneObject(name=name, mesh=mesh)
        if color:
            obj.color = color
        with self.doc.labelled(f"Bibliothèque · {name}"):
            self.doc.add(obj)
        self.doc.set_active(obj)
        return obj

    def open_wizard(self):
        from .ui.ortho_wizard import OrthoWizard
        w = getattr(self, "_wizard", None)
        if w is None:
            w = self._wizard = OrthoWizard(self)
        w.show()
        w.raise_()

    def run_compare(self):
        from .core.compare import compare
        from .ui.compare_dialog import CompareResult, CompareSetup
        target = self.doc.active
        others = [o for o in self.doc.objects if o is not target]
        if target is None or not others:
            QMessageBox.information(self, "Atlas-Fab", "Il faut deux objets : la pièce contrôlée (active) et sa "
                                                   "référence, superposées (Modifier › Aligner).")
            return
        dlg = CompareSetup(self, target, others)
        if dlg.exec() != QDialog.Accepted:
            return
        ref = self.doc.get(dlg.ref.currentData())
        tol = dlg.tol.value()
        self.settings.setValue("compare/tol", tol)
        ma, mb = target.world_mesh(), ref.world_mesh()

        def done(c, seconds):
            lim = max(3 * tol, float(np.percentile(np.abs(c.d_face), 99)))
            self.viewport.show_compare_map(target, c.d_face, tol, lim)
            old = getattr(self, "_compare_dlg", None)
            if old is not None:
                old.close()
            self._compare_dlg = CompareResult(self, target, ref, c, lim)
            self._compare_dlg.show()
            self.statusBar().showMessage(f"Comparaison {target.name} / {ref.name} · {seconds:.2f} s · "
                                         "Analyse › Effacer l'analyse pour revenir")

        self.tasks.run("Comparaison…", lambda: compare(ma, mb, tol), done, self._error)

    def run_distance_map(self):
        from .core import analysis as an
        a, b = self._pick_other("Carte des distances")
        if a is None:
            return
        ma, mb = a.world_mesh(), b.world_mesh()

        def done(d, seconds):
            from PySide6.QtWidgets import QInputDialog
            auto = max(float(np.percentile(np.abs(d), 25)), 0.05)
            lim, ok = QInputDialog.getDouble(self, "Carte des distances",
                                             "Échelle des couleurs ± (mm) : au-delà, couleur saturée", round(auto, 2),
                                             0.01, 10000, 2)
            if not ok:
                return
            self.viewport.show_distance_map(a, d, lim)
            coarse = float(np.median(ma.edge_lengths())) > lim
            hint = " · maillage grossier : Remaillage > Raffiner pour une carte plus fine" if coarse else ""
            text = (f"Distance de {a.name} à {b.name} : min {d.min():+.3f} mm · max {d.max():+.3f} mm · "
                    f"couleurs de −{lim:.2f} (rouge, pénètre) à +{lim:.2f} mm (bleu, écarté) · "
                    f"Analyse > Effacer l'analyse pour revenir{hint}")
            self.statusBar().showMessage(text)
            self._show_measure(text)

        self.tasks.run("Carte des distances…", lambda: an.distance_map(ma, mb), done, self._error)

    def run_diagnostic(self):
        from .ui.diagnostic_dialog import DiagnosticDialog
        obj = self.doc.active
        if obj is None:
            return
        old = getattr(self, "_diag_dlg", None)
        if old is not None and old.isVisible():
            if old.obj is obj:
                old.raise_()
                old.analyse()
                return
            old.close()
        self._diag_dlg = DiagnosticDialog(self, obj)
        self._diag_dlg.show()

    def run_thickness(self):
        from PySide6.QtWidgets import QComboBox, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel
        from .core import diagnostics as dg
        obj = self.doc.active
        if obj is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Épaisseur de paroi")
        form = QFormLayout(dlg)
        tmin = QDoubleSpinBox()
        tmin.setRange(0.01, 1000)
        tmin.setDecimals(2)
        tmin.setSingleStep(0.1)
        tmin.setSuffix(" mm")
        tmin.setValue(float(self.settings.value("diag/tmin", 1.0)) or 1.0)
        tmin.setToolTip("En rouge : plus fin que cette valeur.")
        form.addRow("Épaisseur minimale", tmin)
        method = QComboBox()
        method.addItems(dg.THICKNESS_METHODS)
        method.setCurrentIndex(int(self.settings.value("diag/method", 0)))
        form.addRow("Méthode", method)
        hint = QLabel("Rayon : distance à la paroi d'en face, vers l'intérieur. Sphère : diamètre de la plus "
                      "grosse boule intérieure (plus sévère près des arêtes et des pointes).")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray")
        form.addRow(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.Accepted:
            return
        self.settings.setValue("diag/tmin", tmin.value())
        self.settings.setValue("diag/method", method.currentIndex())
        t_min, meth = tmin.value(), method.currentText()
        mesh = obj.world_mesh()
        diag = float(np.linalg.norm(np.ptp(mesh.vertices, axis=0)))
        self.tasks.run("Épaisseur de paroi…",
                       lambda: dg.thickness(mesh, meth, max_thickness=max(20 * t_min, 0.5 * diag)),
                       lambda t, s: self.show_thickness(obj, t, t_min, s), self._error)

    def run_shapes(self):
        from PySide6.QtWidgets import QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel
        from .core import primitives as pm
        obj = self.doc.active
        if obj is None:
            return
        mesh = obj.world_mesh()
        size = float(np.linalg.norm(np.ptp(mesh.vertices, axis=0))) if mesh.n_vertices else 1.0
        dlg = QDialog(self)
        dlg.setWindowTitle("Reconnaître les formes")
        form = QFormLayout(dlg)
        ftol = QDoubleSpinBox()
        ftol.setRange(0.001, 5.0)
        ftol.setDecimals(3)
        ftol.setSingleStep(0.01)
        ftol.setSuffix(" mm")
        ftol.setValue(float(self.settings.value("step/fit_tol", max(0.01, round(2e-4 * size, 3)))))
        form.addRow("Tolérance des formes", ftol)
        angle = QDoubleSpinBox()
        angle.setRange(5, 89)
        angle.setSuffix(" °")
        angle.setValue(float(self.settings.value("step/sharp", 30.0)))
        form.addRow("Arêtes vives à partir de", angle)
        hint = QLabel("Maillage issu de CAO : 0,01 à 0,02 mm. Scan ou pièce imprimée : 0,05 à 0,2 mm.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray")
        form.addRow(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.Accepted:
            return
        self.settings.setValue("step/fit_tol", ftol.value())
        self.settings.setValue("step/sharp", angle.value())
        tol, sharp = ftol.value(), angle.value()

        def job():
            try:
                return pm.segment_primitives(mesh, tol, sharp, max_zones=1500)
            except pm.OrganicShape:
                return None

        def done(res, seconds):
            if res is None:
                self._show_measure(f"Formes de {obj.name} : forme organique, pas de plans / cylindres / cônes / "
                                   f"sphères / tores à reconnaître ({seconds:.1f} s). Pour le STEP : « Surfaces B-spline ».")
                return
            label, prims = res
            if obj not in self.doc.objects or len(label) != obj.mesh.n_faces:
                return
            kinds = ["plane", "cylinder", "cone", "sphere", "torus"]
            code = np.array([-1 if p is None else kinds.index(p.kind) for p in prims], np.int64)[label]
            self.viewport.show_category_map(
                obj, code, [(0.62, 0.66, 0.74), (0.25, 0.55, 0.95), (0.95, 0.60, 0.15), (0.35, 0.78, 0.40),
                            (0.85, 0.35, 0.75)],
                ["plan", "cylindre", "cône", "sphère", "tore (congé)"], "Formes")
            self._show_measure(f"Formes de {obj.name} : {pm.summary(prims, label)} (gris = forme libre → "
                               f"B-spline) · {seconds:.2f} s · Analyse › Effacer l'analyse pour revenir")

        self.tasks.run("Reconnaissance des formes…", job, done, self._error)

    def show_thickness(self, obj, t, t_min, seconds=None):
        from .core import diagnostics as dg
        if obj not in self.doc.objects or len(t) != obj.mesh.n_faces:
            return
        _, area = dg.face_normals_areas(obj.world_mesh())
        ok = np.isfinite(t)
        if not ok.any():
            self._show_measure("Épaisseur : aucune paroi en face (pièce ouverte ou normales inversées ? "
                               "Analyse › Diagnostic)")
            return
        tt = t[ok]
        t_max = float(max(3 * t_min, np.percentile(tt, 95)))
        self.viewport.show_thickness_map(obj, t, t_min, t_max)
        thin = ok & (t < t_min)
        pct = 100 * area[thin].sum() / max(area[ok].sum(), 1e-300)
        nan_pct = 100 * area[~ok].sum() / max(area.sum(), 1e-300)
        wa = np.average(tt, weights=np.maximum(area[ok], 1e-300))
        text = (f"Épaisseur de {obj.name} : min {tt.min():.3f} mm · moyenne {wa:.3f} mm · "
                f"{pct:.1f} % de la surface sous {t_min:g} mm (rouge)"
                + (f" · {nan_pct:.1f} % sans paroi en face (gris)" if nan_pct >= 0.05 else "")
                + (f" · {seconds:.2f} s" if seconds is not None else "")
                + " · Analyse › Effacer l'analyse pour revenir")
        self._show_measure(text)

    def _error(self, msg: str, tb: str):
        from .log import log
        log.warning("erreur affichée : %s", msg)
        box = QMessageBox(QMessageBox.Warning, "Atlas-Fab", msg, parent=self)
        if tb:
            box.setDetailedText(tb)
        box.exec()

    # ================================================================ édition
    def undo(self):
        self.doc.undo()
        self._update_actions()

    def redo(self):
        self.doc.redo()
        self._update_actions()

    def delete_active(self):
        if self.viewport.tool == "edit" and self.doc.active is not None and \
                len(self.viewport.edit_selection(self.doc.active)):
            self.edit_action("delete")
            return
        objs = self.panel.selected_objects()
        if len(objs) > 1:
            return self.objects_action("delete")
        if self.doc.active is not None:
            self.doc.remove(self.doc.active)

    # ------------------------------------------------------------ plusieurs objets (liste Scène)
    def objects_action(self, action: str):
        """Action sur les objets sélectionnés dans la liste (Ctrl / Maj + clic) : une seule étape d'annulation."""
        objs = self.panel.selected_objects()
        if not objs:
            return
        doc = self.doc
        n = len(objs)
        if action in ("show", "hide", "isolate", "show_all"):
            with doc.labelled("Visibilité"), doc.group():
                for o in doc.objects:
                    if action == "show_all":
                        doc.set_visible(o, True)
                    elif action == "isolate":
                        doc.set_visible(o, o in objs)
                    elif o in objs:
                        doc.set_visible(o, action == "show")
            return
        if action == "delete":
            with doc.labelled(f"Suppression · {n} objet(s)"), doc.group():
                for o in objs:
                    doc.remove(o)
            return
        if action == "duplicate":
            with doc.labelled(f"Duplication · {n} objet(s)"), doc.group():
                for o in objs:
                    doc.set_active(o)
                    self.duplicate_active()
            return
        if action in ("group", "ungroup"):
            name = None
            if action == "group":
                existing = sorted({o.group for o in doc.objects if o.group})
                name, ok = QInputDialog.getItem(self, "Grouper", f"Nom du groupe ({n} objet(s)) :",
                                                existing or [doc.unique_name("Groupe")], 0, True)
                if not ok or not name.strip():
                    return
                name = name.strip()
            for o in objs:
                o.group = name
            doc.set_modified(True)
            self.panel.rebuild()
            return
        if action in ("union", "difference", "intersection", "merge"):
            return self.boolean_objects(action, objs)

    def boolean_objects(self, kind: str, objs: list):
        """Union / différence (l'actif moins les autres) / intersection de plusieurs objets, ou simple fusion des
        maillages. Résultat : un nouvel objet, les objets d'origine sont cachés (Ctrl+Z revient en arrière)."""
        from .core.mesh import Mesh
        if len(objs) < 2:
            QMessageBox.information(self, "Atlas-Fab", "Sélectionnez au moins deux objets dans la liste "
                                    "(Ctrl ou Maj + clic).")
            return
        first = self.doc.active if self.doc.active in objs else objs[0]
        others = [o for o in objs if o is not first]
        label = {"union": "union", "difference": "différence", "intersection": "intersection",
                 "merge": "fusion"}[kind]

        def compute():
            meshes = [o.world_mesh() for o in [first] + others]
            if kind == "merge":
                V, F, k = [], [], 0
                for m in meshes:
                    V.append(m.vertices)
                    F.append(m.faces + k)
                    k += m.n_vertices
                return Mesh(np.vstack(V), np.vstack(F))
            mans = [m.to_manifold() for m in meshes]
            acc = mans[0]
            for m in mans[1:]:
                acc = acc + m if kind == "union" else acc - m if kind == "difference" else acc ^ m
            out = Mesh.from_manifold(acc)
            if out.n_faces == 0:
                raise ValueError("Résultat vide (les objets ne se touchent pas ?).")
            return out

        def done(mesh, seconds):
            with self.doc.labelled(f"{label.capitalize()} · {len(objs)} objets"), self.doc.group():
                res = self.doc.apply_result(first, mesh, label, True)
                for o in others:
                    self.doc.set_visible(o, False)
            if res is not None:
                res.name = f"{first.name} · {label} ({len(objs)})"
                self.doc.notify(res)
            self.statusBar().showMessage(f"{label.capitalize()} de {len(objs)} objets · {seconds:.2f} s", 6000)

        self.tasks.run(f"{label.capitalize()} de {len(objs)} objets…", compute, done, self._error)

    def duplicate_active(self):
        o = self.doc.active
        if o is None:
            return
        c = SceneObject(name=o.name, mesh=o.mesh.copy(), color=o.color, opacity=o.opacity,
                        visible=o.visible, scale=o.scale.copy(), translation=o.translation.copy(),
                        rotation=o.rotation.copy(), source_brep=o.source_brep)
        from .core.cadsolid import copy_cad
        c.cad = copy_cad(o.cad)
        c.material = o.material
        c.group = o.group
        self.doc.add(c)

    def bake_active(self):
        if self.doc.active is not None:
            self.doc.bake_transform(self.doc.active)

    # ================================================================ atelier CAO
    def new_sketch(self, preset: str | None):
        from .core.cad import SketchObject
        from .core.sketch import PRESETS, preset_plane
        self.cad_dock.show()
        self.cad_dock.raise_()
        if preset is None:
            items = [f"Plan {n}" for n in PRESETS] + ["Plan décalé…"]
            cplanes = {f"Sur « {q['name']} » (plan de construction)": q["id"] for q in self.doc.planes}
            items += list(cplanes) + ["Nouveau plan de construction…"]
            if self.viewport.last_pick:
                items.insert(0, "Sur la face cliquée")
            elif self.doc.active is not None and self.doc.active.selection is not None and \
                    np.any(self.doc.active.selection):
                items.insert(0, "Sur la face cliquée")
            choice, ok = QInputDialog.getItem(self, "Nouvelle esquisse", "Plan de l'esquisse :", items, 0, False)
            if not ok:
                return
            if choice == "Sur la face cliquée":
                return self.sketch_on_face()
            if choice in cplanes:
                return self.sketch_on_plane(cplanes[choice])
            if choice.startswith("Nouveau plan"):
                q = self.new_plane()
                return self.sketch_on_plane(q["id"]) if q else None
            preset = "offset" if choice.startswith("Plan décalé") else choice[5:]
        if preset == "offset":
            name, ok = QInputDialog.getItem(self, "Plan décalé", "Parallèle à :", list(PRESETS), 0, False)
            if not ok:
                return
            off, ok = QInputDialog.getDouble(self, "Plan décalé", "Décalage (mm, le long de la normale) :", 10.0,
                                             -1e5, 1e5, 3)
            if not ok:
                return
            plane = preset_plane(name, off)
        else:
            plane = preset_plane(preset, 0.0)
        sk = SketchObject(self.doc.unique_name("Esquisse"), plane)
        self.doc.sketches.append(sk)
        self.doc.sketchesChanged.emit()
        self.edit_sketch(sk)

    def sketch_on_face(self):
        from .core.cad import SketchObject, plane_from_pick
        pick = self.viewport.last_pick
        obj = self.doc.active
        sel = obj.selection if obj is not None else None
        if sel is not None and np.any(sel):
            # faces choisies au pinceau / à la zone : plan moyen (normale pondérée par l'aire, centre de la zone)
            wm = obj.world_mesh()
            v, F = wm.vertices, wm.faces[sel]
            cr = np.cross(v[F[:, 1]] - v[F[:, 0]], v[F[:, 2]] - v[F[:, 0]])
            n = cr.sum(axis=0)
            if np.linalg.norm(n) < 1e-12:
                QMessageBox.information(self, "Atlas-Fab", "Les faces choisies ne forment pas une surface orientée : "
                                        "choisissez une seule face plane.")
                return
            n = n / np.linalg.norm(n)
            area = np.linalg.norm(cr, axis=1)
            p = (v[F].mean(axis=1) * area[:, None]).sum(axis=0) / max(area.sum(), 1e-30)
            spread = float(np.max(np.abs((v[F].reshape(-1, 3) - p) @ n)))
            if spread > 0.05:
                self.statusBar().showMessage(f"Faces choisies non planes (écart {spread:.2f} mm) : esquisse posée sur "
                                             "leur plan moyen.", 8000)
        elif pick and pick.get("cell", -1) >= 0:
            obj = pick["obj"]
            wm = obj.world_mesh()
            f = wm.faces[pick["cell"]]
            v = wm.vertices
            n = np.cross(v[f[1]] - v[f[0]], v[f[2]] - v[f[0]])
            n = n / max(np.linalg.norm(n), 1e-30)
            # origine : le point cliqué projeté sur le plan de la face (plan exact de la face plane)
            p = pick["point"] - ((pick["point"] - v[f[0]]) @ n) * n
        else:
            QMessageBox.information(self, "Atlas-Fab", "Désignez d'abord la face où poser l'esquisse : peignez-la au "
                                    "pinceau de sélection, ou cliquez-la avec l'outil Navigation (Échap). "
                                    "Puis relancez « Esquisse sur la face ».")
            return
        up = np.array(self.viewport.camera.GetViewUp())
        plane = plane_from_pick(p, n, up)
        sk = SketchObject(self.doc.unique_name("Esquisse"), plane)
        sk.ref_object = obj.id
        self.doc.sketches.append(sk)
        self.doc.sketchesChanged.emit()
        self.edit_sketch(sk)

    def edit_sketch(self, sk):
        from .core.sketch import projection_on_plane, section_on_plane
        from .ui.sketcher import SketchEditor
        if sk is None:
            sk = self.cad_panel.current()
        if sk is None or self.sketch_editor is not None:
            return
        refs = []
        ref = self.doc.get(sk.ref_object) if sk.ref_object is not None else self.doc.active
        if ref is not None:
            try:
                wm = ref.world_mesh()
                import copy as _copy
                refs = section_on_plane(wm, sk.plane)
                # plan posé sur une face : la section y est vide ou en miettes (triangles couchés dans le plan) ;
                # un plan très légèrement dedans donne le vrai contour
                pl = _copy.copy(sk.plane)
                pl.origin = sk.plane.origin - sk.plane.n * 1e-3
                inside = section_on_plane(wm, pl)

                def _area(polys):
                    return sum(abs(0.5 * (np.asarray(q)[:, 0] @ np.roll(np.asarray(q)[:, 1], -1)
                                          - np.asarray(q)[:, 1] @ np.roll(np.asarray(q)[:, 0], -1))) for q in polys)
                if inside and (not refs or (len(inside) < len(refs) and _area(inside) >= _area(refs))):
                    refs = inside
                if not refs:
                    refs = projection_on_plane(wm, sk.plane)
            except Exception:  # noqa: BLE001
                refs = []
        ed = SketchEditor(sk, refs, self)
        ed.finished.connect(self._sketch_done)
        self.sketch_editor = ed
        self._center.addWidget(ed)
        self._center.setCurrentWidget(ed)
        # tous les panneaux latéraux sont masqués pendant l'esquisse : l'éditeur a besoin de la largeur
        sketch_hidden = [d for d in self.findChildren(QDockWidget) if not d.isFloating()]
        self._docks_before = [d for d in sketch_hidden if d.isVisible()]
        for d in sketch_hidden:
            d.hide()
        for tb in self.findChildren(QToolBar):
            tb.setEnabled(False)
        QTimer.singleShot(0, ed.canvas.fit)
        self.statusBar().showMessage(f"Édition de « {sk.name} » — « Terminer l'esquisse » pour revenir à la vue 3D")

    def _sketch_done(self, ok: bool):
        ed = self.sketch_editor
        self.sketch_editor = None
        self._center.setCurrentWidget(self._view_container)
        self._center.removeWidget(ed)
        ed.deleteLater()
        for tb in self.findChildren(QToolBar):
            tb.setEnabled(True)
        for d in getattr(self, "_docks_before", []):
            d.show()
        self.cad_dock.show()
        self.cad_dock.raise_()
        self.doc.sketchesChanged.emit()
        sk = ed.sketch
        self.statusBar().showMessage(f"Esquisse « {sk.name} » : {sk.status()}" if ok else "Modifications abandonnées")
        if ok and ed.undo_stack:
            self.recompute_parts_for(sk)

    # ---------------------------------------------------------------- pièces CAO paramétriques
    @staticmethod
    def is_cad_part(obj) -> bool:
        return obj is not None and (obj.cad is not None or obj.source_brep is not None)

    def run_feature(self, kind: str, sk, edit: tuple | None = None):
        """Fonction volumique. Sur une pièce CAO (ou un STEP importé) : ajoutée à l'arbre de construction et
        recalculée en solide exact. Sur un maillage (scan…) : booléen sur le maillage (non paramétrique).
        edit = (objet, id de fonction) : modifier une fonction existante de l'arbre."""
        from .core import cadsolid as CS
        from .core.cad import FEATURES, RESULTS, apply_feature, feature_solid
        from .core.document import SceneObject
        from .core.sketch import EXTRUDE_DIRS
        from .ui.cad_panel import FeatureDialog
        feat = None
        if edit is not None:
            obj, fid = edit
            feat = next((f for f in obj.cad["features"] if f["id"] == fid), None)
            if feat is None:
                return
            sk = CS.sketches_by_uid(self.doc).get(feat["sketch"])
            if sk is None:
                QMessageBox.warning(self, "Atlas-Fab", "L'esquisse de cette fonction a été supprimée.")
                return
            kind = feat["kind"]
        if sk is None:
            sk = self.cad_panel.current()
        if sk is None:
            QMessageBox.information(self, "Atlas-Fab", "Créez ou choisissez d'abord une esquisse (Atelier CAO).")
            return
        dlg = FeatureDialog(self, sk, kind, feature=feat, part=edit[0] if edit else None)
        accepted = dlg.exec() == QDialog.Accepted
        self.viewport.clear_overlay("cad_preview")
        if not accepted:
            return
        p = dlg.params()
        target = dlg.target_obj()
        ridx = dlg.result.currentIndex()
        label = FEATURES[kind].split(" (")[0]

        # ------------------------------------------------ modification d'une fonction de l'arbre
        if feat is not None:
            obj = edit[0]
            cad = CS.copy_cad(obj.cad)
            f = next(x for x in cad["features"] if x["id"] == feat["id"])
            f["params"] = p
            f["exprs"] = dlg.exprs()
            if f["op"] != "new":
                f["op"] = ("add", "add", "cut", "common")[ridx]
            self.rebuild_part(obj, cad, f"Modifier {f['name']} · {obj.name}")
            return

        # ------------------------------------------------ nouvelle pièce CAO
        if target is None:
            cad = dict(base=None, features=[CS.new_feature(kind, f"{label} 1", sk.uid, p, "new")])
            cad["features"][0]["exprs"] = dlg.exprs()
            sketches = CS.sketches_by_uid(self.doc)
            values = self.doc.param_values()

            def fn_new():
                shape, states = CS.rebuild(cad, sketches, values=values)
                return shape, states, CS.mesh_of(shape)

            def done_new(res, seconds):
                shape, states, mesh = res
                obj = SceneObject(self.doc.unique_name("Pièce"), mesh, source_brep=shape)
                obj.cad = cad
                with self.doc.labelled(f"{label} · nouvelle pièce"):
                    self.doc.add(obj)
                self.doc.set_active(obj)
                self.statusBar().showMessage(f"{label} : nouvelle pièce CAO « {obj.name} » · volume "
                                             f"{CS.volume(shape) / 1000:.3f} cm³ · {seconds:.2f} s", 10000)

            self.tasks.run(f"{FEATURES[kind]} en cours…", fn_new, done_new, self._error)
            return

        # ------------------------------------------------ ajout à une pièce CAO existante
        if self.is_cad_part(target):
            cad = CS.copy_cad(target.cad) or dict(base=target.source_brep, features=[])
            n = sum(1 for f in cad["features"] if f["kind"] == kind) + 1
            to_local = np.linalg.inv(target.matrix()) if target.has_transform() else None
            op = ("new", "add", "cut", "common")[ridx]
            cad["features"].append(CS.new_feature(kind, f"{label} {n}", sk.uid, p, op, to_local))
            cad["features"][-1]["exprs"] = dlg.exprs()
            self.rebuild_part(target, cad, f"{label} {n} · {target.name}", new_feature=True)
            return

        # ------------------------------------------------ maillage (scan…) : booléen direct, non paramétrique
        result = dlg.result.currentText()
        if p.get("through"):
            p["through_len"] = float(np.ptp(target.world_mesh().vertices, axis=0).max() * 2 + 10)
            p["direction"] = EXTRUDE_DIRS[2]
        tmesh = target.world_mesh()

        def fn():
            return apply_feature(feature_solid(sk, kind, p), tmesh, kind, result)

        def done(mesh, seconds):
            obj = self.doc.apply_result(target, mesh, label.lower(), False)
            self.doc.features.append(f"{label} · {sk.name} → {obj.name} ({result.split(' (')[0]})")
            self.doc.sketchesChanged.emit()
            self.statusBar().showMessage(f"{label} sur le maillage « {obj.name} » (non paramétrique) · "
                                         f"{nb(mesh.n_faces)} triangles · {seconds:.2f} s", 10000)

        self.tasks.run(f"{FEATURES[kind]} en cours…", fn, done, self._error)

    def rebuild_part(self, obj, cad: dict, label: str, new_feature: bool = False, quiet: bool = False):
        """Recalcule l'arbre `cad` de la pièce et l'applique (une étape d'annulation). Une fonction en erreur :
        message ; une NOUVELLE fonction en erreur n'est pas ajoutée."""
        from .core import cadsolid as CS
        sketches = CS.sketches_by_uid(self.doc)
        values = self.doc.param_values()

        def fn():
            shape, states = CS.rebuild(cad, sketches, values=values)
            return shape, states, CS.mesh_of(shape)

        def done(res, seconds):
            shape, states, mesh = res
            errors = [(f["name"], st) for f, st in zip(cad["features"], states) if st.startswith("erreur")]
            if errors and new_feature and states[-1].startswith("erreur"):
                QMessageBox.warning(self, "Atelier CAO", f"« {errors[0][0]} » impossible : {errors[0][1][9:]}.")
                return
            cad["states"] = states
            self.doc.set_cad(obj, cad, shape, mesh, label)
            if errors:
                if not quiet:
                    QMessageBox.warning(self, "Atelier CAO", "Pièce recalculée jusqu'à l'erreur :\n" + "\n".join(
                        f"• {n} : {st[9:]}" for n, st in errors) + "\n\nModifiez ou désactivez la fonction en "
                        "rouge dans l'arbre (Ctrl+Z pour revenir).")
            else:
                self.statusBar().showMessage(f"{label} · volume {CS.volume(shape) / 1000:.3f} cm³ · "
                                             f"{nb(mesh.n_faces)} triangles · {seconds:.2f} s", 10000)
            self.cad_panel.refresh()

        self.tasks.run(f"Recalcul de « {obj.name} »…", fn, done, self._error)

    def recompute_parts_for(self, sk):
        """Esquisse modifiée : les pièces qui l'utilisent sont recalculées."""
        from .core import cadsolid as CS
        for obj in list(self.doc.objects):
            if CS.uses_sketch(obj.cad, sk.uid):
                self.rebuild_part(obj, CS.copy_cad(obj.cad), f"Esquisse « {sk.name} » modifiée · {obj.name}")

    def cad_tree_action(self, obj, fid, action: str):
        from PySide6.QtWidgets import QInputDialog
        from .core import cadsolid as CS
        if obj is None or obj.cad is None:
            return
        cad = CS.copy_cad(obj.cad)
        feats = cad["features"]
        k = next((i for i, f in enumerate(feats) if f["id"] == fid), None)
        if k is None:
            return
        f = feats[k]
        if action == "edit":
            if f["kind"] == "hole":
                self.run_hole(None, edit=(obj, fid))
            elif f["kind"] in ("fillet", "chamfer", "shell"):
                self.run_modifier(f["kind"], edit=(obj, fid))
            elif f["kind"] == "pattern":
                self.run_pattern(edit=(obj, fid))
            else:
                self.run_feature(f["kind"], None, edit=(obj, fid))
            return
        if action == "sketch":
            sk = CS.sketches_by_uid(self.doc).get(f.get("sketch"))
            if sk is not None:
                self.edit_sketch(sk)
            elif not f.get("sketch"):
                QMessageBox.information(self, "Atelier CAO", f"« {f['name']} » n'a pas d'esquisse : modifiez ses "
                                        "réglages (double-clic).")
            return
        if action == "rename":
            name, ok = QInputDialog.getText(self, "Renommer", "Nom de la fonction :", text=f["name"])
            if not ok or not name.strip():
                return
            f["name"] = name.strip()
            with self.doc.labelled(f"Renommer {name.strip()}"):
                self.doc._push(("modify", obj.id, obj.snapshot()))
                obj.cad = cad
            self.cad_panel.refresh()
            return
        if action == "suppress":
            if f["op"] == "new" and cad.get("base") is None and not f.get("suppressed"):
                QMessageBox.information(self, "Atelier CAO", "La première fonction crée le corps de la pièce : "
                                        "elle ne peut pas être désactivée.")
                return
            f["suppressed"] = not f.get("suppressed")
            label = f"{'Désactiver' if f['suppressed'] else 'Réactiver'} {f['name']}"
        elif action == "delete":
            users = [x["name"] for x in feats if x["kind"] == "pattern" and fid in x["params"].get("features", [])]
            if users:
                QMessageBox.information(self, "Atelier CAO", f"« {f['name']} » est répétée par : {', '.join(users)}. "
                                        "Modifiez ou supprimez d'abord la répétition.")
                return
            if k == 0 and cad.get("base") is None:
                if len(feats) > 1:
                    QMessageBox.information(self, "Atelier CAO", "La première fonction crée le corps : supprimez "
                                            "d'abord les suivantes, ou supprimez l'objet.")
                    return
            if QMessageBox.question(self, "Atelier CAO", f"Supprimer la fonction « {f['name']} » ? La pièce sera "
                                    "recalculée sans elle (Ctrl+Z pour revenir).") != QMessageBox.Yes:
                return
            if len(feats) == 1 and cad.get("base") is None:
                self.doc.remove(obj)
                return
            del feats[k]
            label = f"Supprimer {f['name']}"
        elif action in ("up", "down"):
            j = k - 1 if action == "up" else k + 1
            if j < 0 or j >= len(feats) or (min(j, k) == 0 and cad.get("base") is None):
                return
            feats[k], feats[j] = feats[j], feats[k]
            label = f"Déplacer {f['name']}"
        else:
            return
        self.rebuild_part(obj, cad, f"{label} · {obj.name}")

    # ---------------------------------------------------------------- perçages, congés, coque, répétitions
    def _feature_of(self, edit):
        if edit is None:
            return None, None
        obj, fid = edit
        return obj, next((f for f in (obj.cad or {}).get("features", []) if f["id"] == fid), None)

    def run_hole(self, sk=None, edit=None):
        from .core import cadsolid as CS
        from .core.cad import RESULTS, apply_feature
        from .ui.cad_features import HoleDialog
        obj, feat = self._feature_of(edit)
        if feat is not None:
            sk = CS.sketches_by_uid(self.doc).get(feat["sketch"])
            if sk is None:
                QMessageBox.warning(self, "Atlas-Fab", "L'esquisse de ce perçage a été supprimée.")
                return
        sk = sk or self.cad_panel.current()
        if sk is None:
            QMessageBox.information(self, "Perçage", "Créez d'abord une esquisse sur la face à percer (Esquisse sur "
                                    "la face cliquée) et placez-y des POINTS aux centres des trous.")
            return
        dlg = HoleDialog(self, sk, feat, obj)
        if dlg.exec() != QDialog.Accepted:
            return
        p, ex, target = dlg.params(), dlg.exprs(), dlg.target_obj()
        if feat is not None:
            cad = CS.copy_cad(obj.cad)
            f = next(x for x in cad["features"] if x["id"] == feat["id"])
            f["params"], f["exprs"] = p, ex
            self.rebuild_part(obj, cad, f"Modifier {f['name']} · {obj.name}")
            return
        if target is None:
            return
        if self.is_cad_part(target):
            cad = CS.copy_cad(target.cad) or dict(base=target.source_brep, features=[])
            n = sum(1 for f in cad["features"] if f["kind"] == "hole") + 1
            to_local = np.linalg.inv(target.matrix()) if target.has_transform() else None
            f = CS.new_feature("hole", f"Perçage {n}", sk.uid, p, "cut", to_local)
            f["exprs"] = ex
            cad["features"].append(f)
            self.rebuild_part(target, cad, f"Perçage {n} ({CS.hole_label(p)}) · {target.name}", new_feature=True)
            return
        tmesh = target.world_mesh()
        through = float(np.ptp(tmesh.vertices, axis=0).max() * 2 + np.abs(tmesh.vertices).max() + 10)

        def fn():
            tool = CS.mesh_of(CS.hole_tool(sk, p, through)).to_manifold()
            return apply_feature(tool, tmesh, "pocket", RESULTS[2])

        def done(mesh, seconds):
            o = self.doc.apply_result(target, mesh, "perçage", False)
            self.doc.features.append(f"Perçage {CS.hole_label(p)} · {sk.name} → {o.name}")
            self.doc.sketchesChanged.emit()
            self.statusBar().showMessage(f"Perçage sur le maillage « {o.name} » (non paramétrique) · "
                                         f"{seconds:.2f} s", 10000)

        self.tasks.run("Perçage en cours…", fn, done, self._error)

    def _cad_target(self, title, what):
        obj = self.doc.active
        if obj is None or not self.is_cad_part(obj):
            QMessageBox.information(self, title, f"{what} s'applique à une pièce CAO (ou un STEP importé) : "
                                    "sélectionnez-la d'abord dans la scène."
                                    + ("\nPour un maillage (scan, STL) : Maillage › Congés." if title != "Répétition"
                                       else ""))
            return None
        return obj

    def run_modifier(self, kind: str, edit=None):
        from .core import cadsolid as CS
        from .ui.cad_features import ModifierDialog
        title = {"fillet": "Congé", "chamfer": "Chanfrein", "shell": "Coque"}[kind]
        old = getattr(self, "_mod_dlg", None)
        if old is not None and old.isVisible():
            old.raise_()
            return
        obj, feat = self._feature_of(edit)
        if feat is None:
            obj = self._cad_target(title, f"Le {title.lower()} 3D" if kind != "shell" else "La coque")
            if obj is None:
                return

        def done(dlg):
            p, ex = dlg.params(), dlg.exprs()
            if feat is not None:
                cad = CS.copy_cad(obj.cad)
                f = next(x for x in cad["features"] if x["id"] == feat["id"])
                f["params"], f["exprs"] = p, ex
                self.rebuild_part(obj, cad, f"Modifier {f['name']} · {obj.name}")
                return
            cad = CS.copy_cad(obj.cad) or dict(base=obj.source_brep, features=[])
            n = sum(1 for f in cad["features"] if f["kind"] == kind) + 1
            f = CS.new_feature(kind, f"{title} {n}", None, p, "add")
            f["exprs"] = ex
            cad["features"].append(f)
            self.rebuild_part(obj, cad, f"{title} {n} · {obj.name}", new_feature=True)

        try:
            self._mod_dlg = ModifierDialog(self, obj, kind, feat, done)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, title, f"Impossible d'ouvrir la fonction : {exc}")
            return
        self.set_tool("nav")
        self._mod_dlg.show()

    def run_pattern(self, edit=None):
        from .core import cadsolid as CS
        from .ui.cad_features import PatternDialog
        obj, feat = self._feature_of(edit)
        if feat is None:
            obj = self._cad_target("Répétition", "La répétition 3D")
            if obj is None:
                return
        if obj.cad is None:
            obj_cad = dict(base=obj.source_brep, features=[])
        else:
            obj_cad = obj.cad
        dlg = PatternDialog(self, obj, feat, cad=obj_cad)
        if dlg.exec() != QDialog.Accepted:
            return
        p, ex = dlg.params(), dlg.exprs()
        if feat is not None:
            cad = CS.copy_cad(obj.cad)
            f = next(x for x in cad["features"] if x["id"] == feat["id"])
            f["params"], f["exprs"] = p, ex
            self.rebuild_part(obj, cad, f"Modifier {f['name']} · {obj.name}")
            return
        cad = CS.copy_cad(obj.cad) or dict(base=obj.source_brep, features=[])
        n = sum(1 for f in cad["features"] if f["kind"] == "pattern") + 1
        name = ("Symétrie" if p["type"] == "Symétrie" else "Répétition") + f" {n}"
        f = CS.new_feature("pattern", name, None, p, "add")
        f["exprs"] = ex
        cad["features"].append(f)
        self.rebuild_part(obj, cad, f"{name} · {obj.name}", new_feature=True)

    # ---------------------------------------------------------------- variables de conception
    def variable_users(self, name: str) -> list:
        from .core.params import used_in_text
        out = [f"variable {r['name']}" for r in self.doc.params if r["name"] != name and used_in_text(name, r["expr"])]
        for sk in self.doc.sketches:
            if any(c.get("expr") and used_in_text(name, c["expr"]) for c in sk.model.cons):
                out.append(f"esquisse {sk.name}")
        for o in self.doc.objects:
            for f in (o.cad or {}).get("features", []):
                if any(used_in_text(name, e) for e in (f.get("exprs") or {}).values()):
                    out.append(f"{o.name} › {f['name']}")
        for q in self.doc.planes:
            if any(used_in_text(name, e) for e in (q.get("exprs") or {}).values()):
                out.append(f"plan {q['name']}")
        return out

    # ------------------------------------------------------------ lot 7C : DXF, masse, plan, assemblage
    def import_dxf_sketch(self, path=None, fix=None):
        from .core.cad import SketchObject
        from .core.sketch import preset_plane
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Importer un DXF", "", "Dessin DXF (*.dxf)")
            if not path:
                return
        sk = SketchObject(self.doc.unique_name(Path(path).stem), preset_plane("XY (dessus)", 0.0))
        self.doc.sketches.append(sk)
        self.doc.sketchesChanged.emit()
        self.edit_sketch(sk)
        if self.sketch_editor is not None:
            return self.sketch_editor.import_dxf(path, fix)

    def export_dxf_sketch(self, path=None):
        from .core import dxf as X
        sk = self.cad_panel.current()
        if sk is None:
            QMessageBox.information(self, "Atlas-Fab", "Choisissez d'abord une esquisse dans le panneau CAO.")
            return
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Exporter l'esquisse en DXF", f"{sk.name}.dxf",
                                                  "Dessin DXF (*.dxf)")
            if not path:
                return
        X.write(path, X.sketch_items(sk.model))
        self.statusBar().showMessage(f"Esquisse exportée : {path}", 6000)
        return path

    def open_mass(self):
        from .ui.cad_tools import MassDialog
        if self.doc.active is not None:
            MassDialog(self, self.doc.active).exec()

    def open_drawing(self):
        from .ui.cad_tools import DrawingDialog
        if self.doc.active is not None:
            DrawingDialog(self, self.doc.active).exec()

    def open_assembly(self):
        from .ui.cad_tools import AssemblyDialog
        if getattr(self, "_asm_dlg", None) is not None:
            self._asm_dlg.raise_()
            return self._asm_dlg
        if len(self.doc.objects) < 2:
            QMessageBox.information(self, "Assemblage", "Il faut au moins deux pièces dans la scène.")
            return
        self._asm_dlg = AssemblyDialog(self)
        self._asm_dlg.show()
        return self._asm_dlg

    def open_bom(self):
        from .ui.cad_tools import BomDialog
        if self.doc.objects:
            BomDialog(self).exec()

    def open_variables(self):
        from .ui.cad_features import VariablesDialog
        dlg = VariablesDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.doc.params = dlg.rows()
        self.doc.set_modified(True)
        self.apply_variables()
        self.cad_panel.refresh()

    def apply_variables(self):
        """Variables modifiées : plans, cotes d'esquisse puis pièces recalculés."""
        from .core import cadsolid as CS
        from .core import planes as PL
        from .core.params import ExprError, evaluate
        vals = self.doc.param_values()
        errors = []
        for q in self.doc.planes:
            errors += PL.resolve(q, vals)
        self._planes_moved(rebuild=False)
        for sk in self.doc.sketches:
            changed = False
            for c in sk.model.cons:
                if c.get("expr"):
                    try:
                        v = evaluate(c["expr"], vals)
                    except ExprError as exc:
                        errors.append(f"esquisse {sk.name} : {exc}")
                        continue
                    if c.get("value") != v:
                        c["value"] = v
                        changed = True
            if changed and not sk.model.solve()["ok"]:
                errors.append(f"esquisse {sk.name} : les nouvelles cotes sont incompatibles avec ses contraintes")
        self.viewport.draw_sketches(self.doc.sketches)
        for o in list(self.doc.objects):
            if o.cad is not None:
                self.rebuild_part(o, CS.copy_cad(o.cad), f"Variables · {o.name}", quiet=True)
        if errors:
            QMessageBox.warning(self, "Variables", "\n".join(errors[:12]))

    # ---------------------------------------------------------------- plans de construction
    def plane_map(self) -> dict:
        return {q["id"]: q for q in self.doc.planes}

    def plane_geom(self, q):
        from .core import planes as PL
        return PL.plane_of(q, self.plane_map(), self.doc.param_values())

    def draw_planes(self, extra=None):
        items = []
        objs = [o for o in self.doc.objects if o.visible]
        if objs:
            v = np.vstack([o.world_mesh().vertices[:: max(1, len(o.mesh.vertices) // 2000)] for o in objs])
            half = max(15.0, 0.4 * float(np.ptp(v, axis=0).max()))
        else:
            half = 30.0
        for q in self.doc.planes:
            if q.get("visible", True):
                try:
                    items.append((q["name"], self.plane_geom(q), half))
                except Exception:  # noqa: BLE001
                    pass
        if extra is not None:
            items.append((extra[0], extra[1], half))
        self.viewport.draw_planes(items)

    def _plane_name(self):
        names = {q["name"] for q in self.doc.planes}
        i = 1
        while f"Plan {i}" in names:
            i += 1
        return f"Plan {i}"

    def new_plane(self):
        from .core import planes as PL
        from .ui.cad_features import PlaneDialog
        dlg = PlaneDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return None
        q = PL.new_plane(self._plane_name(), **dlg.definition())
        self.doc.planes.append(q)
        self.doc.set_modified(True)
        self.draw_planes()
        self.cad_panel.refresh()
        self.statusBar().showMessage(f"{q['name']} : {PL.describe(q, self.plane_map())}", 8000)
        return q

    def edit_plane(self, pid):
        from .ui.cad_features import PlaneDialog
        q = self.plane_map().get(pid)
        if q is None:
            return
        dlg = PlaneDialog(self, q)
        if dlg.exec() != QDialog.Accepted:
            return
        for k in ("base", "axis", "angle", "pts", "origin", "normal", "up"):
            q.pop(k, None)
        q.update(dlg.definition())
        self.doc.set_modified(True)
        self._planes_moved()
        self.cad_panel.refresh()

    def _planes_moved(self, rebuild=True):
        """Les esquisses posées sur un plan de construction le suivent ; leurs pièces sont recalculées."""
        from .core import cadsolid as CS
        moved = []
        for sk in self.doc.sketches:
            q = self.plane_map().get(sk.plane_id) if sk.plane_id else None
            if q is None:
                continue
            try:
                pl = self.plane_geom(q)
            except Exception:  # noqa: BLE001
                continue
            if not (np.allclose(pl.origin, sk.plane.origin) and np.allclose(pl.u, sk.plane.u)
                    and np.allclose(pl.v, sk.plane.v)):
                sk.plane = pl
                moved.append(sk)
        self.viewport.draw_sketches(self.doc.sketches)
        self.draw_planes()
        if rebuild:
            for o in list(self.doc.objects):
                if any(CS.uses_sketch(o.cad, sk.uid) for sk in moved):
                    self.rebuild_part(o, CS.copy_cad(o.cad), f"Plan déplacé · {o.name}")

    def delete_plane(self, pid):
        from .core import planes as PL
        q = self.plane_map().get(pid)
        if q is None:
            return
        users = [sk.name for sk in self.doc.sketches if sk.plane_id == pid] + \
            [self.plane_map()[x]["name"] for x in PL.dependents(self.doc.planes, pid)]
        if users:
            QMessageBox.information(self, "Plans", f"« {q['name']} » porte : {', '.join(users)}. Supprimez-les "
                                    "d'abord (ou modifiez le plan).")
            return
        self.doc.planes.remove(q)
        self.doc.set_modified(True)
        self.draw_planes()
        self.cad_panel.refresh()

    def sketch_on_plane(self, pid):
        from .core.cad import SketchObject
        q = self.plane_map().get(pid)
        if q is None:
            return
        sk = SketchObject(self.doc.unique_name("Esquisse"), self.plane_geom(q))
        sk.plane_id = pid
        self.doc.sketches.append(sk)
        self.doc.sketchesChanged.emit()
        self.edit_sketch(sk)


    def lay_flat(self, target: str, source: str = "auto", obj=None, face: int | None = None):
        """Met l'objet à plat : une face plane (la plus grande, cliquée, ou la sélection au pinceau) devient
        parallèle au plan choisi ; « Posée sur Z = 0 » la met dessous et pose la pièce."""
        from .core import layflat as LF
        obj = obj or self.doc.active
        if obj is None:
            return
        if source == "pick" and face is None:
            return self._pick_flat_face(target)
        wm = obj.world_mesh()
        try:
            if source == "selection":
                if obj.selection is None or not obj.selection.any():
                    raise ValueError("Sélectionnez d'abord la face (pinceau ou Zone lisse), puis recommencez.")
                faces = np.nonzero(obj.selection)[0]
                what = f"sélection ({len(faces)} triangles)"
            elif face is not None:
                faces = np.nonzero(LF.flat_region(wm, face))[0]
                what = f"face cliquée ({len(faces)} triangles)"
            else:
                _n, mask, area = LF.largest_flat(wm)
                faces = np.nonzero(mask)[0]
                what = f"plus grande face plane ({area:.0f} mm²)"
            nrm = LF.plane_of(wm, faces)
        except ValueError as exc:
            QMessageBox.warning(self, "Atlas-Fab", str(exc))
            return
        R = LF.rotation_to(nrm, target)
        ang = float(np.degrees(np.arccos(np.clip((np.trace(R) - 1) / 2, -1, 1))))
        self.doc.push_transform_undo(obj, "mise à plat")
        c = wm.vertices[wm.faces[faces]].reshape(-1, 3).mean(0)   # tourne autour du centre de la face
        W = np.eye(4)
        W[:3, :3] = R
        W[:3, 3] = c - R @ c
        obj.apply_world(W)
        if LF.TARGETS[target][1]:                          # posée : la face touche Z = 0
            lo, _ = obj.world_mesh().bounds()
            obj.translation = obj.translation - np.array([0, 0, lo[2]])
        self.doc.notify(obj)
        if hasattr(self.panel, "_refresh"):
            self.panel._refresh(obj)
        self.statusBar().showMessage(f"{obj.name} mis à plat : {what} → {target.lower()} · rotation {ang:.2f}°")

    def _pick_flat_face(self, target: str):
        """Clic sur la face plane à mettre à plat (Échap : annuler)."""
        from PySide6.QtGui import QShortcut
        vp = self.viewport
        prev = vp.tool

        def finish(obj=None, cell=-1, point=None):
            try:
                vp.pointPicked.disconnect(finish)
            except (RuntimeError, TypeError):
                pass
            esc.setEnabled(False)
            esc.deleteLater()
            self.set_tool(prev)
            if cell == -2:
                self.statusBar().showMessage("Mise à plat annulée.")
                return
            if obj is None or cell is None or cell < 0:
                self.statusBar().showMessage("Aucune pièce sous le clic : recommencez en cliquant sur la face.")
                return
            self.doc.set_active(obj)
            self.lay_flat(target, "pick", obj, int(cell))

        esc = QShortcut(QKeySequence("Escape"), self)
        esc.activated.connect(lambda: finish(None, -2, None))
        vp.pointPicked.connect(finish)
        vp.set_tool("pick")
        self.statusBar().showMessage("Mettre à plat : cliquez la face plane de la pièce · Échap : annuler")

    def translate_active(self, delta):
        obj = self.doc.active
        d = np.asarray(delta, float)
        if obj is None or not np.any(d):
            return
        self.doc.push_transform_undo(obj)
        obj.translation = obj.translation + d
        self.doc.notify(obj)
        self.statusBar().showMessage(f"{obj.name} déplacé de ({d[0]:g}, {d[1]:g}, {d[2]:g}) mm")

    def rotate_active(self, axis: str, angle: float):
        from .viewer.transform_tool import AXES, rotation_matrix
        obj = self.doc.active
        if obj is None:
            return
        ax = AXES.get(axis)
        if ax is None:
            ax = -np.array(self.viewport.camera.GetDirectionOfProjection())
        if not angle:
            return
        self.doc.push_transform_undo(obj)
        obj.rotation = rotation_matrix(ax, angle) @ obj.rotation
        self.doc.notify(obj)
        self.statusBar().showMessage(f"{obj.name} tourné de {angle:g}° autour de {axis}")

    def set_display_mode(self, key: str):
        self.viewport.set_display_mode(key)
        self.a["disp_" + key].setChecked(True)

    def toggle_projection(self, on: bool):
        if on:
            self.viewport.enable_parallel_projection()
        else:
            self.viewport.disable_parallel_projection()
        self.viewport.set_tool(self.viewport.tool)   # pyvista peut réinstaller son style : on remet nos boutons
        self.viewport.render()

    # ---------------------------------------------------------------- affichage : grille, plateau, cotes
    def _restore_view_toggles(self):
        s = self.settings
        on = lambda k, d=False: s.value(k, d) in (True, "true", "1", 1)
        self.a["grid"].setChecked(on("view/grid"))
        self.viewport.set_grid(on("view/grid"))
        self.a["bed"].setChecked(on("view/bed"))
        if on("view/bed"):
            self.viewport.set_bed(self.bed_size())
        self.a["dims"].setChecked(on("view/dims"))
        self.viewport.dims_on = on("view/dims")
        self.a["viewcube"].setChecked(on("view/viewcube", True))
        self.viewport.viewcube.set_visible(on("view/viewcube", True))

    def bed_size(self):
        s = self.settings
        return (float(s.value("print/bed_x", 250)), float(s.value("print/bed_y", 210)),
                float(s.value("print/bed_z", 220)))

    def toggle_grid(self, *_):
        on = self.a["grid"].isChecked()
        self.settings.setValue("view/grid", on)
        self.viewport.set_grid(on)

    def toggle_bed(self, *_):
        on = self.a["bed"].isChecked()
        self.settings.setValue("view/bed", on)
        self.viewport.set_bed(self.bed_size() if on else None)

    def toggle_dims(self, *_):
        on = self.a["dims"].isChecked()
        self.settings.setValue("view/dims", on)
        self.viewport.dims_on = on
        self.viewport.draw_dims()

    def mask_action(self, kind: str):
        obj = self.doc.active
        if obj is None:
            return
        n = obj.mesh.n_vertices
        cur = obj.mask if obj.mask is not None and len(obj.mask) == n else np.zeros(n, bool)
        if kind == "from_sel":
            if obj.selection is None:
                self.statusBar().showMessage("Sélectionnez d'abord des faces (pinceau Sélection ou zone lisse R).", 6000)
                return
            cur = cur.copy()
            cur[np.unique(obj.mesh.faces[obj.selection])] = True
            self.doc.set_selection(obj, None)
        elif kind == "invert":
            cur = ~cur
        else:
            cur = None
        obj.mask = cur if cur is not None and cur.any() else None
        self.doc.set_modified(True)
        self.viewport._apply_selection(obj)
        k = 0 if obj.mask is None else int(obj.mask.sum())
        self.statusBar().showMessage(f"Masque : {nb(k)} sommets protégés sur {nb(n)}", 5000)

    def keep_dim(self):
        """Garde la dernière mesure comme cote de l'objet mesuré."""
        from .core import dims as D
        meas = self.viewport.last_measure
        obj = meas.get("obj") if meas else None
        if obj is None or obj not in self.doc.objects:
            self.statusBar().showMessage("Aucune mesure terminée : outil Mesurer (M), cliquez les points, puis "
                                         "« Garder la cote ».", 8000)
            return
        n = sum(len(o.dims) for o in self.doc.objects) + 1
        d = D.from_measure(meas, obj, n)
        if d is None:
            return
        obj.dims.append(d)
        self.doc.set_modified(True)
        self.dims_panel.refresh()
        self.viewport.draw_dims()
        w = D.world(d, obj)
        self.statusBar().showMessage(
            f"{d['name']} gardée sur {obj.name} : {w['label']}" +
            ("" if self.viewport.dims_on else " · affichage dans la vue : bouton « Cotes » (bloc Vue)"), 10000)

    def toggle_viewcube(self, *_):
        on = self.a["viewcube"].isChecked()
        self.settings.setValue("view/viewcube", on)
        self.viewport.viewcube.set_visible(on)

    def open_about(self):
        from .ui.about_dialog import AboutDialog
        AboutDialog(self).exec()

    def start_tour(self):
        from .ui.tour import Tour
        self._tour = Tour(self)
        self._tour.start()

    def set_view_band(self, mode: str):
        """Bloc « Vue » : à droite du ruban / dessous (auto, second, right) ou barre verticale à droite de la vue."""
        from PySide6.QtWidgets import QVBoxLayout as _QVB, QWidget as _QW
        from .ui.ribbon import _button
        vertical = mode == "vertical"
        secs = (self.sec_on, self.sec_axis, self.sec_slider, self.sec_flip)
        if vertical and self._side_view is None:
            bar = _QW()
            bar.setObjectName("sideView")
            bar.setStyleSheet("QWidget#sideView { border-left: 1px solid #3d3670; }"
                              "QToolButton { padding: 3px; border-radius: 3px; }"
                              "QToolButton:hover { background: #3d3670; } "
                              "QToolButton:checked { background: #7768D0; }")
            lay = _QVB(bar)
            lay.setContentsMargins(3, 4, 3, 4)
            lay.setSpacing(1)
            for k in self._view_keys:
                if k is None:
                    lay.addSpacing(8)
                else:
                    lay.addWidget(_button(self.a[k], text=False), 0, Qt.AlignHCenter)
            lay.addSpacing(10)
            self._side_sec = _QVB()
            self._side_sec.setSpacing(3)
            lay.addLayout(self._side_sec)
            lay.addStretch(1)
            self._side_view = bar
            self._view_h.addWidget(bar)
        if vertical:
            for w in secs:                       # mêmes réglages de coupe, déplacés dans la barre
                self._side_sec.addWidget(w, 0, Qt.AlignHCenter)
            self.sec_slider.setOrientation(Qt.Vertical)
            self.sec_slider.setFixedSize(24, 140)
            self.sec_axis.setFixedWidth(56)
            self.sec_on.setText("")
            self.sec_on.setToolTip("Vue en coupe")
            self.sec_flip.setText("")
            self.sec_flip.setIcon(icon("reverse"))
            self.sec_flip.setToolTip("Inverser le côté coupé")
        elif self._side_view is not None and self.sec_slider.orientation() == Qt.Vertical:
            for w in secs:
                self._sec_row.addWidget(w)
            self.sec_slider.setOrientation(Qt.Horizontal)
            self.sec_slider.setMinimumSize(0, 0)
            self.sec_slider.setMaximumSize(16777215, 16777215)
            self.sec_slider.setFixedWidth(130)
            self.sec_axis.setMinimumWidth(0)
            self.sec_axis.setMaximumWidth(16777215)
            self.sec_on.setText("Coupe")
            self.sec_flip.setText("Inverser")
            from PySide6.QtGui import QIcon as _QIcon
            self.sec_flip.setIcon(_QIcon())
        if self._side_view is not None:
            self._side_view.setVisible(vertical)
        self.ribbon.set_view_band(mode)

    def open_settings(self, page: str | None = None):
        from .ui.settings_dialog import SettingsDialog
        SettingsDialog(self, page if isinstance(page, str) else None).exec()

    def open_help(self):
        from .ui.help_dialog import HelpDialog
        HelpDialog(self).show()

    def mouse_settings(self):
        from .ui.mouse_dialog import MouseDialog
        from .viewer import mouse_map as MM
        dlg = MouseDialog(self.viewport.mouse_map, self)
        if dlg.exec() != QDialog.Accepted:
            return
        m = dlg.value()
        self.viewport.set_mouse_map(m)
        self.settings.setValue("mouse/map", MM.dumps(m))
        self.statusBar().showMessage("Souris : " + MM.describe(m), 8000)

    def pick_background(self):
        c = QColorDialog.getColor(QColor(self.viewport.bg_color), self, "Couleur du fond")
        if c.isValid():
            self.viewport.set_background_color(c.name())
            self.settings.setValue("background", c.name())
            self.doc.set_modified(True)

    # ================================================================ glisser-déposer
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()]
        projects = [p for p in paths if Path(p).suffix.lower() == project.EXTENSION]
        if projects:
            if self.maybe_save():
                self.open_project(projects[0])
            return
        self.import_files([p for p in paths if Path(p).suffix.lower() in MODEL_EXT])

    def closeEvent(self, e):
        if not self.maybe_save():
            e.ignore()
            return
        self.recovery.clean_exit()
        self.settings.sync()
        self.viewport.close()
        super().closeEvent(e)


def _dark_palette(app: QApplication):
    from .ui import theme
    theme.apply(app, "dark")


def main(splash=None):
    if sys.platform == "win32":  # icône propre dans la barre des tâches (sinon celle de Python)
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Atlas.Modeleur")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Atlas")              # nom interne (dossiers de données, réglages) : inchangé
    from PySide6.QtGui import QIcon
    ico = Path(__file__).parent / "resources" / ("atlas.ico" if sys.platform == "win32" else "atlas.png")
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))
    from .ui import theme
    theme.apply(app, QSettings("Atlas", "Atlas").value("ui/theme", "dark"))
    # boutons standard de Qt en français (Annuler, Oui, Non, Fermer…)
    from PySide6.QtCore import QLibraryInfo, QTranslator
    tr = QTranslator(app)
    if tr.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(tr)
    if splash is not None:
        splash.set_progress(0.62, "Création de la fenêtre…")
    win = MainWindow()
    if splash is not None:
        splash.set_progress(0.80, "Préparation de la vue 3D…")
    win.showMaximized()
    if splash is not None:
        app.processEvents()
        splash.set_progress(1.0, "Prêt")
        splash.close()
        win.raise_()
        win.activateWindow()
    args = sys.argv[1:]
    projects = [a for a in args if Path(a).suffix.lower() == project.EXTENSION]
    if projects:
        win.open_project(projects[0])
    else:
        win.import_files([a for a in args if Path(a).suffix.lower() in MODEL_EXT])
    code = app.exec()
    for stream in (sys.stdout, sys.stderr):      # None avec pythonw / le lanceur sans console
        if stream:
            stream.flush()
    os._exit(code)  # sortie directe : évite le nettoyage lent/bruyant des bibliothèques natives
