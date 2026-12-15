"""Éditeur d'esquisse : dessin 2D sur un plan (grille, aimantation, cotes éditables), puis extrusion ou
révolution, avec aperçu dans la vue 3D.

Souris : clic gauche = outil actif · molette = zoom · clic droit / milieu glissé = déplacer la vue.
Contour libre : clic = point, clic sur le 1er point / double-clic / Entrée = fermer, Retour arrière =
retirer le dernier point, Échap = annuler. Suppr = supprimer la forme sélectionnée.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
                               QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
                               QPushButton, QRadioButton, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ..core import sketch as sk
from .icons import icon

_last: dict = {}          # dernière esquisse et derniers réglages (pour rouvrir et corriger)

TOOLS = [("select", "Sélection", "cursor-default-outline"), ("rect", "Rectangle", "rectangle-outline"),
         ("circle", "Cercle", "circle-outline"), ("slot", "Oblong", "pill"),
         ("ngon", "Polygone régulier", "hexagon-outline"), ("poly", "Contour libre", "vector-polyline")]
RESULTS = ["Nouvel objet", "Ajouter à l'objet actif (union)", "Retirer de l'objet actif (poche, perçage)",
           "Garder l'intersection avec l'objet actif"]

ADD_COL, SUB_COL, SEL_COL = QColor("#9C8CFF"), QColor("#FF9F4D"), QColor("#FFE14D")


def _spin(lo, hi, val, step=1.0, suffix=" mm", dec=3):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


# ===================================================================== zone de dessin
class SketchCanvas(QWidget):
    changed = Signal()                 # la géométrie a changé
    selected = Signal(int)             # indice de la forme sélectionnée (-1 = aucune)
    toolDone = Signal()

    def __init__(self, sketch: sk.Sketch, parent=None):
        super().__init__(parent)
        self.sketch = sketch
        self.tool = "select"
        self.sub_mode = False
        self.snap_grid, self.step = True, 1.0
        self.k, self.c = 6.0, np.zeros(2)       # px / mm, centre de la vue (mm)
        self.sel = -1
        self.refs_section: list[np.ndarray] = []
        self.refs_proj: list[np.ndarray] = []
        self.axis_line = None                   # ("v" | "h", valeur) pour la révolution
        self.drag = None
        self.temp = None                        # forme en cours de tracé
        self.poly_pts: list = []
        self.mouse = np.zeros(2)
        self._fill = QPainterPath()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(520, 420)
        self.rebuild()

    # ---------------------------------------------------------- repères
    def to_px(self, p) -> QPointF:
        return QPointF(self.width() / 2 + (p[0] - self.c[0]) * self.k, self.height() / 2 - (p[1] - self.c[1]) * self.k)

    def to_mm(self, q) -> np.ndarray:
        return np.array([(q.x() - self.width() / 2) / self.k + self.c[0], -(q.y() - self.height() / 2) / self.k + self.c[1]])

    def fit(self):
        pts = [np.vstack(c) for c in (self.refs_proj, self.refs_section) if c]
        for s in self.sketch.shapes:
            pts += [q for q in s.outline() if len(q)]
        if pts:
            a = np.vstack(pts)
            lo, hi = a.min(0), a.max(0)
        else:
            lo, hi = np.array([-50.0, -50.0]), np.array([50.0, 50.0])
        size = np.maximum(hi - lo, 1.0)
        self.c = (lo + hi) / 2
        self.k = float(min((self.width() - 60) / size[0], (self.height() - 60) / size[1]))
        self.update()

    # ---------------------------------------------------------- aimantation
    def snap(self, p: np.ndarray) -> np.ndarray:
        best, bd = None, 9.0 / self.k                    # points remarquables à moins de 9 px
        cands = [np.zeros((1, 2))]
        for i, s in enumerate(self.sketch.shapes):
            if self.drag and self.drag[0] == "move" and self.drag[1] == i:
                continue
            if s.kind == "poly" and s.pts:
                cands.append(np.asarray(s.pts))
            elif s.kind != "poly":
                cands.append(np.array([[s.p["x"], s.p["y"]]]))
            for q in s.outline():
                if len(q) <= 64:
                    cands.append(q)
        for q in self.refs_section:
            if len(q) <= 400:
                cands.append(q)
        if self.poly_pts:
            cands.append(np.asarray(self.poly_pts))
        a = np.vstack(cands)
        d = np.linalg.norm(a - p, axis=1)
        i = int(d.argmin())
        if d[i] < bd:
            best = a[i]
        if best is not None:
            return best.copy()
        if self.snap_grid and self.step > 0:
            return np.round(p / self.step) * self.step
        return p

    # ---------------------------------------------------------- géométrie
    def rebuild(self):
        """Recalcule le remplissage de l'esquisse entière (après chaque modification)."""
        path = QPainterPath()
        path.setFillRule(Qt.OddEvenFill)
        try:
            for poly in self.sketch.cross_section().to_polygons():
                poly = np.asarray(poly)
                if len(poly) >= 3:
                    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in poly]))
                    path.closeSubpath()
        except Exception:  # noqa: BLE001
            pass
        self._fill = path
        self.update()

    def set_changed(self):
        self.rebuild()
        self.changed.emit()

    def _shape_at(self, p: np.ndarray) -> int:
        tol = 6.0 / self.k
        for i in range(len(self.sketch.shapes) - 1, -1, -1):
            for q in self.sketch.shapes[i].outline():
                if len(q) < 3:
                    continue
                path = QPainterPath()
                path.addPolygon(QPolygonF([QPointF(*x) for x in q]))
                path.closeSubpath()
                if path.contains(QPointF(*p)):
                    return i
                d = _dist_to_polyline(np.vstack([q, q[:1]]), p)
                if d < tol:
                    return i
        return -1

    def select(self, i: int):
        self.sel = i
        self.update()
        self.selected.emit(i)

    # ---------------------------------------------------------- souris
    def wheelEvent(self, e):
        before = self.to_mm(e.position())
        self.k *= 1.15 ** (e.angleDelta().y() / 120)
        self.k = float(np.clip(self.k, 0.02, 5000))
        after = self.to_mm(e.position())
        self.c += before - after
        self.update()

    def mousePressEvent(self, e):
        self.setFocus()
        p = self.to_mm(e.position())
        if e.button() in (Qt.MiddleButton, Qt.RightButton):
            self.drag = ("pan", e.position(), self.c.copy())
            return
        if e.button() != Qt.LeftButton:
            return
        sp = self.snap(p)
        t = self.tool
        if t == "select":
            if 0 <= self.sel < len(self.sketch.shapes) and self.sketch.shapes[self.sel].kind == "poly":
                pts = np.asarray(self.sketch.shapes[self.sel].pts)
                if len(pts):
                    d = np.linalg.norm(pts - p, axis=1)
                    j = int(d.argmin())
                    if d[j] * self.k < 9:
                        self.drag = ("vertex", self.sel, j)
                        return
            i = self._shape_at(p)
            self.select(i)
            if i >= 0:
                self.drag = ("move", i, sp, sp)
        elif t == "poly":
            if len(self.poly_pts) >= 3 and np.linalg.norm(np.asarray(self.poly_pts[0]) - p) * self.k < 10:
                self.finish_poly()
            else:
                self.poly_pts.append(tuple(sp))
            self.update()
        else:
            self.drag = ("draw", sp)
            self.temp = None

    def mouseDoubleClickEvent(self, e):
        if self.tool == "poly" and len(self.poly_pts) >= 3:
            if len(self.poly_pts) > 3 and np.allclose(self.poly_pts[-1], self.poly_pts[-2]):
                self.poly_pts.pop()
            self.finish_poly()

    def mouseMoveEvent(self, e):
        p = self.to_mm(e.position())
        self.mouse = self.snap(p)
        d = self.drag
        if d is None:
            self.update()
            return
        if d[0] == "pan":
            delta = e.position() - d[1]
            self.c = d[2] - np.array([delta.x(), -delta.y()]) / self.k
        elif d[0] == "move":
            sp = self.snap(p)
            step = sp - d[3]
            if np.any(step):
                self.sketch.shapes[d[1]].move(*step)
                self.drag = ("move", d[1], d[2], sp)
                self.rebuild()
        elif d[0] == "vertex":
            s = self.sketch.shapes[d[1]]
            s.pts[d[2]] = tuple(self.snap(p))
            self.rebuild()
        elif d[0] == "draw":
            self.temp = self._make(d[1], self.snap(p))
        self.update()

    def mouseReleaseEvent(self, e):
        d = self.drag
        self.drag = None
        if d is None:
            return
        if d[0] in ("move", "vertex"):
            self.set_changed()
            self.selected.emit(self.sel)
        elif d[0] == "draw":
            shape = self._make(d[1], self.snap(self.to_mm(e.position())))
            self.temp = None
            if shape is not None:
                self.sketch.shapes.append(shape)
                self.select(len(self.sketch.shapes) - 1)
                self.set_changed()
                self.toolDone.emit()
        self.update()

    def _make(self, a: np.ndarray, b: np.ndarray):
        v = b - a
        L = float(np.linalg.norm(v))
        if L * self.k < 3:
            return None
        ang = float(np.degrees(np.arctan2(v[1], v[0])))
        t, sub = self.tool, self.sub_mode
        if t == "rect":
            c = (a + b) / 2
            return sk.Shape.new("rect", x=c[0], y=c[1], w=abs(v[0]), h=abs(v[1]), sub=sub) \
                if abs(v[0]) > 1e-9 and abs(v[1]) > 1e-9 else None
        if t == "circle":
            return sk.Shape.new("circle", x=a[0], y=a[1], d=2 * L, sub=sub)
        if t == "slot":
            c = (a + b) / 2
            return sk.Shape.new("slot", x=c[0], y=c[1], l=L, d=_last.get("slot_d", max(L / 3, self.step)),
                                a=ang, sub=sub)
        if t == "ngon":
            n = int(_last.get("ngon_n", 6))
            return sk.Shape.new("ngon", x=a[0], y=a[1], n=n, d=2 * L, a=ang - 180 / n, sub=sub)
        return None

    def finish_poly(self):
        if len(self.poly_pts) >= 3:
            self.sketch.shapes.append(sk.Shape.new("poly", pts=self.poly_pts, sub=self.sub_mode))
            self.poly_pts = []
            self.select(len(self.sketch.shapes) - 1)
            self.set_changed()
            self.toolDone.emit()
        self.update()

    def keyPressEvent(self, e):
        k = e.key()
        if self.tool == "poly" and self.poly_pts:
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self.finish_poly()
                return
            if k == Qt.Key_Backspace:
                self.poly_pts.pop()
                self.update()
                return
            if k == Qt.Key_Escape:
                self.poly_pts = []
                self.update()
                return
        if k == Qt.Key_Delete and 0 <= self.sel < len(self.sketch.shapes):
            del self.sketch.shapes[self.sel]
            self.select(-1)
            self.set_changed()
            return
        if k == Qt.Key_Escape:   # Échap ne ferme pas le dialogue depuis la zone de dessin
            self.select(-1)
            return
        super().keyPressEvent(e)

    # ---------------------------------------------------------- dessin
    def _poly_path(self, pts, close=True) -> QPainterPath:
        path = QPainterPath()
        if len(pts) == 0:
            return path
        path.moveTo(self.to_px(pts[0]))
        for q in pts[1:]:
            path.lineTo(self.to_px(q))
        if close:
            path.closeSubpath()
        return path

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#26242E"))
        self._draw_grid(p)
        # références : silhouette de la pièce (projection) et coupe par le plan
        if self.refs_proj:
            path = QPainterPath()
            path.setFillRule(Qt.OddEvenFill)
            for q in self.refs_proj:
                path.addPath(self._poly_path(q))
            p.fillPath(path, QColor(255, 255, 255, 18))
            p.setPen(QPen(QColor(255, 255, 255, 60), 1, Qt.DashLine))
            p.drawPath(path)
        if self.refs_section:
            p.setPen(QPen(QColor("#7FD0FF"), 1.6))
            for q in self.refs_section:
                p.drawPath(self._poly_path(q))
        # esquisse (résultat combiné)
        m = self._world_to_px_transform()
        p.save()
        p.setTransform(m, True)
        p.fillPath(self._fill, QColor(156, 140, 255, 70))
        p.restore()
        for i, s in enumerate(self.sketch.shapes):
            col = SEL_COL if i == self.sel else (SUB_COL if s.sub else ADD_COL)
            pen = QPen(col, 2.4 if i == self.sel else 1.6, Qt.DashLine if s.sub else Qt.SolidLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            for q in s.outline():
                p.drawPath(self._poly_path(q))
            if i == self.sel:
                p.setBrush(QColor(SEL_COL))
                p.setPen(Qt.NoPen)
                pts = s.pts if s.kind == "poly" else [(s.p["x"], s.p["y"])]
                for q in pts:
                    p.drawEllipse(self.to_px(q), 4, 4)
        if self.temp is not None:
            p.setPen(QPen(SEL_COL, 1.6, Qt.DashLine))
            for q in self.temp.outline():
                p.drawPath(self._poly_path(q))
        if self.poly_pts:
            p.setPen(QPen(SEL_COL, 1.8))
            p.drawPath(self._poly_path(list(self.poly_pts) + [tuple(self.mouse)], close=False))
            p.setBrush(QColor(SEL_COL))
            for q in self.poly_pts:
                p.drawEllipse(self.to_px(q), 3.5, 3.5)
        if self.axis_line is not None:
            kind, val = self.axis_line
            p.setPen(QPen(QColor("#4DE1FF"), 1.6, Qt.DashDotLine))
            if kind == "v":
                x = self.to_px((val, 0)).x()
                p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
            else:
                y = self.to_px((0, val)).y()
                p.drawLine(QPointF(0, y), QPointF(self.width(), y))
        # curseur
        q = self.to_px(self.mouse)
        p.setPen(QPen(QColor(255, 255, 255, 140), 1))
        p.drawLine(q + QPointF(-7, 0), q + QPointF(7, 0))
        p.drawLine(q + QPointF(0, -7), q + QPointF(0, 7))
        p.setFont(QFont("Segoe UI", 9))
        p.setPen(QColor("#CCCCCC"))
        txt = f"X {self.mouse[0]:.3f}   Y {self.mouse[1]:.3f} mm"
        if self.drag and self.drag[0] == "draw" and self.temp is not None:
            txt += "   ·   " + self.temp.label()[2:]
        p.drawText(QRectF(8, self.height() - 22, self.width() - 16, 18), Qt.AlignLeft | Qt.AlignVCenter, txt)
        p.end()

    def _world_to_px_transform(self):
        from PySide6.QtGui import QTransform
        return QTransform(self.k, 0, 0, -self.k, self.width() / 2 - self.c[0] * self.k,
                          self.height() / 2 + self.c[1] * self.k)

    def _draw_grid(self, p: QPainter):
        g = self.step if self.step > 0 else 1.0
        while g * self.k < 10:
            g *= 5 if str(g)[0] == "1" else 2
        lo, hi = self.to_mm(QPointF(0, self.height())), self.to_mm(QPointF(self.width(), 0))
        for axis in (0, 1):
            i0, i1 = int(np.floor(lo[axis] / g)), int(np.ceil(hi[axis] / g))
            if i1 - i0 > 600:
                continue
            for i in range(i0, i1 + 1):
                major = i % 5 == 0
                p.setPen(QPen(QColor(255, 255, 255, 30 if major else 12), 1))
                if axis == 0:
                    x = self.to_px((i * g, 0)).x()
                    p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
                else:
                    y = self.to_px((0, i * g)).y()
                    p.drawLine(QPointF(0, y), QPointF(self.width(), y))
        o = self.to_px((0, 0))
        p.setPen(QPen(QColor(230, 90, 90, 170), 1.4))
        p.drawLine(QPointF(0, o.y()), QPointF(self.width(), o.y()))
        p.setPen(QPen(QColor(90, 200, 110, 170), 1.4))
        p.drawLine(QPointF(o.x(), 0), QPointF(o.x(), self.height()))
        p.setPen(QColor(255, 255, 255, 110))
        p.setFont(QFont("Segoe UI", 8))
        p.drawText(QRectF(self.width() - 140, 6, 132, 16), Qt.AlignRight, f"grille {g:g} mm")


def _dist_to_polyline(poly: np.ndarray, p: np.ndarray) -> float:
    a, b = poly[:-1], poly[1:]
    ab = b - a
    t = np.clip(((p - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-30), 0, 1)
    return float(np.linalg.norm(a + t[:, None] * ab - p, axis=1).min())


# ===================================================================== dialogue
class SketchDialog(QDialog):
    """`placement` : dict de MainWindow._placement (plan sur la sélection / le point visé) ou None.
    `preview(solid_or_None, outline3d)` : affiche l'aperçu dans la vue 3D.
    """

    def __init__(self, active, mesh_w, placement, preview, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Esquisse")
        self.resize(1250, 780)
        self.active, self.mesh_w, self.placement, self.preview_cb = active, mesh_w, placement, preview
        self.sketch = _last.get("sketch", sk.Sketch()).copy()
        self.solid = None
        self._loading = False

        root = QHBoxLayout(self)
        split = QSplitter()
        root.addWidget(split)

        # ------------------------------------------------ gauche : outils + dessin
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.tool_btns = QButtonGroup(self)
        for key, label, ico in TOOLS:
            b = QToolButton()
            b.setIcon(icon("sk_" + key))
            b.setToolTip(label)
            b.setText(label)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setCheckable(True)
            b.setProperty("tool", key)
            self.tool_btns.addButton(b)
            bar.addWidget(b)
        self.tool_btns.buttons()[0].setChecked(True)
        self.tool_btns.buttonClicked.connect(lambda b: self._set_tool(b.property("tool")))
        bar.addSpacing(12)
        self.sub_btn = QToolButton()
        self.sub_btn.setText("Retirer (trou)")
        self.sub_btn.setCheckable(True)
        self.sub_btn.setToolTip("Les prochaines formes retirent de la matière (trous, poches dans l'esquisse)")
        bar.addWidget(self.sub_btn)
        bar.addStretch(1)
        self.snap_chk = QCheckBox("Grille")
        self.snap_chk.setChecked(True)
        self.step = _spin(0.001, 1000, _last.get("step", 1.0), 0.5)
        fit = QPushButton("Tout afficher")
        bar.addWidget(self.snap_chk)
        bar.addWidget(self.step)
        bar.addWidget(fit)
        ll.addLayout(bar)
        self.canvas = SketchCanvas(self.sketch)
        ll.addWidget(self.canvas, 1)
        hint = QLabel("Molette : zoom · clic droit glissé : déplacer la vue · Suppr : supprimer la forme · contour : "
                      "clic sur le 1er point, double-clic ou Entrée pour fermer · les points remarquables aimantent")
        hint.setStyleSheet("color: #999;")
        hint.setWordWrap(True)
        ll.addWidget(hint)
        split.addWidget(left)

        # ------------------------------------------------ droite : plan, formes, opération
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(6, 0, 0, 0)

        g = QGroupBox("Plan de l'esquisse")
        f = QFormLayout(g)
        self.plane_cb = QComboBox()
        self.plane_cb.addItems(list(sk.PRESETS))
        if placement is not None:
            self.plane_cb.addItem("Sur " + placement["text"])
        self.offset = _spin(-1e5, 1e5, 0.0, 1.0)
        self.ref_chk = QCheckBox("Afficher la coupe / la silhouette de l'objet actif")
        self.ref_chk.setChecked(True)
        f.addRow("Plan", self.plane_cb)
        f.addRow("Décalage", self.offset)
        f.addRow(self.ref_chk)
        rl.addWidget(g)

        g = QGroupBox("Formes (appliquées dans l'ordre)")
        v = QVBoxLayout(g)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setMaximumHeight(130)
        v.addWidget(self.list)
        h = QHBoxLayout()
        for text, slot in (("+/− (ajouter / retirer)", self._toggle_sub), ("Monter", lambda: self._move(-1)),
                           ("Descendre", lambda: self._move(1)), ("Supprimer", self._delete),
                           ("Tout effacer", self._clear)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            h.addWidget(b)
        v.addLayout(h)
        self.props = QWidget()
        self.props_lay = QFormLayout(self.props)
        self.props_lay.setContentsMargins(0, 4, 0, 0)
        v.addWidget(self.props)
        self.pts_table = QTableWidget(0, 2)
        self.pts_table.setHorizontalHeaderLabels(["X (mm)", "Y (mm)"])
        self.pts_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.pts_table.setMaximumHeight(150)
        self.pts_table.itemChanged.connect(self._pts_edited)
        v.addWidget(self.pts_table)
        rl.addWidget(g)

        g = QGroupBox("Volume")
        v = QVBoxLayout(g)
        h = QHBoxLayout()
        self.r_ext, self.r_rev = QRadioButton("Extrusion"), QRadioButton("Révolution")
        h.addWidget(self.r_ext)
        h.addWidget(self.r_rev)
        v.addLayout(h)
        self.stack = QStackedWidget()
        w1 = QWidget()
        f1 = QFormLayout(w1)
        f1.setContentsMargins(0, 0, 0, 0)
        self.dist = _spin(0.001, 1e5, _last.get("dist", 10.0), 1.0)
        self.direction = QComboBox()
        self.direction.addItems(sk.EXTRUDE_DIRS)
        self.start = _spin(-1e5, 1e5, 0.0, 1.0)
        self.start.setToolTip("Départ de l'extrusion, décalé le long de la normale du plan")
        self.taper = _spin(-60, 60, 0.0, 1.0, " °", 2)
        self.taper.setToolTip("Dépouille : angle des parois (positif = le haut rétrécit)")
        f1.addRow("Distance", self.dist)
        f1.addRow("Sens", self.direction)
        f1.addRow("Départ", self.start)
        f1.addRow("Dépouille", self.taper)
        w2 = QWidget()
        f2 = QFormLayout(w2)
        f2.setContentsMargins(0, 0, 0, 0)
        self.rev_axis = QComboBox()
        self.rev_axis.addItems(sk.REV_AXES)
        self.rev_pos = _spin(-1e5, 1e5, 0.0, 1.0)
        self.rev_angle = _spin(0.1, 360, 360, 15, " °", 2)
        f2.addRow("Axe", self.rev_axis)
        f2.addRow("Valeur", self.rev_pos)
        f2.addRow("Angle", self.rev_angle)
        self.stack.addWidget(w1)
        self.stack.addWidget(w2)
        v.addWidget(self.stack)
        f3 = QFormLayout()
        self.result = QComboBox()
        self.result.addItems(RESULTS if active is not None else RESULTS[:1])
        self.new_obj = QCheckBox("Créer un nouvel objet (garder l'original)")
        f3.addRow("Résultat", self.result)
        f3.addRow(self.new_obj)
        v.addLayout(f3)
        self.live = QCheckBox("Aperçu dans la vue 3D")
        self.live.setChecked(True)
        v.addWidget(self.live)
        self.info = QLabel()
        self.info.setStyleSheet("color: #8fb3ff;")
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        rl.addWidget(g)
        rl.addStretch(1)
        h = QHBoxLayout()
        h.addStretch(1)
        self.ok = QPushButton("Appliquer")
        self.ok.setDefault(False)
        self.ok.setAutoDefault(False)
        close = QPushButton("Fermer")
        close.setAutoDefault(False)
        self.ok.clicked.connect(self._accept)
        close.clicked.connect(self.reject)
        h.addWidget(self.ok)
        h.addWidget(close)
        rl.addLayout(h)
        split.addWidget(right)
        split.setSizes([820, 430])

        # ------------------------------------------------ état initial + signaux
        self._timer = QTimer(self, singleShot=True, interval=250)
        self._timer.timeout.connect(self._update_preview)
        self._restore()
        self.plane_cb.currentIndexChanged.connect(self._plane_changed)
        self.offset.valueChanged.connect(self._plane_changed)
        self.ref_chk.toggled.connect(self._plane_changed)
        self.r_ext.toggled.connect(self._op_changed)
        for w in (self.dist, self.start, self.taper, self.rev_pos, self.rev_angle):
            w.valueChanged.connect(self._op_changed)
        for w in (self.direction, self.rev_axis, self.result):
            w.currentIndexChanged.connect(self._op_changed)
        self.live.toggled.connect(self._op_changed)
        self.snap_chk.toggled.connect(self._snap_changed)
        self.step.valueChanged.connect(self._snap_changed)
        self.sub_btn.toggled.connect(lambda on: setattr(self.canvas, "sub_mode", on))
        fit.clicked.connect(self.canvas.fit)
        self.canvas.changed.connect(self._shapes_changed)
        self.canvas.selected.connect(self._canvas_selected)
        self.canvas.toolDone.connect(lambda: None)
        self.list.currentRowChanged.connect(self._list_selected)
        self._snap_changed()
        self._plane_changed()
        self._refresh_list()
        self._op_changed()
        QTimer.singleShot(0, self.canvas.fit)

    # ---------------------------------------------------------- état
    def _restore(self):
        d = _last
        self.plane_cb.setCurrentIndex(min(d.get("plane", 0), self.plane_cb.count() - 1))
        self.offset.setValue(d.get("offset", 0.0))
        (self.r_rev if d.get("op") == "rev" else self.r_ext).setChecked(True)
        self.stack.setCurrentIndex(1 if d.get("op") == "rev" else 0)
        self.direction.setCurrentIndex(d.get("direction", 0))
        self.start.setValue(d.get("start", 0.0))
        self.taper.setValue(d.get("taper", 0.0))
        self.rev_axis.setCurrentIndex(d.get("rev_axis", 0))
        self.rev_pos.setValue(d.get("rev_pos", 0.0))
        self.rev_angle.setValue(d.get("rev_angle", 360.0))
        self.result.setCurrentIndex(min(d.get("result", 0), self.result.count() - 1))
        self.new_obj.setChecked(d.get("new_obj", False))

    def _save(self):
        _last.update(sketch=self.sketch.copy(), plane=self.plane_cb.currentIndex(), offset=self.offset.value(),
                     op="rev" if self.r_rev.isChecked() else "ext", dist=self.dist.value(),
                     direction=self.direction.currentIndex(), start=self.start.value(), taper=self.taper.value(),
                     rev_axis=self.rev_axis.currentIndex(), rev_pos=self.rev_pos.value(),
                     rev_angle=self.rev_angle.value(), result=self.result.currentIndex(),
                     new_obj=self.new_obj.isChecked(), step=self.step.value())

    def plane(self) -> sk.Plane:
        i = self.plane_cb.currentIndex()
        if i < len(sk.PRESETS):
            return sk.preset_plane(self.plane_cb.currentText(), self.offset.value())
        pl = self.placement
        n = np.asarray(pl["normal"], float)
        return sk.Plane.make(np.asarray(pl["center"]) + n / np.linalg.norm(n) * self.offset.value(), n, pl["up"])

    # ---------------------------------------------------------- réactions
    def _set_tool(self, key):
        self.canvas.tool = key
        self.canvas.poly_pts = []
        self.canvas.setCursor(Qt.ArrowCursor if key == "select" else Qt.CrossCursor)
        self.canvas.setFocus()
        self.canvas.update()

    def _snap_changed(self, *_):
        self.canvas.snap_grid = self.snap_chk.isChecked()
        self.canvas.step = self.step.value()
        self.canvas.update()

    def _plane_changed(self, *_):
        self.canvas.refs_section, self.canvas.refs_proj = [], []
        if self.ref_chk.isChecked() and self.mesh_w is not None:
            pl = self.plane()
            self.canvas.refs_section = sk.section_on_plane(self.mesh_w, pl)
            self.canvas.refs_proj = sk.projection_on_plane(self.mesh_w, pl)
        self.canvas.update()
        self._op_changed()

    def _op_changed(self, *_):
        rev = self.r_rev.isChecked()
        self.stack.setCurrentIndex(1 if rev else 0)
        self.canvas.axis_line = (("v" if self.rev_axis.currentIndex() == 0 else "h"), self.rev_pos.value()) \
            if rev else None
        self.new_obj.setEnabled(self.result.currentIndex() > 0)
        self.canvas.update()
        self._timer.start()

    def _shapes_changed(self):
        self._refresh_list()
        self._timer.start()

    def _refresh_list(self):
        self._loading = True
        self.list.clear()
        for s in self.sketch.shapes:
            self.list.addItem(s.label())
        if 0 <= self.canvas.sel < self.list.count():
            self.list.setCurrentRow(self.canvas.sel)
        self._loading = False
        self._fill_props()

    def _canvas_selected(self, i):
        self._loading = True
        self.list.setCurrentRow(i)
        self._loading = False
        self._fill_props()

    def _list_selected(self, i):
        if self._loading:
            return
        self.canvas.select(i)

    def _fill_props(self):
        while self.props_lay.rowCount():
            self.props_lay.removeRow(0)
        i = self.canvas.sel
        self.pts_table.setVisible(False)
        if not 0 <= i < len(self.sketch.shapes):
            return
        s = self.sketch.shapes[i]
        for key, label, _d, unit in sk.KINDS[s.kind][1]:
            if key == "n":
                w = QSpinBox()
                w.setRange(3, 128)
                w.setValue(int(s.p[key]))
            else:
                lo = 0.0 if key in ("w", "h", "d", "l", "r") else -1e5
                w = _spin(lo, 1e5, float(s.p[key]), 1.0 if unit == "mm" else 15.0, " " + unit if unit else "")
            w.valueChanged.connect(lambda val, k=key: self._prop_edited(k, val))
            self.props_lay.addRow(label, w)
        if s.kind == "poly":
            self.pts_table.setVisible(True)
            self._loading = True
            self.pts_table.setRowCount(len(s.pts))
            for r, (x, y) in enumerate(s.pts):
                self.pts_table.setItem(r, 0, QTableWidgetItem(f"{x:g}"))
                self.pts_table.setItem(r, 1, QTableWidgetItem(f"{y:g}"))
            self._loading = False

    def _prop_edited(self, key, val):
        i = self.canvas.sel
        if 0 <= i < len(self.sketch.shapes):
            self.sketch.shapes[i].p[key] = val
            if key == "d" and self.sketch.shapes[i].kind == "slot":
                _last["slot_d"] = val
            if key == "n":
                _last["ngon_n"] = val
            self.canvas.rebuild()
            self.list.item(i).setText(self.sketch.shapes[i].label())
            self._timer.start()

    def _pts_edited(self, item):
        if self._loading:
            return
        i = self.canvas.sel
        if not 0 <= i < len(self.sketch.shapes):
            return
        s = self.sketch.shapes[i]
        try:
            val = float(item.text().replace(",", "."))
        except ValueError:
            return
        x, y = s.pts[item.row()]
        s.pts[item.row()] = (val, y) if item.column() == 0 else (x, val)
        self.canvas.rebuild()
        self._timer.start()

    def _toggle_sub(self):
        i = self.canvas.sel
        if 0 <= i < len(self.sketch.shapes):
            self.sketch.shapes[i].sub = not self.sketch.shapes[i].sub
            self.canvas.set_changed()

    def _move(self, d):
        i = self.canvas.sel
        j = i + d
        if 0 <= i < len(self.sketch.shapes) and 0 <= j < len(self.sketch.shapes):
            sh = self.sketch.shapes
            sh[i], sh[j] = sh[j], sh[i]
            self.canvas.sel = j
            self.canvas.set_changed()

    def _delete(self):
        i = self.canvas.sel
        if 0 <= i < len(self.sketch.shapes):
            del self.sketch.shapes[i]
            self.canvas.select(-1)
            self.canvas.set_changed()

    def _clear(self):
        self.sketch.shapes.clear()
        self.canvas.select(-1)
        self.canvas.set_changed()

    # ---------------------------------------------------------- calcul
    def build_solid(self):
        pl = self.plane()
        if self.r_rev.isChecked():
            return sk.revolve(self.sketch, pl, self.rev_axis.currentText(), self.rev_pos.value(),
                              self.rev_angle.value())
        return sk.extrude(self.sketch, pl, self.dist.value(), self.direction.currentText(), self.start.value(),
                          self.taper.value())

    def _update_preview(self):
        self.solid = None
        if not self.sketch.shapes:
            self.info.setText("Dessinez une forme (outils au-dessus de la zone de dessin).")
            self.preview_cb(None, [])
            return
        try:
            self.solid = self.build_solid()
            vol = self.solid.volume()
            self.info.setText(f"Volume du solide : {vol:,.1f} mm³ · aire de l'esquisse "
                              f"{self.sketch.cross_section().area():,.1f} mm²".replace(",", " "))
        except Exception as exc:  # noqa: BLE001
            self.info.setText(f"⚠ {exc}")
        pl = self.plane()
        outline = [pl.to_world(q) for q in self.sketch.cross_section().to_polygons() if len(q) >= 2]
        self.preview_cb(self.solid if self.live.isChecked() else None, outline)

    def _accept(self):
        self._timer.stop()
        self._update_preview()
        if self.solid is None:
            return
        self._save()
        self.accept()

    def reject(self):
        self._save()
        super().reject()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):   # Entrée sert à fermer un contour, pas le dialogue
            return
        super().keyPressEvent(e)

