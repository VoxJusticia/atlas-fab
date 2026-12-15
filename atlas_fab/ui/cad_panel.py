"""Panneau « Atelier CAO » : esquisses (objets du document) et fonctions volumiques séparées.

Esquisse : nouvel objet sur un plan (XY / XZ / YZ, décalé, ou la face cliquée dans la vue 3D), éditée dans
l'éditeur intégré (contraintes, cotes). Fonctions : Extrusion, Poche, Révolution, Rainure, chacune avec son
dialogue, son aperçu 3D en direct et le choix du résultat (nouvel objet, union, différence, intersection).
"""
from __future__ import annotations

import numpy as np
import pyvista as pv
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPushButton, QToolButton, QVBoxLayout, QWidget)

from ..core.cad import FEATURES, RESULTS, SketchObject, apply_feature, feature_solid, plane_from_pick
from ..core.sketch import EXTRUDE_DIRS, PRESETS, Plane, preset_plane
from .icons import icon

_last: dict = {}


def _spin(lo, hi, val, suffix=" mm", dec=3, step=1.0):
    from .expr_spin import ExprSpin
    s = ExprSpin()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    return s


class CadPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        doc = win.doc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)

        g = QGroupBox("Esquisses")
        gl = QVBoxLayout(g)
        self.new_btn = QToolButton()
        self.new_btn.setText("Nouvelle esquisse")
        self.new_btn.setIcon(icon("sketch_new"))
        self.new_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.new_btn.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.new_btn)
        for name in PRESETS:
            menu.addAction(f"Plan {name}", lambda n=name: win.new_sketch(n))
        menu.addAction("Plan décalé…", lambda: win.new_sketch("offset"))
        menu.addSeparator()
        self.face_act = menu.addAction("Sur la face cliquée (vue 3D)", lambda: win.sketch_on_face())
        self.plane_menu = menu.addMenu("Sur un plan de construction")
        menu.aboutToShow.connect(self._fill_plane_menu)
        self.new_btn.setMenu(menu)
        gl.addWidget(self.new_btn)
        self.list = QListWidget()
        self.list.setMinimumHeight(90)
        self.list.setMaximumHeight(180)
        self.list.itemDoubleClicked.connect(lambda it: win.edit_sketch(self.current()))
        self.list.itemChanged.connect(self._visible_changed)
        self.list.currentRowChanged.connect(lambda *_: self._refresh_buttons())
        gl.addWidget(self.list)
        row = QHBoxLayout()
        for text, ico, slot in [("Modifier", "modify", lambda: win.edit_sketch(self.current())),
                                ("Renommer", "rename", self._rename), ("Supprimer", "delete", self._delete)]:
            b = QPushButton(icon(ico), text)
            b.clicked.connect(slot)
            row.addWidget(b)
        gl.addLayout(row)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setStyleSheet("color: #aaa;")
        gl.addWidget(self.info)
        lay.addWidget(g)

        g = QGroupBox("Fonctions (à partir de l'esquisse choisie)")
        gl = QVBoxLayout(g)
        self.feat_btns = {}
        for key, ico in [("extrude", "cad_extrude"), ("pocket", "cad_pocket"), ("revolve", "cad_revolve"),
                         ("groove", "cad_groove")]:
            b = QPushButton(icon(ico), FEATURES[key] + "…")
            b.setStyleSheet("text-align: left; padding: 4px;")
            b.clicked.connect(lambda _=False, k=key: win.run_feature(k, self.current()))
            gl.addWidget(b)
            self.feat_btns[key] = b
        b = QPushButton(icon("cad_hole"), "Perçage (aux points de l'esquisse)…")
        b.setStyleSheet("text-align: left; padding: 4px;")
        b.clicked.connect(lambda: win.run_hole(self.current()))
        gl.addWidget(b)
        self.feat_btns["hole"] = b
        lay.addWidget(g)

        g = QGroupBox("Fonctions sur la pièce active")
        gl = QVBoxLayout(g)
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout()
        for k, (text, ico, slot, tip) in enumerate([
                ("Congé", "cad_fillet", lambda: win.run_modifier("fillet"), "Arrondir des arêtes (clic dans la vue)"),
                ("Chanfrein", "cad_chamfer", lambda: win.run_modifier("chamfer"), "Chanfreiner des arêtes"),
                ("Coque", "cad_shell", lambda: win.run_modifier("shell"), "Évider en gardant une épaisseur"),
                ("Répétition", "cad_pattern", lambda: win.run_pattern(), "Ligne, grille, cercle, symétrie")]):
            b = QPushButton(icon(ico), text + "…")
            b.setToolTip(tip)
            b.setStyleSheet("text-align: left; padding: 4px;")
            b.clicked.connect(slot)
            grid.addWidget(b, k // 2, k % 2)
        gl.addLayout(grid)
        lay.addWidget(g)

        g = QGroupBox("Plans de construction et variables")
        gl = QVBoxLayout(g)
        self.planes = QListWidget()
        self.planes.setMaximumHeight(90)
        self.planes.itemDoubleClicked.connect(lambda it: win.edit_plane(it.data(Qt.UserRole)))
        self.planes.itemChanged.connect(self._plane_visible)
        gl.addWidget(self.planes)
        row = QHBoxLayout()
        for text, ico, slot in [("Plan…", "cad_plane", win.new_plane),
                                ("Esquisse dessus", "sketch_new", lambda: self._plane_do(win.sketch_on_plane)),
                                ("", "modify", lambda: self._plane_do(win.edit_plane)),
                                ("", "delete", lambda: self._plane_do(win.delete_plane))]:
            b = QPushButton(icon(ico), text)
            b.clicked.connect(slot)
            row.addWidget(b)
        gl.addLayout(row)
        self.vars_btn = QPushButton(icon("cad_vars"), "Variables de conception…")
        self.vars_btn.clicked.connect(win.open_variables)
        gl.addWidget(self.vars_btn)
        lay.addWidget(g)

        g = QGroupBox("Arbre de construction (pièce active)")
        gl = QVBoxLayout(g)
        self.tree_title = QLabel()
        self.tree_title.setWordWrap(True)
        gl.addWidget(self.tree_title)
        self.tree = QListWidget()
        self.tree.setMinimumHeight(120)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.itemDoubleClicked.connect(lambda it: self._tree_do("edit"))
        self.tree.currentRowChanged.connect(lambda *_: self._tree_buttons())
        gl.addWidget(self.tree)
        row = QHBoxLayout()
        self.tree_btns = {}
        for key, ico, tip in [("edit", "modify", "Modifier les réglages (double-clic)"),
                              ("sketch", "sketch_edit", "Modifier l'esquisse (cotes) : la pièce suit"),
                              ("suppress", "suppress", "Désactiver / réactiver"),
                              ("up", "up", "Monter (calculée plus tôt)"), ("down", "down", "Descendre"),
                              ("delete", "delete", "Supprimer la fonction")]:
            b = QToolButton()
            b.setIcon(icon(ico))
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=key: self._tree_do(k))
            row.addWidget(b)
            self.tree_btns[key] = b
        row.addStretch(1)
        gl.addLayout(row)
        self.hist = QListWidget()      # historique des fonctions sur maillages (non paramétriques)
        self.hist.setMaximumHeight(70)
        self.hist_lbl = QLabel("<span style='color:#999'>Fonctions appliquées à des maillages (figées) :</span>")
        gl.addWidget(self.hist_lbl)
        gl.addWidget(self.hist)
        lay.addWidget(g)
        tip = QLabel("<span style='color:#999'>Astuce : en mode Navigation, cliquez une face plane de la "
                             "pièce puis « Sur la face cliquée » pour esquisser dessus.</span>")
        tip.setWordWrap(True)
        lay.addWidget(tip)
        lay.addStretch(1)
        doc.sketchesChanged.connect(self.refresh)
        doc.activeChanged.connect(lambda *_: self.refresh_tree())
        doc.objectChanged.connect(lambda *_: self.refresh_tree())
        doc.objectRemoved.connect(lambda *_: self.refresh_tree()) if hasattr(doc, "objectRemoved") else None
        self.refresh()

    def current(self) -> SketchObject | None:
        i = self.list.currentRow()
        sk = self.win.doc.sketches
        return sk[i] if 0 <= i < len(sk) else None

    def refresh(self):
        doc = self.win.doc
        cur = self.current()
        self.list.blockSignals(True)
        self.list.clear()
        for sk in doc.sketches:
            it = QListWidgetItem(icon("sketch"), sk.name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if sk.visible else Qt.Unchecked)
            self.list.addItem(it)
        if doc.sketches:
            self.list.setCurrentRow(doc.sketches.index(cur) if cur in doc.sketches else len(doc.sketches) - 1)
        self.list.blockSignals(False)
        self.hist.clear()
        for f in doc.features:
            self.hist.addItem(f)
        self.hist.setVisible(bool(doc.features))
        self.hist_lbl.setVisible(bool(doc.features))
        self.refresh_tree()
        self.refresh_planes()
        self._refresh_buttons()

    # ------------------------------------------------------------ arbre de construction
    KIND_ICONS = {"extrude": "cad_extrude", "pocket": "cad_pocket", "revolve": "cad_revolve",
                  "groove": "cad_groove", "hole": "cad_hole", "fillet": "cad_fillet", "chamfer": "cad_chamfer",
                  "shell": "cad_shell", "pattern": "cad_pattern"}

    # ------------------------------------------------------------ plans de construction
    def _fill_plane_menu(self):
        self.plane_menu.clear()
        for q in self.win.doc.planes:
            self.plane_menu.addAction(q["name"], lambda pid=q["id"]: self.win.sketch_on_plane(pid))
        self.plane_menu.addSeparator()
        self.plane_menu.addAction("Nouveau plan de construction…", lambda: (
            (lambda q: self.win.sketch_on_plane(q["id"]) if q else None)(self.win.new_plane())))

    def _plane_do(self, fn):
        it = self.planes.currentItem()
        if it is None:
            if self.win.doc.planes:
                QMessageBox.information(self, "Plans", "Choisissez d'abord un plan dans la liste.")
            else:
                QMessageBox.information(self, "Plans", "Aucun plan de construction : « Plan… » pour en créer un.")
            return
        fn(it.data(Qt.UserRole))

    def _plane_visible(self, it):
        q = self.win.plane_map().get(it.data(Qt.UserRole))
        if q is not None:
            q["visible"] = it.checkState() == Qt.Checked
            self.win.draw_planes()

    def refresh_planes(self):
        from ..core.planes import describe
        pm = self.win.plane_map()
        cur = self.planes.currentRow()
        self.planes.blockSignals(True)
        self.planes.clear()
        for q in self.win.doc.planes:
            it = QListWidgetItem(icon("cad_plane"), f"{q['name']} — {describe(q, pm)}")
            it.setData(Qt.UserRole, q["id"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if q.get("visible", True) else Qt.Unchecked)
            self.planes.addItem(it)
        if 0 <= cur < self.planes.count():
            self.planes.setCurrentRow(cur)
        self.planes.blockSignals(False)
        self.planes.setVisible(bool(self.win.doc.planes))
        n = len(self.win.doc.params)
        self.vars_btn.setText(f"Variables de conception ({n})…" if n else "Variables de conception…")

    def refresh_tree(self):
        from PySide6.QtGui import QBrush, QColor
        from ..core.cadsolid import OPS
        obj = self.win.doc.active
        cur = self.tree.currentRow()
        self.tree.clear()
        if obj is None:
            self.tree_title.setText("<span style='color:#999'>Aucun objet actif.</span>")
        elif obj.cad is None:
            self.tree_title.setText(
                f"<span style='color:#999'>« {obj.name} » n'est pas une pièce CAO"
                f"{' (STEP : sa 1re fonction le deviendra)' if obj.source_brep is not None else ' (maillage)'}. "
                "Une fonction « Nouvel objet » crée une pièce CAO.</span>")
        else:
            self.tree_title.setText(f"<b>◆ {obj.name}</b>")
            states = obj.cad.get("states") or []
            if obj.cad.get("base") is not None:
                it = QListWidgetItem(icon("import"), "Solide de départ (STEP importé)")
                it.setData(Qt.UserRole, None)
                self.tree.addItem(it)
            sk_names = {sk.uid: sk.name for sk in self.win.doc.sketches}
            for i, f in enumerate(obj.cad["features"]):
                st = states[i] if i < len(states) else "ok"
                op = "" if f["op"] == "new" or f["kind"] not in ("extrude", "pocket", "revolve", "groove") \
                    else f" · {OPS[f['op']].lower()}"
                if f.get("sketch"):
                    extra = f"   ({sk_names.get(f.get('sketch'), 'esquisse supprimée')})"
                else:
                    pp = f["params"]
                    extra = {"fillet": lambda: f"   R{pp.get('radius', 0):g}",
                             "chamfer": lambda: f"   {pp.get('distance', 0):g} mm",
                             "shell": lambda: f"   e = {pp.get('thickness', 0):g}",
                             "pattern": lambda: f"   {pp.get('type', '')}" + (
                                 f" × {pp.get('count', 0)}" if pp.get("type") != "Symétrie" else "")}.get(
                        f["kind"], lambda: "")()
                if f.get("exprs"):
                    extra += "  ƒ"
                it = QListWidgetItem(icon(self.KIND_ICONS.get(f["kind"], "cad_extrude")), f"{f['name']}{op}{extra}")
                it.setData(Qt.UserRole, f["id"])
                if f.get("suppressed"):
                    it.setForeground(QBrush(QColor("#77777f")))
                    it.setText(it.text() + "  — désactivée")
                elif st.startswith("erreur"):
                    it.setForeground(QBrush(QColor("#ff6b6b")))
                    it.setToolTip(st)
                    it.setText(it.text() + "  ⚠")
                elif st == "non recalculée":
                    it.setForeground(QBrush(QColor("#ff9f2e")))
                    it.setToolTip("Non recalculée : une fonction plus haut est en erreur")
                self.tree.addItem(it)
            if 0 <= cur < self.tree.count():
                self.tree.setCurrentRow(cur)
        self._tree_buttons()

    def _tree_fid(self):
        it = self.tree.currentItem()
        return it.data(Qt.UserRole) if it is not None else None

    def _tree_buttons(self):
        ok = self._tree_fid() is not None
        for b in self.tree_btns.values():
            b.setEnabled(ok)

    def _tree_do(self, action):
        fid = self._tree_fid()
        if fid is not None:
            self.win.cad_tree_action(self.win.doc.active, fid, action)

    def _tree_menu(self, pos):
        if self._tree_fid() is None:
            return
        m = QMenu(self)
        for key, text in [("edit", "Modifier les réglages…"), ("sketch", "Modifier l'esquisse (cotes)…"),
                          ("rename", "Renommer…"), ("suppress", "Désactiver / réactiver"), ("up", "Monter"),
                          ("down", "Descendre"), ("delete", "Supprimer")]:
            m.addAction(text, lambda k=key: self._tree_do(k))
        m.exec(self.tree.mapToGlobal(pos))

    def _refresh_buttons(self):
        sk = self.current()
        ok = sk is not None
        for b in self.feat_btns.values():
            b.setEnabled(ok)
        self.info.setText(sk.status() if sk else "Aucune esquisse : créez-en une (bouton ci-dessus).")

    def _visible_changed(self, it):
        i = self.list.row(it)
        sk = self.win.doc.sketches[i]
        sk.visible = it.checkState() == Qt.Checked
        self.win.doc.sketchesChanged.emit()

    def _rename(self):
        sk = self.current()
        if sk is None:
            return
        name, ok = QInputDialog.getText(self, "Renommer", "Nom :", text=sk.name)
        if ok and name.strip():
            sk.name = name.strip()
            self.win.doc.sketchesChanged.emit()

    def _delete(self):
        sk = self.current()
        if sk is None:
            return
        from ..core.cadsolid import uses_sketch
        users = [o.name for o in self.win.doc.objects if uses_sketch(o.cad, sk.uid)]
        if users:
            QMessageBox.information(self, "Supprimer", f"L'esquisse « {sk.name} » est utilisée par l'arbre de : "
                                    f"{', '.join(users)}. Supprimez d'abord les fonctions qui l'utilisent.")
            return
        if QMessageBox.question(self, "Supprimer", f"Supprimer l'esquisse « {sk.name} » ?") == QMessageBox.Yes:
            self.win.doc.sketches.remove(sk)
            self.win.doc.sketchesChanged.emit()


class FeatureDialog(QDialog):
    """Paramètres d'une fonction, avec aperçu 3D en direct."""

    def __init__(self, win, sketch: SketchObject, kind: str, feature: dict | None = None, part=None):
        super().__init__(win)
        self.win, self.sketch, self.kind = win, sketch, kind
        self.feature, self.part = feature, part
        self.setWindowTitle(f"{FEATURES[kind]} — {sketch.name}" if feature is None else
                            f"Modifier « {feature['name']} » — {part.name}")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        last = dict(feature["params"]) if feature is not None else _last.get(kind, {})
        removing = kind in ("pocket", "groove")
        if kind in ("extrude", "pocket"):
            self.distance = _spin(0.001, 1e5, last.get("distance", 10.0))
            f.addRow("Distance", self.distance)
            self.direction = QComboBox()
            self.direction.addItems(EXTRUDE_DIRS)
            self.direction.setCurrentText(last.get("direction", EXTRUDE_DIRS[1 if removing else 0]))
            f.addRow("Direction", self.direction)
            self.two = QCheckBox("Deux côtés (distance 2 de l'autre côté)")
            self.two.setChecked(last.get("two_sides", False))
            self.distance2 = _spin(0.0, 1e5, last.get("distance2", 0.0))
            f.addRow(self.two)
            f.addRow("Distance 2", self.distance2)
            self.offset = _spin(-1e5, 1e5, last.get("offset", 0.0))
            f.addRow("Décalage du départ", self.offset)
            self.taper = _spin(-45, 45, last.get("taper", 0.0), " °", 2)
            self.taper.setToolTip("Dépouille : les parois s'inclinent (le haut rétrécit si > 0)")
            f.addRow("Dépouille", self.taper)
            self.through = QCheckBox("À travers tout")
            self.through.setChecked(last.get("through", False))
            if removing:
                f.addRow(self.through)
            widgets = [self.distance, self.direction, self.two, self.distance2, self.offset, self.taper, self.through]
            self.num = dict(distance=self.distance, distance2=self.distance2, offset=self.offset, taper=self.taper)
        else:
            self.axis = QComboBox()
            m = sketch.model
            lines = [e for e in m.ents if e["type"] == "line"]
            lines.sort(key=lambda e: not e["construction"])
            for e in lines:
                a, b = m.pts[e["p1"]], m.pts[e["p2"]]
                self.axis.addItem(f"{'Ligne de construction' if e['construction'] else 'Ligne'} "
                                  f"({a[0]:.1f}, {a[1]:.1f}) → ({b[0]:.1f}, {b[1]:.1f})", e["id"])
            self.axis.addItem("Axe vertical de l'esquisse (Y)", "v")
            self.axis.addItem("Axe horizontal de l'esquisse (X)", "h")
            k = self.axis.findData(last.get("axis", "v"))
            if k >= 0 and "axis" in last:
                self.axis.setCurrentIndex(k)
            f.addRow("Axe", self.axis)
            self.angle = _spin(0.1, 360, last.get("angle", 360.0), " °", 2, 15)
            f.addRow("Angle", self.angle)
            widgets = [self.axis, self.angle]
            self.num = dict(angle=self.angle)
        for k, ex in ((feature or {}).get("exprs") or {}).items():
            if k in self.num:
                self.num[k].setExpr(ex)
        self.result = QComboBox()
        self.result.addItems(RESULTS)
        self.target = QComboBox()
        objs = [o for o in win.doc.objects] if part is None else [part]
        for o in objs:
            self.target.addItem(("◆ " if win.is_cad_part(o) else "") + o.name, o.id)
        if part is None and win.doc.active is not None and win.doc.active in objs:
            self.target.setCurrentIndex(objs.index(win.doc.active))
        if feature is not None:
            self.result.setCurrentIndex({"new": 0, "add": 1, "cut": 2, "common": 3}[feature["op"]])
            self.result.setEnabled(feature["op"] != "new")
            if feature["op"] != "new":
                self.result.model().item(0).setEnabled(False)
        elif removing:
            self.result.setCurrentIndex(2)
        elif objs:
            self.result.setCurrentText(last.get("result", RESULTS[1]))
        else:
            self.result.setCurrentIndex(0)
        f.addRow("Résultat", self.result)
        f.addRow("Objet", self.target)
        self.kind_lbl = QLabel()
        self.kind_lbl.setWordWrap(True)
        self.kind_lbl.setStyleSheet("color: #aaa;")
        f.addRow(self.kind_lbl)
        lay.addLayout(f)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Appliquer")
        bb.button(QDialogButtonBox.Cancel).setText("Annuler")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.ok = bb.button(QDialogButtonBox.Ok)
        lay.addWidget(bb)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._preview)
        for w in widgets + [self.result, self.target]:
            for sig in ("valueChanged", "currentIndexChanged", "toggled"):
                if hasattr(w, sig):
                    getattr(w, sig).connect(lambda *_: self._timer.start())
        self.result.currentIndexChanged.connect(lambda *_: self.target.setEnabled(self.result.currentIndex() > 0
                                                                                  and part is None))
        self.target.setEnabled(self.result.currentIndex() > 0 and bool(objs) and part is None)
        self.result.currentIndexChanged.connect(self._kind_text)
        self.target.currentIndexChanged.connect(self._kind_text)
        self._kind_text()
        self.finished.connect(self._end_preview)   # aperçu effacé ; minuterie arrêtée (sinon il revient)
        self._preview()

    def params(self) -> dict:
        if self.kind in ("extrude", "pocket"):
            return dict(distance=self.distance.value(), direction=self.direction.currentText(),
                        two_sides=self.two.isChecked(), distance2=self.distance2.value(),
                        offset=self.offset.value(), taper=self.taper.value(),
                        through=self.through.isChecked() and self.kind == "pocket")
        return dict(axis=self.axis.currentData(), angle=self.angle.value())

    def exprs(self) -> dict:
        return {k: w.expr() for k, w in self.num.items() if w.expr()}

    def _kind_text(self, *_):
        t = self.target_obj()
        if self.result.currentIndex() == 0:
            txt = "Crée une nouvelle <b>pièce CAO paramétrique</b> (arbre de construction, solide exact)."
        elif t is not None and self.win.is_cad_part(t):
            txt = "Ajoutée à l'<b>arbre de construction</b> de la pièce : modifiable à tout moment."
        else:
            txt = ("Pièce maillée (scan, STL) : la fonction modifie le maillage directement, sans arbre "
                   "(non modifiable ensuite).")
        self.kind_lbl.setText(txt)

    def target_obj(self):
        if self.result.currentIndex() == 0 or self.target.count() == 0:
            return None
        return self.win.doc.get(self.target.currentData())

    def _end_preview(self, *_):
        self._preview_off = True
        t = getattr(self, "_timer", None)
        if t is not None:
            t.stop()
        self.win.viewport.clear_overlay("cad_preview")

    def _preview(self):
        if getattr(self, "_preview_off", False):
            return
        vp = self.win.viewport
        p = self.params()
        if p.get("through"):
            tgt = self.target_obj()
            if tgt is not None:
                b = tgt.world_mesh().vertices
                p["through_len"] = float(np.ptp(b, axis=0).max() * 2 + 10)
                p["direction"] = EXTRUDE_DIRS[2]
        from ..core import cadsolid as CS
        try:
            shape = CS.tool_shape(self.sketch, self.kind, p, p.get("through_len"))
            mesh = CS.mesh_of(shape)
            vol = CS.volume(shape)
        except Exception as exc:  # noqa: BLE001
            vp.clear_overlay("cad_preview")
            self.msg.setText(f"<span style='color:#ff7070'>{exc}</span>")
            self.ok.setEnabled(False)
            return
        removing = self.result.currentIndex() in (2, 3)
        a = vp.add_mesh(mesh.to_pyvista(), color="#ff6b6b" if removing else "#7CF29A", opacity=0.5,
                        pickable=False, reset_camera=False, name="cad_preview_solid", smooth_shading=False)
        a.GetMapper().RemoveAllClippingPlanes()
        vp.set_overlay("cad_preview", [a])
        self.msg.setText(f"Volume de la fonction : {abs(vol):.2f} mm³")
        self.ok.setEnabled(self.result.currentIndex() == 0 or self.target_obj() is not None)
        _last[self.kind] = {**p, "result": self.result.currentText()}
