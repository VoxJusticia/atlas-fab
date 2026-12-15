"""Panneau gauche : liste des objets + propriétés de l'objet actif."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QMenu, QDoubleSpinBox, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QSlider, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core.document import Document, SceneObject
from .icons import icon


def _swatch(color: str) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(QColor(color))
    return QIcon(pm)


def _spin(lo, hi, dec, suffix, step):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSuffix(suffix)
    s.setSingleStep(step)
    s.setKeyboardTracking(False)
    s.setMinimumWidth(70)
    return s


GROUP_ROLE = Qt.UserRole + 1          # nom du groupe sur les lignes d'en-tête de groupe
INDENT = "      "


class ObjectPanel(QWidget):
    deleteRequested = Signal()
    multiAction = Signal(str)          # action sur les objets sélectionnés (menu clic droit de la liste)

    def __init__(self, doc: Document, parent=None):
        super().__init__(parent)
        self.doc = doc
        self._updating = False
        self._undo_armed_for = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)

        # ---------------------------------------------------------- liste
        self.list = QListWidget()
        self.list.setToolTip("Case = visible · double-clic = renommer · Suppr = supprimer\n"
                             "Ctrl / Maj + clic : plusieurs objets · clic droit : cacher, grouper, booléens…")
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.currentItemChanged.connect(self._on_current)
        self.list.itemChanged.connect(self._on_item_changed)
        self.list.itemSelectionChanged.connect(self._on_selection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        lay.addWidget(QLabel("<b>Objets</b>"))
        lay.addWidget(self.list, 2)

        # ---------------------------------------------------------- apparence
        self.props = QWidget()
        pl = QVBoxLayout(self.props)
        pl.setContentsMargins(0, 0, 0, 0)

        g_app = QGroupBox("Apparence")
        fa = QFormLayout(g_app)
        self.color_btn = QPushButton()
        self.color_btn.clicked.connect(self._pick_color)
        fa.addRow("Couleur", self.color_btn)
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(5, 100)
        self.opacity.valueChanged.connect(self._on_opacity)
        self.opacity_lbl = QLabel()
        row = QHBoxLayout()
        row.addWidget(self.opacity)
        row.addWidget(self.opacity_lbl)
        fa.addRow("Opacité", row)
        self.visible = QCheckBox("Visible")
        self.visible.toggled.connect(self._on_visible)
        fa.addRow("", self.visible)
        pl.addWidget(g_app)

        # ---------------------------------------------------------- courbes
        g_cv = QGroupBox("Courbes")
        cl = QVBoxLayout(g_cv)
        self.curve_list = QListWidget()
        self.curve_list.setMaximumHeight(90)
        self.curve_list.currentItemChanged.connect(self._on_curve_current)
        cl.addWidget(self.curve_list)
        row = QHBoxLayout()
        self.curve_new = QPushButton(icon("curve_new"), "Nouvelle")
        self.curve_new.clicked.connect(self._new_curve)
        self.curve_del = QPushButton(icon("delete"), "")
        self.curve_del.setToolTip("Supprimer la courbe")
        self.curve_del.clicked.connect(self._delete_curve)
        self.curve_closed = QCheckBox("Fermée")
        self.curve_closed.toggled.connect(self._on_curve_closed)
        row.addWidget(self.curve_new)
        row.addWidget(self.curve_del)
        row.addWidget(self.curve_closed)
        cl.addLayout(row)
        self.curve_info = QLabel()
        self.curve_info.setStyleSheet("color: #aaa;")
        self.curve_info.setWordWrap(True)
        cl.addWidget(self.curve_info)
        # points de la courbe active : coordonnées modifiables (monde, mm) ; ils restent projetés sur la surface
        self.pt_table = QTableWidget(0, 3)
        self.pt_table.setHorizontalHeaderLabels(["X", "Y", "Z"])
        self.pt_table.verticalHeader().setDefaultSectionSize(22)
        self.pt_table.horizontalHeader().setStretchLastSection(True)
        for i in range(3):
            self.pt_table.setColumnWidth(i, 78)
        self.pt_table.setMinimumHeight(110)
        self.pt_table.setMaximumHeight(200)
        self.pt_table.setToolTip("Double-clic pour modifier une coordonnée (mm). Le point est ensuite reprojeté "
                                 "sur la surface.")
        self.pt_table.itemChanged.connect(self._on_point_edited)
        cl.addWidget(self.pt_table)
        prow = QHBoxLayout()
        self.pt_del = QPushButton(icon("delete"), "Point")
        self.pt_del.setToolTip("Supprimer les points sélectionnés dans le tableau")
        self.pt_del.clicked.connect(self._delete_points)
        self.pt_rev = QPushButton(icon("reverse"), "Inverser le sens")
        self.pt_rev.clicked.connect(self._reverse_curve)
        prow.addWidget(self.pt_del)
        prow.addWidget(self.pt_rev)
        cl.addLayout(prow)
        pl.addWidget(g_cv)

        # ---------------------------------------------------------- transformation
        g_tr = QGroupBox("Position et échelle")
        gl = QGridLayout(g_tr)
        self.pos = [_spin(-1e6, 1e6, 3, " mm", 1.0) for _ in range(3)]
        self.scl = [_spin(0.1, 100000, 2, " %", 1.0) for _ in range(3)]
        for i, axis in enumerate("XYZ"):
            gl.addWidget(QLabel(axis), 0, i + 1, alignment=Qt.AlignCenter)
            gl.addWidget(self.pos[i], 1, i + 1)
            gl.addWidget(self.scl[i], 2, i + 1)
            self.pos[i].valueChanged.connect(self._on_transform)
            self.scl[i].valueChanged.connect(lambda _v, a=i: self._on_scale(a))
        gl.addWidget(QLabel("Pos."), 1, 0)
        gl.addWidget(QLabel("Échelle"), 2, 0)
        self.iso = QCheckBox("Échelle isotrope")
        self.iso.setChecked(True)
        gl.addWidget(self.iso, 3, 0, 1, 4)
        b_z0 = QPushButton(icon("drop_z0"), "Poser sur Z = 0")
        b_z0.clicked.connect(self.drop_to_z0)
        b_ctr = QPushButton(icon("center"), "Centrer en X/Y")
        b_ctr.clicked.connect(self.center_xy)
        b_rst = QPushButton(icon("reset"), "Réinitialiser")
        b_rst.clicked.connect(self.reset_transform)
        gl.addWidget(b_z0, 4, 0, 1, 2)
        gl.addWidget(b_ctr, 4, 2, 1, 2)
        gl.addWidget(b_rst, 5, 0, 1, 4)
        pl.addWidget(g_tr)

        # ---------------------------------------------------------- infos
        g_info = QGroupBox("Informations")
        il = QVBoxLayout(g_info)
        self.info = QLabel()
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.info.setWordWrap(True)
        il.addWidget(self.info)
        pl.addWidget(g_info)

        # informations juste sous la liste (toujours visibles) ; Courbes seulement quand elles servent
        pl.removeWidget(g_info)
        pl.insertWidget(0, g_info)
        self.g_cv = g_cv
        self._curve_tool = False

        lay.addWidget(self.props, 3)
        lay.addStretch()

        doc.objectAdded.connect(self._on_added)
        doc.objectRemoved.connect(self._on_removed)
        doc.objectChanged.connect(self._on_changed)
        doc.activeChanged.connect(self._on_active)
        doc.curvesChanged.connect(self._on_curves_changed)
        self.curve_length = None  # fonction (objet, courbe) -> longueur, fournie par la fenêtre
        self._on_active(None)

    # ================================================================ liste
    def _item(self, obj_id: int) -> QListWidgetItem | None:
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == obj_id:
                return it
        return None

    @staticmethod
    def _label(obj: SceneObject) -> str:
        return (INDENT if getattr(obj, "group", None) else "") + obj.name

    def _new_item(self, obj: SceneObject) -> QListWidgetItem:
        it = QListWidgetItem(_swatch(obj.color), self._label(obj))
        it.setData(Qt.UserRole, obj.id)
        it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
        it.setCheckState(Qt.Checked if obj.visible else Qt.Unchecked)
        return it

    def _group_check(self, name) -> Qt.CheckState:
        vis = [o.visible for o in self.doc.objects if getattr(o, "group", None) == name]
        return Qt.Checked if all(vis) else Qt.Unchecked if not any(vis) else Qt.PartiallyChecked

    def rebuild(self):
        """Liste reconstruite : les objets d'un groupe sous une ligne d'en-tête (case = visibilité du groupe)."""
        sel = {o.id for o in self.selected_objects(fallback=False)}
        self._updating = True
        try:
            self.list.clear()
            done = set()
            for o in self.doc.objects:
                g = getattr(o, "group", None)
                if g is None:
                    self.list.addItem(self._new_item(o))
                    continue
                if g in done:
                    continue
                done.add(g)
                h = QListWidgetItem(icon("cad_asm"), f"{g}")
                h.setData(Qt.UserRole, None)
                h.setData(GROUP_ROLE, g)
                f = h.font()
                f.setBold(True)
                h.setFont(f)
                h.setFlags((h.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsEditable)
                h.setCheckState(self._group_check(g))
                h.setToolTip("Groupe : clic = sélectionner tous ses objets · case = tout afficher / cacher")
                self.list.addItem(h)
                for m in self.doc.objects:
                    if getattr(m, "group", None) == g:
                        self.list.addItem(self._new_item(m))
            for i in range(self.list.count()):
                it = self.list.item(i)
                if it.data(Qt.UserRole) in sel:
                    it.setSelected(True)
            if self.doc.active is not None:
                it = self._item(self.doc.active.id)
                if it is not None:
                    self.list.setCurrentItem(it, QItemSelectionModel.NoUpdate)
        finally:
            self._updating = False

    def _on_added(self, obj: SceneObject):
        if getattr(obj, "group", None) or any(getattr(o, "group", None) for o in self.doc.objects):
            self.rebuild()
            return
        self._updating = True
        self.list.addItem(self._new_item(obj))
        self._updating = False

    def _on_removed(self, obj_id: int):
        it = self._item(obj_id)
        if it is not None:
            self._updating = True
            self.list.takeItem(self.list.row(it))
            self._updating = False
        if any(getattr(o, "group", None) for o in self.doc.objects) or self._headers():
            self.rebuild()

    def _headers(self):
        return [self.list.item(i) for i in range(self.list.count())
                if self.list.item(i).data(GROUP_ROLE) is not None]

    def _on_current(self, cur: QListWidgetItem | None, _prev):
        if self._updating or cur is None:
            return
        if cur.data(GROUP_ROLE) is not None:
            return                                   # en-tête de groupe : voir _on_selection
        self.doc.set_active(self.doc.get(cur.data(Qt.UserRole)))

    def _on_selection(self):
        """Un en-tête de groupe sélectionné sélectionne tous les objets du groupe."""
        if self._updating:
            return
        heads = [it for it in self.list.selectedItems() if it.data(GROUP_ROLE) is not None]
        if not heads:
            return
        names = {h.data(GROUP_ROLE) for h in heads}
        self._updating = True
        try:
            first = None
            for i in range(self.list.count()):
                it = self.list.item(i)
                o = self.doc.get(it.data(Qt.UserRole)) if it.data(Qt.UserRole) is not None else None
                if o is not None and getattr(o, "group", None) in names:
                    it.setSelected(True)
                    first = first or o
        finally:
            self._updating = False
        if first is not None and (self.doc.active is None or self.doc.active.group not in names):
            self.doc.set_active(first)

    def selected_objects(self, fallback: bool = True) -> list:
        """Objets sélectionnés dans la liste (en-têtes de groupe = tous leurs objets), dans l'ordre de la scène."""
        ids, groups = set(), set()
        for it in self.list.selectedItems():
            if it.data(GROUP_ROLE) is not None:
                groups.add(it.data(GROUP_ROLE))
            elif it.data(Qt.UserRole) is not None:
                ids.add(it.data(Qt.UserRole))
        out = [o for o in self.doc.objects if o.id in ids or getattr(o, "group", None) in groups]
        if not out and fallback and self.doc.active is not None:
            out = [self.doc.active]
        return out

    def _context_menu(self, pos):
        it = self.list.itemAt(pos)
        if it is not None and not it.isSelected():
            self.list.setCurrentItem(it)
        objs = self.selected_objects()
        if not objs:
            return
        n = len(objs)
        m = QMenu(self)
        acts = [("show", f"Afficher ({n})", "eye"), ("hide", f"Cacher ({n})", "eye_off"),
                ("isolate", "Afficher seulement la sélection", None), ("show_all", "Tout afficher", None), None,
                ("group", "Grouper…" if n > 1 else "Mettre dans un groupe…", "cad_asm"),
                ("ungroup", "Sortir du groupe", None), None,
                ("union", f"Union des {n} objets", "bool_union"),
                ("difference", "Différence : l'actif moins les autres", "bool_difference"),
                ("intersection", f"Intersection des {n} objets", "bool_intersection"),
                ("merge", "Fusionner en un seul objet (sans booléen)", None), None,
                ("duplicate", f"Dupliquer ({n})", "duplicate"), ("delete", f"Supprimer ({n})", "delete")]
        for a in acts:
            if a is None:
                m.addSeparator()
                continue
            key, text, ico = a
            act = m.addAction(icon(ico) if ico else QIcon(), text)
            act.setData(key)
            if key in ("union", "difference", "intersection", "merge") and n < 2:
                act.setEnabled(False)
            if key == "ungroup" and not any(getattr(o, "group", None) for o in objs):
                act.setEnabled(False)
        chosen = m.exec(self.list.viewport().mapToGlobal(pos))
        if chosen is not None and chosen.data():
            self.multiAction.emit(chosen.data())

    def _on_item_changed(self, it: QListWidgetItem):
        if self._updating:
            return
        g = it.data(GROUP_ROLE)
        if g is not None:                            # case d'un groupe : tout le groupe
            on = it.checkState() != Qt.Unchecked
            with self.doc.labelled(f"Visibilité · groupe {g}"), self.doc.group():
                for o in self.doc.objects:
                    if getattr(o, "group", None) == g:
                        self.doc.set_visible(o, on)
            return
        obj = self.doc.get(it.data(Qt.UserRole))
        if obj is None:
            return
        name = it.text().strip() or obj.name
        visible = it.checkState() == Qt.Checked
        if name != obj.name:
            obj.name = name
            self.doc.notify(obj)
        if visible != obj.visible:
            sel = self.selected_objects(fallback=False)
            targets = sel if obj in sel and len(sel) > 1 else [obj]   # case cochée dans une sélection : toutes
            with self.doc.labelled("Visibilité"), self.doc.group():
                for o in targets:
                    self.doc.set_visible(o, visible)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Delete:
            self.deleteRequested.emit()
        else:
            super().keyPressEvent(e)

    # ================================================================ actif
    def _on_active(self, obj: SceneObject | None):
        self._undo_armed_for = None
        self.props.setEnabled(obj is not None)
        if obj is not None:
            it = self._item(obj.id)
            if it is not None and self.list.currentItem() is not it:
                self._updating = True
                self.list.setCurrentItem(it)
                self._updating = False
        self._refresh(obj)
        if obj is not None:
            self._on_curves_changed(obj)
        else:
            self.curve_list.clear()
        self._update_curve_box(obj)

    def _on_changed(self, obj: SceneObject, geometry: bool):
        it = self._item(obj.id)
        if it is not None:
            self._updating = True
            it.setText(self._label(obj))
            it.setIcon(_swatch(obj.color))
            it.setCheckState(Qt.Checked if obj.visible else Qt.Unchecked)
            for h in self._headers():
                h.setCheckState(self._group_check(h.data(GROUP_ROLE)))
            self._updating = False
        if geometry:
            self._undo_armed_for = None
        if obj is self.doc.active:
            self._refresh(obj)

    def _refresh(self, obj: SceneObject | None):
        self._updating = True
        try:
            if obj is None:
                self.info.setText("Aucun objet. Importez un STL ou un STEP (Ctrl+O) ou glissez-le ici.")
                return
            self.color_btn.setText(obj.color.upper())
            self.color_btn.setIcon(_swatch(obj.color))
            self.opacity.setValue(int(round(obj.opacity * 100)))
            self.opacity_lbl.setText(f"{int(round(obj.opacity * 100))} %")
            self.visible.setChecked(obj.visible)
            for i in range(3):
                self.pos[i].setValue(float(obj.translation[i]))
                self.scl[i].setValue(float(obj.scale[i] * 100))
            self.info.setText(self._info_text(obj))
        finally:
            self._updating = False

    @staticmethod
    def _info_text(obj: SceneObject) -> str:
        m = obj.world_mesh()
        lo, hi = m.bounds()
        size = hi - lo
        st = obj.mesh.stats(obj.scale)           # en cache : déplacer / tourner ne recalcule rien
        holes = st["holes"]
        mb = m.stl_size_bytes() / 1e6
        closed = ("<span style='color:#8fd18f'>● fermé (étanche)</span>" if holes == 0 else
                  f"<span style='color:#ff9a6b'>● ouvert : {holes} arêtes de bord</span>")
        lines = [
            f"<b>{size[0]:.2f} × {size[1]:.2f} × {size[2]:.2f} mm</b>",
            f"Volume {abs(st['volume']) / 1000:.3f} cm³ · {closed}",
            f"{m.n_faces:,} triangles · {m.n_vertices:,} sommets · STL {mb:.2f} Mo".replace(",", " "),
            f"X {lo[0]:.3f} → {hi[0]:.3f} · Y {lo[1]:.3f} → {hi[1]:.3f} · Z {lo[2]:.3f} → {hi[2]:.3f}",
            f"Arêtes : moy. {st['emean']:.3f} / max {st['emax']:.3f} mm" if m.n_faces else "",
        ]
        if obj.source_brep is not None:
            cad = getattr(obj, "cad", None)
            if cad is not None:
                nf = len(cad.get("features", []))
                bad = sum(1 for st in cad.get("states") or [] if st.startswith("erreur"))
                lines.append(f"<span style='color:#b18cff'>◆ Pièce CAO paramétrique · {nf} fonction(s)"
                             + (f" · <span style='color:#ff6b6b'>{bad} en erreur</span>" if bad else "")
                             + " · STEP exact</span>")
            else:
                lines.append("<span style='color:#8fd18f'>B-rep STEP d'origine conservée</span>")
        return "<br>".join(l for l in lines if l)

    # ================================================================ édition
    def _arm_undo(self, obj: SceneObject):
        """Une seule entrée d'annulation par série de réglages sur un même objet."""
        if self._undo_armed_for is not obj.id:
            self.doc.push_transform_undo(obj)
            self._undo_armed_for = obj.id

    def _pick_color(self):
        obj = self.doc.active
        if obj is None:
            return
        c = QColorDialog.getColor(QColor(obj.color), self, "Couleur de l'objet")
        if c.isValid():
            obj.color = c.name()
            self.doc.notify(obj)

    def _on_opacity(self, v: int):
        self.opacity_lbl.setText(f"{v} %")
        obj = self.doc.active
        if obj is None or self._updating:
            return
        obj.opacity = v / 100
        self.doc.notify(obj)

    def _on_visible(self, on: bool):
        obj = self.doc.active
        if obj is None or self._updating:
            return
        obj.visible = on
        self.doc.notify(obj)

    def _on_transform(self, *_):
        obj = self.doc.active
        if obj is None or self._updating:
            return
        self._arm_undo(obj)
        obj.translation = np.array([s.value() for s in self.pos])
        self.doc.notify(obj)
        self.info.setText(self._info_text(obj))

    def _on_scale(self, axis: int):
        obj = self.doc.active
        if obj is None or self._updating:
            return
        self._arm_undo(obj)
        if self.iso.isChecked():
            v = self.scl[axis].value()
            self._updating = True
            for s in self.scl:
                s.setValue(v)
            self._updating = False
        obj.scale = np.array([s.value() / 100 for s in self.scl])
        self.doc.notify(obj)
        self.info.setText(self._info_text(obj))

    def drop_to_z0(self):
        obj = self.doc.active
        if obj is None:
            return
        self._arm_undo(obj)
        lo, _ = obj.world_mesh().bounds()
        obj.translation = obj.translation - np.array([0, 0, lo[2]])
        self.doc.notify(obj)
        self._refresh(obj)

    def center_xy(self):
        obj = self.doc.active
        if obj is None:
            return
        self._arm_undo(obj)
        c = obj.world_mesh().center()
        obj.translation = obj.translation - np.array([c[0], c[1], 0])
        self.doc.notify(obj)
        self._refresh(obj)

    def reset_transform(self):
        obj = self.doc.active
        if obj is None:
            return
        self._arm_undo(obj)
        obj.reset_transform()
        self.doc.notify(obj)
        self._refresh(obj)

    # ================================================================ courbes
    def set_curve_tool(self, on: bool):
        """Outil Courbe actif : le bloc Courbes s'affiche (sinon seulement si l'objet a des courbes)."""
        self._curve_tool = on
        self._update_curve_box(self.doc.active)

    def _update_curve_box(self, obj):
        self.g_cv.setVisible(self._curve_tool or bool(obj is not None and obj.curves))

    def _on_curves_changed(self, obj: SceneObject):
        if obj is not self.doc.active:
            return
        self._update_curve_box(obj)
        self._updating = True
        try:
            self.curve_list.clear()
            current = None
            for c in obj.curves:
                it = QListWidgetItem(f"{c.name}  ({len(c.points)} pts)")
                it.setData(Qt.UserRole, c.id)
                self.curve_list.addItem(it)
                if c is self.doc.active_curve:
                    current = it
            if current is not None:
                self.curve_list.setCurrentItem(current)
            c = self.doc.active_curve if self.doc.owner_of(self.doc.active_curve) is obj else None
            self.curve_del.setEnabled(c is not None)
            self.curve_closed.setEnabled(c is not None)
            self.curve_closed.setChecked(bool(c and c.closed))
            if c is None:
                self.curve_info.setText("Clic sur la pièce : ajouter un point.")
            else:
                length = self.curve_length(obj, c) if self.curve_length else None
                self.curve_info.setText(f"{c.name} : {len(c.points)} points" +
                                        (f" · longueur {length:.2f} mm" if length else ""))
            self._fill_points(obj, c)
        finally:
            self._updating = False

    def _fill_points(self, obj, c):
        t = self.pt_table
        t.blockSignals(True)
        if c is None or not len(c.points):
            t.setRowCount(0)
        else:
            m = obj.matrix()
            w = c.points @ m[:3, :3].T + m[:3, 3]
            t.setRowCount(len(w))
            for i, p in enumerate(w):
                for k in range(3):
                    t.setItem(i, k, QTableWidgetItem(f"{p[k]:.3f}"))
        t.blockSignals(False)
        for b in (self.pt_del, self.pt_rev):
            b.setEnabled(c is not None and len(c.points) > 0)

    def _on_point_edited(self, item):
        obj, c = self.doc.active, self.doc.active_curve
        if self._updating or obj is None or c is None or item.row() >= len(c.points):
            return
        try:
            val = float(item.text().replace(",", "."))
        except ValueError:
            self._on_curves_changed(obj)
            return
        m = obj.matrix()
        w = c.points[item.row()] @ m[:3, :3].T + m[:3, 3]
        w[item.column()] = val
        self.doc.push_transform_undo(obj)
        c.points = c.points.copy()
        c.points[item.row()] = np.linalg.solve(m[:3, :3], w - m[:3, 3])
        self.doc.curvesChanged.emit(obj)

    def _delete_points(self):
        obj, c = self.doc.active, self.doc.active_curve
        rows = sorted({i.row() for i in self.pt_table.selectedIndexes()})
        if obj is None or c is None or not rows:
            return
        self.doc.push_transform_undo(obj)
        c.points = np.delete(c.points, rows, axis=0)
        self.doc.curvesChanged.emit(obj)

    def _reverse_curve(self):
        obj, c = self.doc.active, self.doc.active_curve
        if obj is None or c is None:
            return
        self.doc.push_transform_undo(obj)
        c.points = c.points[::-1].copy()
        self.doc.curvesChanged.emit(obj)

    def _on_curve_current(self, cur, _prev):
        if self._updating or cur is None or self.doc.active is None:
            return
        cid = cur.data(Qt.UserRole)
        self.doc.set_active_curve(next((c for c in self.doc.active.curves if c.id == cid), None))

    def _new_curve(self):
        if self.doc.active is not None:
            self.doc.new_curve(self.doc.active)

    def _delete_curve(self):
        obj, c = self.doc.active, self.doc.active_curve
        if obj is not None and c is not None:
            self.doc.delete_curve(obj, c)

    def _on_curve_closed(self, on: bool):
        obj, c = self.doc.active, self.doc.active_curve
        if self._updating or obj is None or c is None:
            return
        self.doc.push_transform_undo(obj)
        c.closed = on
        self.doc.curvesChanged.emit(obj)
