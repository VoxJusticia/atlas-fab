"""Atelier CAO (lot 7B) : perçages, congés / chanfreins / coque (choix des arêtes et faces dans la vue 3D),
répétitions, variables de conception et plans de construction."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..core import cadsolid as CS
from .expr_spin import ExprSpin

_last: dict = {}


def espin(lo, hi, val, suffix=" mm", dec=3, step=1.0):
    s = ExprSpin()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    return s


def _buttons(dlg, ok_text="Appliquer"):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(ok_text)
    bb.button(QDialogButtonBox.Cancel).setText("Annuler")
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


class _ExprMixin:
    """Réglages numériques liés à des variables : self.num = {clé: ExprSpin}."""

    def _load_exprs(self, feature):
        for k, ex in ((feature or {}).get("exprs") or {}).items():
            if k in self.num:
                self.num[k].setExpr(ex)

    def exprs(self) -> dict:
        return {k: w.expr() for k, w in self.num.items() if w.expr()}


# ====================================================================== perçage
class HoleDialog(QDialog, _ExprMixin):
    def __init__(self, win, sketch, feature: dict | None = None, part=None):
        super().__init__(win)
        self.win, self.sketch, self.feature, self.part = win, sketch, feature, part
        self.setWindowTitle(f"Perçage — {sketch.name}" if feature is None else f"Modifier « {feature['name']} »")
        self.setMinimumWidth(460)
        p = dict(feature["params"]) if feature else dict(_last.get("hole", {}))
        lay = QVBoxLayout(self)
        n = len(CS.hole_points(sketch))
        note = QLabel(f"<b>{n} perçage(s)</b> : un par point de l'esquisse (sinon au centre de chaque cercle). "
                      "Le perçage part du plan de l'esquisse, dans la matière (contre la normale).")
        note.setWordWrap(True)
        lay.addWidget(note)
        f = QFormLayout()
        self.type = QComboBox()
        self.type.addItems(CS.HOLE_TYPES)
        self.type.setCurrentText(p.get("type", "Simple"))
        f.addRow("Type", self.type)
        self.thread = QComboBox()
        self.thread.addItem("— (cotes libres)", "")
        for k in CS.THREADS:
            self.thread.addItem(k, k)
        i = self.thread.findData(p.get("thread", ""))
        self.thread.setCurrentIndex(max(i, 0))
        self.thread.setToolTip("Vis normalisée : remplit les diamètres (passage, lamage CHC, fraisure 90°, ou "
                               "perçage avant taraudage)")
        f.addRow("Vis", self.thread)
        self.num = dict(diameter=espin(0.1, 1e4, p.get("diameter", 5.0)), depth=espin(0.01, 1e5, p.get("depth", 10.0)),
                        cb_d=espin(0.1, 1e4, p.get("cb_d", 10.0)), cb_depth=espin(0.01, 1e4, p.get("cb_depth", 5.0)),
                        cs_d=espin(0.1, 1e4, p.get("cs_d", 10.0)),
                        cs_angle=espin(10, 170, p.get("cs_angle", 90.0), " °", 1))
        f.addRow("Diamètre", self.num["diameter"])
        self.through = QCheckBox("Traversant (à travers tout)")
        self.through.setChecked(p.get("through", True))
        f.addRow(self.through)
        f.addRow("Profondeur", self.num["depth"])
        self.tip = QCheckBox("Pointe de foret (118°) au fond")
        self.tip.setChecked(p.get("tip", True))
        f.addRow(self.tip)
        self.lbl_cb = QLabel("Lamage Ø × profondeur")
        row = QHBoxLayout()
        row.addWidget(self.num["cb_d"])
        row.addWidget(self.num["cb_depth"])
        f.addRow(self.lbl_cb, row)
        self.lbl_cs = QLabel("Fraisure Ø / angle")
        row = QHBoxLayout()
        row.addWidget(self.num["cs_d"])
        row.addWidget(self.num["cs_angle"])
        f.addRow(self.lbl_cs, row)
        self.reverse = QCheckBox("Inverser le sens (vers la normale de l'esquisse)")
        self.reverse.setChecked(p.get("reverse", False))
        f.addRow(self.reverse)
        self.target = QComboBox()
        objs = list(win.doc.objects) if part is None else [part]
        for o in objs:
            self.target.addItem(("◆ " if win.is_cad_part(o) else "") + o.name, o.id)
        if part is None and win.doc.active in objs:
            self.target.setCurrentIndex(objs.index(win.doc.active))
        self.target.setEnabled(part is None)
        f.addRow("Pièce", self.target)
        lay.addLayout(f)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        bb = _buttons(self)
        self.ok = bb.button(QDialogButtonBox.Ok)
        lay.addWidget(bb)
        self._load_exprs(feature)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._preview)
        for w in list(self.num.values()):
            w.valueChanged.connect(lambda *_: self._timer.start())
        for w in (self.through, self.tip, self.reverse):
            w.toggled.connect(lambda *_: (self._vis(), self._timer.start()))
        self.type.currentIndexChanged.connect(lambda *_: (self._from_thread(), self._vis(), self._timer.start()))
        self.thread.currentIndexChanged.connect(lambda *_: (self._from_thread(), self._timer.start()))
        self.target.currentIndexChanged.connect(lambda *_: self._timer.start())
        self.finished.connect(self._end_preview)   # aperçu effacé ; minuterie arrêtée (sinon il revient)
        self._vis()
        self._preview()

    def _from_thread(self):
        k = self.thread.currentData()
        if not k:
            return
        pitch, tap, clear, (cbd, cbh), csd = CS.THREADS[k]
        t = self.type.currentText()
        self.num["diameter"].setValue(tap if t == "Taraudé" else clear)
        self.num["cb_d"].setValue(cbd)
        self.num["cb_depth"].setValue(cbh)
        self.num["cs_d"].setValue(csd)
        self.num["cs_angle"].setValue(90.0)

    def _vis(self):
        t = self.type.currentText()
        for w in (self.lbl_cb, self.num["cb_d"], self.num["cb_depth"]):
            w.setVisible(t == "Lamage")
        for w in (self.lbl_cs, self.num["cs_d"], self.num["cs_angle"]):
            w.setVisible(t == "Fraisage")
        self.num["depth"].setEnabled(not self.through.isChecked())
        self.tip.setEnabled(not self.through.isChecked())

    def params(self) -> dict:
        p = {k: w.value() for k, w in self.num.items()}
        p.update(type=self.type.currentText(), thread=self.thread.currentData() or "",
                 through=self.through.isChecked(), tip=self.tip.isChecked(), reverse=self.reverse.isChecked())
        return p

    def target_obj(self):
        return self.win.doc.get(self.target.currentData()) if self.target.count() else None

    def _through_len(self):
        t = self.target_obj()
        if t is None:
            return 200.0
        b = t.world_mesh().vertices
        return float(np.ptp(b, axis=0).max() * 2 + np.abs(b).max() + 10)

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
        try:
            shape = CS.hole_tool(self.sketch, self.params(), self._through_len())
            mesh = CS.mesh_of(shape)
        except Exception as exc:  # noqa: BLE001
            vp.clear_overlay("cad_preview")
            self.msg.setText(f"<span style='color:#ff7070'>{exc}</span>")
            self.ok.setEnabled(False)
            return
        a = vp.add_mesh(mesh.to_pyvista(), color="#ff6b6b", opacity=0.55, pickable=False, reset_camera=False,
                        name="cad_preview_solid", smooth_shading=False)
        a.GetMapper().RemoveAllClippingPlanes()
        vp.set_overlay("cad_preview", [a])
        self.msg.setText(CS.hole_label(self.params()))
        self.ok.setEnabled(self.target_obj() is not None)

    def accept(self):
        _last["hole"] = self.params()
        super().accept()


# ====================================================================== congé, chanfrein, coque
class ModifierDialog(QDialog, _ExprMixin):
    """Non modale : on clique les arêtes (congé, chanfrein) ou les faces à ouvrir (coque) dans la vue 3D."""
    TITLES = {"fillet": "Congé", "chamfer": "Chanfrein", "shell": "Coque"}

    def __init__(self, win, obj, kind: str, feature: dict | None = None, on_done=None):
        super().__init__(win)
        self.setWindowFlag(Qt.Tool, True)
        self.setModal(False)
        self.win, self.obj, self.kind, self.feature, self.on_done = win, obj, kind, feature, on_done
        self.setWindowTitle(f"{self.TITLES[kind]} — {obj.name}" if feature is None
                            else f"Modifier « {feature['name']} »")
        self.setMinimumWidth(400)
        p = dict(feature["params"]) if feature else dict(_last.get(kind, {}))
        # corps sur lequel la fonction s'applique (avant elle, si on la modifie)
        if feature is not None:
            k = next(i for i, x in enumerate(obj.cad["features"]) if x["id"] == feature["id"])
            self.body, _ = CS.rebuild(CS.copy_cad(obj.cad), CS.sketches_by_uid(win.doc), upto=k)
        else:
            self.body = obj.source_brep
        self.M = obj.matrix()
        self.Minv = np.linalg.inv(self.M)
        self.edges = [dict(q) if isinstance(q, dict) else list(map(float, q)) for q in p.get("edges", [])]
        self.faces = [dict(q) for q in p.get("faces", [])]
        lay = QVBoxLayout(self)
        what = "les <b>faces à ouvrir</b>" if kind == "shell" else "les <b>arêtes</b>"
        help_ = QLabel(f"Cliquez {what} dans la vue 3D (outil Navigation, Échap) ; un 2e clic retire. "
                       "Elles sont retrouvées automatiquement quand la pièce est recalculée.")
        help_.setWordWrap(True)
        lay.addWidget(help_)
        f = QFormLayout()
        if kind == "fillet":
            self.num = dict(radius=espin(0.01, 1e4, p.get("radius", 2.0)))
            f.addRow("Rayon", self.num["radius"])
        elif kind == "chamfer":
            self.num = dict(distance=espin(0.01, 1e4, p.get("distance", 1.0)))
            f.addRow("Distance", self.num["distance"])
        else:
            self.num = dict(thickness=espin(0.01, 1e4, p.get("thickness", 2.0)))
            f.addRow("Épaisseur", self.num["thickness"])
        self.all = QCheckBox("Toutes les arêtes de la pièce")
        self.outside = QCheckBox("Épaisseur vers l'extérieur (garde l'intérieur)")
        if kind == "shell":
            self.outside.setChecked(p.get("outside", False))
            f.addRow(self.outside)
        else:
            self.all.setChecked(p.get("all_edges", False))
            f.addRow(self.all)
        self.count = QLabel()
        clear = QPushButton("Tout désélectionner")
        clear.clicked.connect(self._clear)
        row = QHBoxLayout()
        row.addWidget(self.count, 1)
        row.addWidget(clear)
        f.addRow(row)
        lay.addLayout(f)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        bb = _buttons(self)
        self.ok = bb.button(QDialogButtonBox.Ok)
        lay.addWidget(bb)
        self._load_exprs(feature)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._check)
        for w in self.num.values():
            w.valueChanged.connect(lambda *_: self._timer.start())
        self.all.toggled.connect(lambda *_: (self._draw(), self._timer.start()))
        self.outside.toggled.connect(lambda *_: self._timer.start())
        win.viewport.facePicked.connect(self._picked)
        self.finished.connect(self._closed)
        self._draw()
        self._check()

    # -- choix dans la vue
    def _picked(self, pick):
        if not pick or pick.get("obj") is not self.obj:
            return
        q = (self.Minv @ np.append(pick["point"], 1.0))[:3]
        try:
            if self.kind == "shell":
                face, d = CS.nearest(self.body, q, "face")
                if face is None:
                    return
                cur = CS.find_faces(self.body, self.faces) if self.faces else []
                for i, fr in enumerate(cur):
                    if fr.IsSame(face):
                        del self.faces[i]
                        break
                else:
                    self.faces.append(CS.face_signature(self.body, face, q))
            else:
                edge, d = CS.nearest(self.body, q, "edge")
                if edge is None:
                    return
                cur = CS.find_edges(self.body, self.edges) if self.edges else []
                for i, er in enumerate(cur):
                    if er.IsSame(edge):
                        del self.edges[i]
                        break
                else:
                    self.edges.append(CS.edge_signature(self.body, edge))
                self.all.setChecked(False)
        except Exception as exc:  # noqa: BLE001
            self.msg.setText(f"<span style='color:#ff7070'>{exc}</span>")
            return
        self._draw()
        self._timer.start()

    def _clear(self):
        self.edges.clear()
        self.faces.clear()
        self._draw()
        self._timer.start()

    def _world(self, pts):
        pts = np.asarray(pts, float)
        return pts @ self.M[:3, :3].T + self.M[:3, 3]

    def _draw(self):
        vp = self.win.viewport
        lines = []
        try:
            if self.kind == "shell":
                for fc in CS.find_faces(self.body, self.faces):
                    for e in CS._sub_shapes(fc, "edge"):
                        lines.append(self._world(CS.edge_polyline(e)))
            elif self.all.isChecked():
                lines = [self._world(CS.edge_polyline(e)) for e in CS._sub_shapes(self.body, "edge")]
            else:
                for e in CS.find_edges(self.body, self.edges):
                    lines.append(self._world(CS.edge_polyline(e)))
        except Exception:  # noqa: BLE001
            pass
        vp.draw_lines("cad_pick", lines, color="#ffb020", width=5)
        n = len(self.faces) if self.kind == "shell" else (-1 if self.all.isChecked() else len(self.edges))
        self.count.setText("toutes les arêtes" if n < 0 else
                           f"{n} face(s) ouverte(s)" + (" — coque fermée (creuse)" if n == 0 else "")
                           if self.kind == "shell" else f"{n} arête(s) choisie(s)")

    def params(self) -> dict:
        p = {k: w.value() for k, w in self.num.items()}
        if self.kind == "shell":
            p.update(faces=[dict(r) for r in self.faces], outside=self.outside.isChecked())
        else:
            p.update(edges=[dict(r) if isinstance(r, dict) else list(r) for r in self.edges],
                     all_edges=self.all.isChecked())
        return p

    def _check(self):
        f = dict(kind=self.kind, params=self.params(), name="")
        try:
            out = CS.apply_modifier(self.body, f, {})
            v = CS.volume(out)
        except Exception as exc:  # noqa: BLE001
            self.msg.setText(f"<span style='color:#ff7070'>{exc}</span>")
            self.ok.setEnabled(False)
            return
        if self.kind != "shell" and not self.edges and not self.all.isChecked():
            self.msg.setText("Choisissez au moins une arête.")
            self.ok.setEnabled(False)
            return
        self.msg.setText(f"<span style='color:#7CF29A'>Possible</span> · volume après : {v / 1000:.3f} cm³ "
                         f"(avant : {CS.volume(self.body) / 1000:.3f} cm³)")
        self.ok.setEnabled(True)

    def _closed(self, result):
        try:
            self.win.viewport.facePicked.disconnect(self._picked)
        except (RuntimeError, TypeError):
            pass
        self.win.viewport.clear_overlay("cad_pick")
        if result == QDialog.Accepted:
            _last[self.kind] = {k: v for k, v in self.params().items() if k not in ("edges", "faces")}
            if self.on_done:
                self.on_done(self)


# ====================================================================== répétition / symétrie
class PatternDialog(QDialog, _ExprMixin):
    def __init__(self, win, obj, feature: dict | None = None, cad: dict | None = None):
        super().__init__(win)
        self.win, self.obj, self.feature = win, obj, feature
        cad = cad or obj.cad or dict(features=[])
        self.setWindowTitle(f"Répétition — {obj.name}" if feature is None else f"Modifier « {feature['name']} »")
        self.setMinimumWidth(460)
        p = dict(feature["params"]) if feature else dict(_last.get("pattern", {}))
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.type = QComboBox()
        self.type.addItems(CS.PATTERN_TYPES)
        self.type.setCurrentText(p.get("type", "Linéaire"))
        f.addRow("Type", self.type)
        self.whole = QCheckBox("Toute la pièce (sinon : les fonctions cochées)")
        self.whole.setChecked(p.get("whole_body", False))
        f.addRow(self.whole)
        self.feats = QListWidget()
        self.feats.setMaximumHeight(120)
        stop = len(cad["features"]) if feature is None else \
            next(i for i, x in enumerate(cad["features"]) if x["id"] == feature["id"])
        chosen = set(p.get("features", []))
        for x in cad["features"][:stop]:
            if x["kind"] in CS.SKETCH_KINDS and not x.get("suppressed"):
                it = QListWidgetItem(x["name"])
                it.setData(Qt.UserRole, x["id"])
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if x["id"] in chosen or (not chosen and x is cad["features"][stop - 1])
                                 else Qt.Unchecked)
                self.feats.addItem(it)
        f.addRow("Fonctions", self.feats)

        def ax_combo(v):
            c = QComboBox()
            c.addItems(["X", "Y", "Z"])
            c.setCurrentText(v if v in ("X", "Y", "Z") else "X")
            return c
        self.axis = ax_combo(p.get("axis", "X"))
        self.rev = QCheckBox("sens −")
        self.rev.setChecked(p.get("reverse", False))
        row = QHBoxLayout()
        row.addWidget(self.axis)
        row.addWidget(self.rev)
        self.lbl_axis = QLabel("Direction")
        f.addRow(self.lbl_axis, row)
        self.count = QSpinBox()
        self.count.setRange(2, 1000)
        self.count.setValue(int(p.get("count", 3)))
        f.addRow("Nombre (avec l'original)", self.count)
        self.num = dict(spacing=espin(-1e5, 1e5, p.get("spacing", 10.0)),
                        spacing2=espin(-1e5, 1e5, p.get("spacing2", 10.0)),
                        angle=espin(1, 360, p.get("angle", 360.0), " °", 2, 15),
                        offset=espin(-1e5, 1e5, p.get("offset", 0.0)),
                        cx=espin(-1e5, 1e5, (p.get("center") or (0, 0, 0))[0]),
                        cy=espin(-1e5, 1e5, (p.get("center") or (0, 0, 0))[1]),
                        cz=espin(-1e5, 1e5, (p.get("center") or (0, 0, 0))[2]))
        self.lbl_sp = QLabel("Pas")
        f.addRow(self.lbl_sp, self.num["spacing"])
        self.axis2 = ax_combo(p.get("axis2", "Y"))
        self.rev2 = QCheckBox("sens −")
        self.rev2.setChecked(p.get("reverse2", False))
        self.count2 = QSpinBox()
        self.count2.setRange(1, 1000)
        self.count2.setValue(int(p.get("count2", 1)))
        row2 = QHBoxLayout()
        row2.addWidget(self.axis2)
        row2.addWidget(self.rev2)
        row2.addWidget(QLabel("×"))
        row2.addWidget(self.count2)
        row2.addWidget(self.num["spacing2"])
        self.lbl_2 = QLabel("2e direction")
        f.addRow(self.lbl_2, row2)
        rowc = QHBoxLayout()
        for k in ("cx", "cy", "cz"):
            rowc.addWidget(self.num[k])
        self.lbl_c = QLabel("Centre (X, Y, Z)")
        f.addRow(self.lbl_c, rowc)
        self.lbl_ang = QLabel("Angle total")
        f.addRow(self.lbl_ang, self.num["angle"])
        self.lbl_off = QLabel("Position du plan")
        f.addRow(self.lbl_off, self.num["offset"])
        lay.addLayout(f)
        note = QLabel("Axes et centre dans le repère de la pièce (ses coordonnées d'origine, même si elle a été "
                      "déplacée).")
        note.setWordWrap(True)
        note.setStyleSheet("color: #999;")
        lay.addWidget(note)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        bb = _buttons(self)
        self.ok = bb.button(QDialogButtonBox.Ok)
        lay.addWidget(bb)
        self._load_exprs(feature)
        self.type.currentIndexChanged.connect(self._vis)
        self.whole.toggled.connect(self._vis)
        if not self.feats.count():
            self.whole.setChecked(True)
            self.whole.setEnabled(False)
        self._vis()

    def _vis(self, *_):
        t = self.type.currentText()
        lin, circ, mir = t == "Linéaire", t == "Circulaire", t == "Symétrie"
        self.lbl_axis.setText("Direction" if lin else "Axe de rotation" if circ else "Normale du plan")
        self.rev.setVisible(lin)
        for w in (self.count,):
            w.setEnabled(not mir)
        for w in (self.lbl_sp, self.num["spacing"], self.lbl_2, self.axis2, self.rev2, self.count2,
                  self.num["spacing2"]):
            w.setVisible(lin)
        for w in (self.lbl_c, self.num["cx"], self.num["cy"], self.num["cz"], self.lbl_ang, self.num["angle"]):
            w.setVisible(circ)
        for w in (self.lbl_off, self.num["offset"]):
            w.setVisible(mir)
        self.feats.setEnabled(not self.whole.isChecked())
        self.adjustSize()

    def params(self) -> dict:
        n = self.num
        return dict(type=self.type.currentText(), whole_body=self.whole.isChecked(),
                    features=[self.feats.item(i).data(Qt.UserRole) for i in range(self.feats.count())
                              if self.feats.item(i).checkState() == Qt.Checked],
                    axis=self.axis.currentText(), reverse=self.rev.isChecked(), count=self.count.value(),
                    spacing=n["spacing"].value(), axis2=self.axis2.currentText(), reverse2=self.rev2.isChecked(),
                    count2=self.count2.value(), spacing2=n["spacing2"].value(), angle=n["angle"].value(),
                    offset=n["offset"].value(), center=[n["cx"].value(), n["cy"].value(), n["cz"].value()])

    def accept(self):
        p = self.params()
        if not p["whole_body"] and not p["features"]:
            self.msg.setText("<span style='color:#ff7070'>Cochez au moins une fonction (ou « Toute la pièce »).</span>")
            return
        _last["pattern"] = {k: v for k, v in p.items() if k != "features"}
        super().accept()


# ====================================================================== variables
class VariablesDialog(QDialog):
    COLS = ["Nom", "Expression", "Valeur", "Commentaire"]

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Variables de conception")
        self.resize(620, 420)
        lay = QVBoxLayout(self)
        note = QLabel("Nommez les dimensions clés (ex. <b>L</b> = 60, <b>e</b> = L / 20) puis tapez leur nom à la place "
                      "d'une valeur : dans une cote d'esquisse (double-clic) ou un réglage de fonction (champ violet = "
                      "lié). Changer une variable recalcule toutes les pièces. Opérations : + − × / ^, parenthèses, "
                      "sqrt, sin / cos / tan (degrés), min, max, pi.")
        note.setWordWrap(True)
        lay.addWidget(note)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        for r in win.doc.params:
            self._add_row(r.get("name", ""), r.get("expr", ""), r.get("comment", ""))
        self.table.itemChanged.connect(lambda *_: self._evaluate())
        lay.addWidget(self.table)
        row = QHBoxLayout()
        add = QPushButton("Ajouter")
        add.clicked.connect(lambda: (self._add_row(self._free_name(), "10", ""), self._evaluate()))
        rem = QPushButton("Supprimer")
        rem.clicked.connect(self._remove)
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        lay.addLayout(row)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        bb = _buttons(self, "Appliquer et recalculer")
        self.ok = bb.button(QDialogButtonBox.Ok)
        lay.addWidget(bb)
        self._evaluate()

    def _free_name(self):
        names = {r["name"] for r in self.rows()}
        for base in ("L", "l", "H", "e", "D", "a", "b", "c"):
            if base not in names:
                return base
        i = 1
        while f"v{i}" in names:
            i += 1
        return f"v{i}"

    def _add_row(self, name, expr, comment):
        self.table.blockSignals(True)
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, v in enumerate([name, expr, "", comment]):
            it = QTableWidgetItem(v)
            if c == 2:
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            self.table.setItem(r, c, it)
        self.table.blockSignals(False)

    def _remove(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)
        self._evaluate()

    def rows(self) -> list:
        out = []
        for r in range(self.table.rowCount()):
            t = [(self.table.item(r, c).text().strip() if self.table.item(r, c) else "") for c in range(4)]
            out.append(dict(name=t[0], expr=t[1], comment=t[3]))
        return out

    def _evaluate(self):
        from ..core.params import solve_table
        rows = self.rows()
        values, errors = solve_table(rows)
        names = [r["name"] for r in rows]
        dup = {n for n in names if n and names.count(n) > 1}
        self.table.blockSignals(True)
        for r, row in enumerate(rows):
            it = self.table.item(r, 2)
            n = row["name"]
            if n in dup:
                it.setText("nom en double")
                it.setForeground(QBrush(QColor("#ff6b6b")))
            elif n in errors:
                it.setText(errors[n])
                it.setForeground(QBrush(QColor("#ff6b6b")))
            elif n in values:
                it.setText(f"{values[n]:.6g}".replace(".", ","))
                it.setForeground(QBrush(QColor("#7CF29A")))
            else:
                it.setText("")
        self.table.blockSignals(False)
        bad = bool(errors or dup or any(not r["name"] for r in rows))
        self.msg.setText("<span style='color:#ff7070'>Corrigez les lignes en rouge (et les noms vides).</span>"
                         if bad else f"{len(values)} variable(s).")
        self.ok.setEnabled(not bad)
        self.values = values

    def accept(self):
        removed = {r["name"] for r in self.win.doc.params} - {r["name"] for r in self.rows()}
        used = [n for n in removed if self.win.variable_users(n)]
        if used:
            QMessageBox.warning(self, "Variables", "Encore utilisée(s) : " + ", ".join(
                f"{n} ({', '.join(self.win.variable_users(n)[:3])})" for n in used) +
                "\nRemplacez d'abord ces expressions par une valeur.")
            return
        super().accept()


# ====================================================================== plan de construction
class PlaneDialog(QDialog, _ExprMixin):
    def __init__(self, win, plane: dict | None = None):
        from ..core import planes as PL
        from ..core.sketch import PRESETS
        super().__init__(win)
        self.win, self.plane = win, plane
        self.setWindowTitle("Plan de construction" if plane is None else f"Modifier « {plane['name']} »")
        self.setMinimumWidth(460)
        d = dict(plane) if plane else {}
        pick = win.viewport.last_pick
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.kind = QComboBox()
        for k, t in PL.KINDS.items():
            if k == "face" and not pick and d.get("kind") != "face":
                continue
            self.kind.addItem(t, k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(d.get("kind", "offset"))))
        f.addRow("Type", self.kind)
        self.base = QComboBox()
        for n in PRESETS:
            self.base.addItem(f"Plan {n}", n)
        excluded = set(PL.dependents(win.doc.planes, plane["id"])) | {plane["id"]} if plane else set()
        for q in win.doc.planes:
            if q["id"] not in excluded:
                self.base.addItem(q["name"], q["id"])
        self.base.setCurrentIndex(max(0, self.base.findData(d.get("base", "XY (dessus)"))))
        self.lbl_base = QLabel("Plan de base")
        f.addRow(self.lbl_base, self.base)
        self.axis = QComboBox()
        self.axis.addItem("Axe horizontal du plan de base (X)", "u")
        self.axis.addItem("Axe vertical du plan de base (Y)", "v")
        self.axis.setCurrentIndex(max(0, self.axis.findData(d.get("axis", "u"))))
        self.lbl_axis = QLabel("Rotation autour de")
        f.addRow(self.lbl_axis, self.axis)
        self.num = dict(offset=espin(-1e5, 1e5, d.get("offset", 10.0 if not plane else 0.0)),
                        angle=espin(-360, 360, d.get("angle", 45.0), " °", 2, 5))
        self.lbl_ang = QLabel("Angle")
        f.addRow(self.lbl_ang, self.num["angle"])
        f.addRow("Décalage (normale)", self.num["offset"])
        pts = d.get("pts") or [[0, 0, 0], [10, 0, 0], [0, 10, 0]]
        self.pts = []
        self.pt_rows = []
        for i in range(3):
            row = QHBoxLayout()
            ws = [espin(-1e5, 1e5, pts[i][j]) for j in range(3)]
            for w in ws:
                row.addWidget(w)
            b = QPushButton("Point cliqué")
            b.setToolTip("Reprend le dernier point cliqué sur un objet dans la vue 3D")
            b.clicked.connect(lambda _=False, ws=ws: self._take_pick(ws))
            row.addWidget(b)
            lab = QLabel(f"Point {i + 1}")
            f.addRow(lab, row)
            self.pts.append(ws)
            self.pt_rows.append((lab, ws, b))
        self.face = dict(origin=d.get("origin"), normal=d.get("normal"), up=d.get("up"))
        if pick and not plane:
            up = np.array(win.viewport.camera.GetViewUp())
            self.face = dict(origin=list(map(float, pick["point"])), normal=list(map(float, pick["normal"])),
                             up=list(map(float, up)))
        lay.addLayout(f)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        bb = _buttons(self, "OK")
        self.ok = bb.button(QDialogButtonBox.Ok)
        lay.addWidget(bb)
        self._load_exprs(plane)
        self.kind.currentIndexChanged.connect(self._vis)
        for w in list(self.num.values()) + [x for ws in self.pts for x in ws]:
            w.valueChanged.connect(lambda *_: self._preview())
        self.base.currentIndexChanged.connect(lambda *_: self._preview())
        self.axis.currentIndexChanged.connect(lambda *_: self._preview())
        self.finished.connect(lambda *_: (win.viewport.clear_overlay("cad_preview"), win.draw_planes()))
        self._vis()

    def _take_pick(self, ws):
        pk = self.win.viewport.last_pick
        if not pk:
            self.msg.setText("Cliquez d'abord un point sur un objet dans la vue 3D (outil Navigation).")
            return
        for w, v in zip(ws, pk["point"]):
            w.setValue(float(v))

    def _vis(self, *_):
        k = self.kind.currentData()
        for w in (self.lbl_base, self.base):
            w.setVisible(k in ("offset", "angle"))
        for w in (self.lbl_axis, self.axis, self.lbl_ang, self.num["angle"]):
            w.setVisible(k == "angle")
        for lab, ws, b in self.pt_rows:
            for w in [lab, b] + ws:
                w.setVisible(k == "3pts")
        self.adjustSize()
        self._preview()

    def definition(self) -> dict:
        k = self.kind.currentData()
        d = dict(kind=k, offset=self.num["offset"].value(), exprs=self.exprs())
        if k in ("offset", "angle"):
            d["base"] = self.base.currentData()
        if k == "angle":
            d.update(axis=self.axis.currentData(), angle=self.num["angle"].value())
        if k == "3pts":
            d["pts"] = [[w.value() for w in ws] for ws in self.pts]
        if k == "face":
            d.update(self.face)
        for key in ("offset", "angle"):
            if key not in d and key in d["exprs"]:
                del d["exprs"][key]
        return d

    def _preview(self):
        from ..core import planes as PL
        try:
            pl = PL.plane_of(dict(self.definition(), name="", id=""), {q["id"]: q for q in self.win.doc.planes})
        except Exception as exc:  # noqa: BLE001
            self.msg.setText(f"<span style='color:#ff7070'>{exc}</span>")
            self.ok.setEnabled(False)
            return
        self.ok.setEnabled(True)
        n = pl.n / np.linalg.norm(pl.n)
        self.msg.setText(f"Origine ({pl.origin[0]:.2f} ; {pl.origin[1]:.2f} ; {pl.origin[2]:.2f}) · normale "
                         f"({n[0]:.3f} ; {n[1]:.3f} ; {n[2]:.3f})".replace(".", ","))
        self.win.draw_planes(extra=("(aperçu)", pl))
