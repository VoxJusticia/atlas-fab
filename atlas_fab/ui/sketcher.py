"""Éditeur d'esquisse intégré (atelier CAO) : remplace la vue 3D pendant l'édition d'une esquisse.

Outils de tracé : ligne / polyligne, rectangle, cercle, arc (centre), arc 3 points, oblong, polygone régulier,
point, congé 2D. Contraintes : coïncident, horizontal, vertical, parallèle, perpendiculaire, égal, tangent,
point sur objet, milieu, concentrique, symétrique, fixe. Cotes : distance, horizontale, verticale, longueur,
rayon, diamètre, angle (double-clic sur une cote pour la modifier). Construction : géométrie de référence
exclue des profils.

Souris : clic gauche = outil actif (sélection, tracé) · molette = zoom au curseur · clic milieu / droit glissé =
déplacer la vue · clic droit (sans glisser) = terminer le tracé en cours.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QScrollArea, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from ..core.cad import DIM_CONS, GEOM_CONS, GLYPH, SketchModel
from .icons import icon

BG = QColor("#1e1f24")
GRID_MINOR, GRID_MAJOR = QColor("#2a2c33"), QColor("#363944")
COL_ENT, COL_CONSTR, COL_SEL, COL_HOVER = QColor("#e8e8ee"), QColor("#5aa9ff"), QColor("#ff9f2e"), QColor("#ffd36a")
COL_FULL = QColor("#7CF29A")
COL_DIM, COL_REF = QColor("#ffcf5a"), QColor("#6c6f7a")

DRAW_TOOLS = [("select", "Sélection", "sk_select", "S"), ("line", "Ligne / polyligne", "sk_poly", "L"),
              ("rect", "Rectangle", "sk_rect", "R"), ("circle", "Cercle", "sk_circle", "C"),
              ("arc", "Arc (centre, début, fin)", "sk_arc", "A"), ("arc3", "Arc 3 points", "sk_arc3", "Shift+A"),
              ("slot", "Oblong", "sk_slot", "O"), ("polygon", "Polygone régulier", "sk_ngon", "P"),
              ("point", "Point", "sk_point", "."), ("spline", "Spline (courbe libre)", "sk_spline", "Shift+S"),
              ("ellipse", "Ellipse", "sk_ellipse", "E"), ("text", "Texte", "sk_text", "T")]
EDIT_TOOLS = [("fillet", "Congé 2D (coin)", "fillet", "F"), ("chamfer", "Chanfrein 2D (coin)", "sk_chamfer", "Shift+F"),
              ("trim", "Ajuster (couper un morceau)", "sk_trim", "X"),
              ("extend", "Prolonger une ligne", "sk_extend", "Shift+X")]
CLICK_TOOLS = ("fillet", "chamfer", "trim", "extend")
STEPS = {"line": 1, "rect": 2, "circle": 2, "arc": 3, "arc3": 3, "slot": 3, "polygon": 2, "point": 1,
         "ellipse": 3, "text": 1}
COL_REFGEO = QColor("#c58cff")


class SketchCanvas(QWidget):
    changed = Signal()                 # modification validée (pile d'annulation)
    selectionChanged = Signal()
    status = Signal(str)

    def __init__(self, model: SketchModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(200, 200)
        self.scale = 8.0                       # px / mm
        self.center = np.zeros(2)              # mm au centre de la vue
        self.tool = "select"
        self.construction = False
        self.snap_grid = True
        self.grid_step = 1.0
        self.poly_sides = 6
        self.refs: list[np.ndarray] = []       # contours de référence (section de la pièce…)
        self.ref_points = np.zeros((0, 2))
        self.sel_pts: set = set()
        self.sel_ents: set = set()
        self.sel_cons: set = set()
        self.hover = None                      # ("pt", id) | ("ent", id) | ("dim", id)
        self.temp: list = []                   # clics du tracé en cours : (xy, point_id | None)
        self.chain_start = None
        self.mouse = np.zeros(2)
        self.mouse_snap = (np.zeros(2), None, "")
        self._press = None
        self._drag = None
        self._pan = None
        self._dim_rects: dict = {}
        self.dof = -1
        self.fully = False

    # ------------------------------------------------------------ repères
    def to_screen(self, p) -> QPointF:
        p = np.asarray(p, float)
        return QPointF(self.width() / 2 + (p[0] - self.center[0]) * self.scale,
                       self.height() / 2 - (p[1] - self.center[1]) * self.scale)

    def to_model(self, q) -> np.ndarray:
        return np.array([(q.x() - self.width() / 2) / self.scale + self.center[0],
                         -(q.y() - self.height() / 2) / self.scale + self.center[1]])

    def fit(self):
        m = self.model
        boxes = [np.vstack([m.polyline(e) for e in m.ents])] if m.ents else []
        boxes += self.refs
        if not boxes:
            self.center = np.zeros(2)
            self.scale = 8.0
        else:
            q = np.vstack(boxes)
            lo, hi = q.min(0), q.max(0)
            self.center = (lo + hi) / 2
            span = max(hi[0] - lo[0], (hi[1] - lo[1]) * self.width() / max(self.height(), 1), 1.0)
            self.scale = 0.8 * self.width() / span
        self.update()

    # ------------------------------------------------------------ accrochage
    def _grid(self):
        """Pas de grille adapté au zoom (1-2-5 × 10^n), au moins ~12 px."""
        target = 12 / self.scale
        e = 10 ** np.floor(np.log10(target))
        for k in (1, 2, 5, 10):
            if k * e >= target:
                return k * e
        return 10 * e

    def snap(self, q):
        """(point modèle, id du point existant ou None, type d'accroche)."""
        p = self.to_model(q)
        best, bid, bd = None, None, 9.0 / self.scale
        for pid, xy in self.model.pts.items():
            d = np.linalg.norm(xy - p)
            if d < bd:
                best, bid, bd = xy.copy(), pid, d
        if best is not None:
            return best, bid, "point"
        if len(self.ref_points):
            d = np.linalg.norm(self.ref_points - p, axis=1)
            i = int(np.argmin(d))
            if d[i] < 9.0 / self.scale:
                return self.ref_points[i].copy(), None, "référence"
        if self.snap_grid:
            g = self.grid_step if self.grid_step > 0 else self._grid()
            return np.round(p / g) * g, None, "grille"
        return p, None, ""

    # ------------------------------------------------------------ hit test
    def hit(self, q):
        p = self.to_model(q)
        for cid, r in self._dim_rects.items():
            if r.contains(q):
                return ("dim", cid)
        tol = 8.0 / self.scale
        best, bd = None, tol
        for pid, xy in self.model.pts.items():
            d = np.linalg.norm(xy - p)
            if d < bd:
                best, bd = ("pt", pid), d
        if best:
            return best
        bd = 6.0 / self.scale
        for e in self.model.ents:
            for pl in self.model.polylines(e):
                if len(pl) < 2:
                    continue
                a, b = pl[:-1], pl[1:]
                ab = b - a
                t = np.clip(((p - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-30), 0, 1)
                d = np.linalg.norm(a + t[:, None] * ab - p, axis=1).min()
                if d < bd:
                    best, bd = ("ent", e["id"]), d
        return best

    # ------------------------------------------------------------ dessin
    def paintEvent(self, _ev):
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.fillRect(self.rect(), BG)
        self._paint_grid(qp)
        m = self.model
        # références
        pen = QPen(COL_REF, 1.2, Qt.DashLine)
        qp.setPen(pen)
        for poly in self.refs:
            path = QPainterPath(self.to_screen(poly[0]))
            for p in poly[1:]:
                path.lineTo(self.to_screen(p))
            path.closeSubpath()
            qp.drawPath(path)
        # entités
        for e in m.ents:
            sel = e["id"] in self.sel_ents
            hov = self.hover == ("ent", e["id"])
            col = COL_SEL if sel else COL_HOVER if hov else COL_REFGEO if e.get("ref") else \
                COL_CONSTR if e["construction"] else COL_FULL if self.fully else COL_ENT
            pen = QPen(col, 2.4 if (sel or hov) else 1.8)
            if e["construction"] and not e.get("ref"):
                pen.setStyle(Qt.DashLine)
            qp.setPen(pen)
            if e["type"] == "point":
                continue
            for pl in m.polylines(e):
                path = QPainterPath(self.to_screen(pl[0]))
                for p in pl[1:]:
                    path.lineTo(self.to_screen(p))
                qp.drawPath(path)
        # points
        for pid, xy in m.pts.items():
            s = self.to_screen(xy)
            sel = pid in self.sel_pts
            hov = self.hover == ("pt", pid)
            col = COL_SEL if sel else COL_HOVER if hov else (COL_FULL if self.fully else QColor("#c9c9d4"))
            qp.setPen(QPen(col, 1))
            qp.setBrush(col)
            r = 4.5 if (sel or hov) else 3.0
            qp.drawRect(QRectF(s.x() - r, s.y() - r, 2 * r, 2 * r))
        qp.setBrush(Qt.NoBrush)
        # extrémités libres : le contour n'est pas fermé à cet endroit (même si ça a l'air de toucher)
        ends = [m.pts[p] for p in getattr(self, "open_ends", []) if p in m.pts]
        if ends:
            qp.setPen(QPen(QColor("#ff4d4d"), 2.2))
            for xy in ends:
                qp.drawEllipse(self.to_screen(xy), 9, 9)
            qp.setPen(QColor("#ff4d4d"))
            qp.setFont(QFont("Segoe UI", 8, QFont.Bold))
            for xy in ends:
                s = self.to_screen(xy)
                qp.drawText(QPointF(s.x() + 11, s.y() - 9), "ouvert")
        self._paint_constraints(qp)
        self._paint_preview(qp)
        # accroche
        sp, sid, kind = self.mouse_snap
        if self.tool != "select" and kind in ("point", "référence"):
            s = self.to_screen(sp)
            qp.setPen(QPen(QColor("#ff5ad6"), 2))
            qp.drawEllipse(s, 7, 7)
        # repère
        qp.setPen(QColor("#9aa0b0"))
        qp.setFont(QFont("Segoe UI", 9))
        mp = self.mouse
        qp.drawText(10, self.height() - 10, f"x = {mp[0]:.3f}   y = {mp[1]:.3f} mm   ·   grille "
                                             f"{(self.grid_step if self.grid_step > 0 else self._grid()):g} mm")

    def _paint_grid(self, qp):
        g = self._grid()
        lo = self.to_model(QPointF(0, self.height()))
        hi = self.to_model(QPointF(self.width(), 0))
        for axis in (0, 1):
            k0, k1 = int(np.floor(lo[axis] / g)), int(np.ceil(hi[axis] / g))
            if k1 - k0 > 400:
                continue
            for k in range(k0, k1 + 1):
                v = k * g
                major = k % 5 == 0
                qp.setPen(QPen(GRID_MAJOR if major else GRID_MINOR, 1))
                if axis == 0:
                    x = self.to_screen((v, 0)).x()
                    qp.drawLine(QPointF(x, 0), QPointF(x, self.height()))
                else:
                    y = self.to_screen((0, v)).y()
                    qp.drawLine(QPointF(0, y), QPointF(self.width(), y))
        o = self.to_screen((0, 0))
        qp.setPen(QPen(QColor("#d05050"), 1.4))
        qp.drawLine(QPointF(0, o.y()), QPointF(self.width(), o.y()))
        qp.setPen(QPen(QColor("#50b060"), 1.4))
        qp.drawLine(QPointF(o.x(), 0), QPointF(o.x(), self.height()))

    def _ent_mid(self, e):
        pl = self.model.polyline(e)
        return pl[len(pl) // 2] if e["type"] != "line" else pl.mean(0)

    def _paint_constraints(self, qp):
        m = self.model
        self._dim_rects = {}
        qp.setFont(QFont("Segoe UI", 9, QFont.Bold))
        offsets: dict = {}
        for c in m.cons:
            sel = c["id"] in self.sel_cons
            t = c["type"]
            if t in GEOM_CONS:
                # glyphe près de la 1re référence
                ref = c["refs"][0]
                e = m.ent(ref)
                base = self._ent_mid(e) if e is not None else m.pts.get(ref)
                if base is None:
                    continue
                k = offsets.get(ref, 0)
                offsets[ref] = k + 1
                s = self.to_screen(base)
                r = QRectF(s.x() + 8 + 14 * k, s.y() - 20, 14, 14)
                qp.setPen(Qt.NoPen)
                qp.setBrush(QColor("#ff9f2e") if sel else QColor("#2f6fd0"))
                qp.drawRoundedRect(r, 3, 3)
                qp.setPen(QColor("white"))
                qp.drawText(r, Qt.AlignCenter, GLYPH.get(t, "?"))
                qp.setBrush(Qt.NoBrush)
                self._dim_rects[c["id"]] = r
            else:
                pos, text = self._dim_anchor(c)
                if pos is None:
                    continue
                s = self.to_screen(pos)
                fm = qp.fontMetrics()
                w = fm.horizontalAdvance(text) + 10
                r = QRectF(s.x() - w / 2, s.y() - 9, w, 18)
                qp.setPen(QPen(COL_SEL if sel else COL_DIM, 1))
                qp.setBrush(QColor(30, 31, 36, 220))
                qp.drawRoundedRect(r, 3, 3)
                qp.drawText(r, Qt.AlignCenter, text)
                qp.setBrush(Qt.NoBrush)
                self._dim_rects[c["id"]] = r

    def _dim_anchor(self, c):
        m = self.model
        t, r, v = c["type"], c["refs"], c.get("value")
        off = 16 / self.scale
        try:
            if t == "length" or (t in ("hdistance", "vdistance", "distance") and len(r) == 1):
                e = m.ent(r[0])
                a, b = m.pts[e["p1"]], m.pts[e["p2"]]
            elif t in ("radius", "diameter"):
                e = m.ent(r[0])
                cc = m.pts[e["c"]]
                ang = np.radians(45) if e["type"] == "circle" else m.arc_angles(e)[0] + m.arc_angles(e)[1] / 2
                rad = m.radius(e)
                pos = cc + (rad + off) * np.array([np.cos(ang), np.sin(ang)])
                return pos, (f"R{v:g}" if t == "radius" else f"Ø{v:g}") + (f" = {c['expr']}" if c.get("expr") else "")
            elif t == "angle":
                e = m.ent(r[0])
                return (m.pts[e["p1"]] + m.pts[e["p2"]]) / 2 + off, f"{v:g}°" + (f" = {c['expr']}" if c.get("expr") else "")
            elif t == "cdistance":
                a, b = m.pts[m.ent(r[0])["c"]], m.pts[m.ent(r[1])["c"]]
            elif t == "ldistance":
                e1, e2 = m.ent(r[0]), m.ent(r[1])
                p1, p2 = m.pts[e1["p1"]], m.pts[e1["p2"]]
                b = (m.pts[e2["p1"]] + m.pts[e2["p2"]]) / 2
                d = p2 - p1
                a = p1 + d * ((b - p1) @ d) / max(d @ d, 1e-12)
            elif t in ("distance", "pdistance") and m.ent(r[1]) is not None:
                e = m.ent(r[1])
                a = m.pts[r[0]]
                p1, p2 = m.pts[e["p1"]], m.pts[e["p2"]]
                d = p2 - p1
                b = p1 + d * ((a - p1) @ d) / max(d @ d, 1e-12)
            else:
                a, b = m.pts[r[0]], m.pts[r[1]]
        except (KeyError, TypeError, AttributeError):
            return None, ""
        d = b - a
        n = np.array([-d[1], d[0]]) / max(np.linalg.norm(d), 1e-12)
        sym = {"hdistance": "↔ ", "vdistance": "↕ ", "pdistance": "⊥ ", "ldistance": "∥ ", "cdistance": "◎ "}.get(t, "")
        lab = f"{sym}{v:g}" + (f" = {c['expr']}" if c.get("expr") else "")
        return (a + b) / 2 + n * off, lab

    def _paint_preview(self, qp):
        if self.tool in ("select",) + CLICK_TOOLS or not self.temp:
            return
        pts = [t[0] for t in self.temp] + [self.mouse_snap[0]]
        qp.setPen(QPen(COL_CONSTR if self.construction else QColor("#9fe0ff"), 1.6, Qt.DashLine))
        tool = self.tool
        for poly in self._shape_preview(tool, pts):
            if len(poly) < 2:
                continue
            path = QPainterPath(self.to_screen(poly[0]))
            for p in poly[1:]:
                path.lineTo(self.to_screen(p))
            qp.drawPath(path)
        if tool == "line" and len(pts) >= 2:
            a, b = pts[-2], pts[-1]
            qp.setPen(QColor("#9fe0ff"))
            s = self.to_screen((a + b) / 2)
            ang = np.degrees(np.arctan2(b[1] - a[1], b[0] - a[0]))
            qp.drawText(s + QPointF(8, -8), f"{np.linalg.norm(b - a):.2f} mm · {ang:.1f}°")

    @staticmethod
    def _circle(c, r, a0=0.0, sweep=2 * np.pi, n=96):
        t = a0 + np.linspace(0, sweep, n)
        return np.asarray(c) + r * np.column_stack([np.cos(t), np.sin(t)])

    def _shape_preview(self, tool, pts):
        if tool == "line":
            return [np.array(pts[-2:])]
        if tool == "rect" and len(pts) >= 2:
            a, b = pts[0], pts[1]
            return [np.array([a, (b[0], a[1]), b, (a[0], b[1]), a])]
        if tool == "circle" and len(pts) >= 2:
            return [self._circle(pts[0], np.linalg.norm(pts[1] - pts[0]))]
        if tool == "arc" and len(pts) >= 2:
            c, p1 = pts[0], pts[1]
            r = np.linalg.norm(p1 - c)
            if len(pts) == 2:
                return [np.array([c, p1])]
            a0 = np.arctan2(*(p1 - c)[::-1])
            a1 = np.arctan2(*(pts[2] - c)[::-1])
            return [self._circle(c, r, a0, (a1 - a0) % (2 * np.pi))]
        if tool == "arc3" and len(pts) >= 2:
            if len(pts) == 2:
                return [np.array(pts[:2])]
            arc = _arc3(pts[0], pts[1], pts[2])
            if arc is None:
                return [np.array(pts)]
            c, r, a0, sw = arc
            return [self._circle(c, r, a0, sw)]
        if tool == "slot" and len(pts) >= 2:
            if len(pts) == 2:
                return [np.array(pts[:2])]
            return [_slot_outline(pts[0], pts[1], _dist_line(pts[2], pts[0], pts[1]))]
        if tool == "spline":
            if len(pts) >= 3:
                try:
                    from ..core.cadsolid import spline2d
                    return [spline2d(np.array(pts), 120)[1]]
                except Exception:  # noqa: BLE001
                    return [np.array(pts)]
            return [np.array(pts)]
        if tool == "ellipse" and len(pts) >= 2:
            c, q = pts[0], pts[1]
            a = np.linalg.norm(q - c)
            if len(pts) == 2:
                return [self._circle(c, a)]
            b = max(_dist_line(pts[2], c, q), 1e-6)
            d = (q - c) / max(a, 1e-12)
            n = np.array([-d[1], d[0]])
            t = np.linspace(0, 2 * np.pi, 97)
            return [c + np.outer(a * np.cos(t), d) + np.outer(b * np.sin(t), n)]
        if tool == "polygon" and len(pts) >= 2:
            c, v = pts[0], pts[1]
            r = np.linalg.norm(v - c)
            a0 = np.arctan2(*(v - c)[::-1])
            n = self.poly_sides
            return [self._circle(c, r, a0, 2 * np.pi, n + 1)]
        return []

    # ------------------------------------------------------------ souris
    def wheelEvent(self, ev):
        q = ev.position()
        before = self.to_model(q)
        f = 1.15 ** (ev.angleDelta().y() / 120)
        self.scale = float(np.clip(self.scale * f, 1e-3, 1e5))
        after = self.to_model(q)
        self.center += before - after
        self.update()

    def mousePressEvent(self, ev):
        self.setFocus()
        q = ev.position()
        if ev.button() in (Qt.MiddleButton, Qt.RightButton):
            self._pan = (q, self.center.copy(), ev.button(), False)
            return
        if ev.button() != Qt.LeftButton:
            return
        self._press = q
        if self.tool == "select":
            h = self.hit(q)
            shift = bool(ev.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier))
            if h and h[0] in ("pt", "ent"):
                key = self.sel_pts if h[0] == "pt" else self.sel_ents
                if not shift and h[1] not in key:
                    self.clear_selection(emit=False)
                key.add(h[1])
                self.selectionChanged.emit()
                self._start_drag(h, q)
            elif h and h[0] == "dim":
                if not shift:
                    self.clear_selection(emit=False)
                self.sel_cons.add(h[1])
                self.selectionChanged.emit()
            else:
                if not shift:
                    self.clear_selection()
                self._drag = dict(kind="box", start=q, end=q)
            self.update()
        elif self.tool in ("fillet", "chamfer"):
            h = self.hit(q)
            if h and h[0] == "pt":
                (self.parent_editor().fillet_at if self.tool == "fillet" else self.parent_editor().chamfer_at)(h[1])
        elif self.tool in ("trim", "extend"):
            h = self.hit(q)
            if h and h[0] == "ent":
                self.parent_editor().trim_extend(self.tool, h[1], self.to_model(q))
        else:
            self.mouse = self.to_model(q)
            self.mouse_snap = self.snap(q)
            self._tool_click()

    def mouseDoubleClickEvent(self, ev):
        h = self.hit(ev.position())
        if h and h[0] == "dim":
            self.parent_editor().edit_dimension(h[1])
        elif h and h[0] == "ent":
            e = self.model.ent(h[1])
            if e is not None and e["type"] == "text":
                self.parent_editor().edit_text(e)

    def mouseMoveEvent(self, ev):
        q = ev.position()
        self.mouse = self.to_model(q)
        if self._pan is not None:
            q0, c0, b, moved = self._pan
            d = q - q0
            if abs(d.x()) + abs(d.y()) > 3:
                self._pan = (q0, c0, b, True)
            self.center = c0 - np.array([d.x(), -d.y()]) / self.scale
            self.update()
            return
        self.mouse_snap = self.snap(q) if self.tool != "select" else (self.mouse, None, "")
        if self._drag is not None:
            self._drag_move(q)
        else:
            h = self.hit(q)
            if h != self.hover:
                self.hover = h
        self.update()

    def mouseReleaseEvent(self, ev):
        if self._pan is not None and ev.button() in (Qt.MiddleButton, Qt.RightButton):
            moved = self._pan[3]
            b = self._pan[2]
            self._pan = None
            if not moved and b == Qt.RightButton:
                self.finish_tool()
            return
        if self._drag is not None:
            d = self._drag
            self._drag = None
            if d["kind"] == "box":
                self._box_select(d["start"], d["end"])
            elif d.get("moved"):
                self.parent_editor().after_edit(solve=True)
            self.update()

    def keyPressEvent(self, ev):
        k = ev.key()
        if k == Qt.Key_Escape:
            if self.temp:
                self.finish_tool()
            elif self.tool != "select":
                self.parent_editor().set_tool("select")
            else:
                self.clear_selection()
        elif k in (Qt.Key_Delete, Qt.Key_Backspace):
            self.parent_editor().delete_selection()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.finish_tool()
        else:
            super().keyPressEvent(ev)

    def parent_editor(self) -> "SketchEditor":
        w = self.parent()
        while w is not None and not isinstance(w, SketchEditor):
            w = w.parent()
        return w

    # ------------------------------------------------------------ sélection / glisser
    def clear_selection(self, emit=True):
        self.sel_pts.clear()
        self.sel_ents.clear()
        self.sel_cons.clear()
        if emit:
            self.selectionChanged.emit()
        self.update()

    def _box_select(self, a, b):
        r = QRectF(a, b).normalized()
        if r.width() < 3 and r.height() < 3:
            return
        m = self.model
        for pid, xy in m.pts.items():
            if r.contains(self.to_screen(xy)):
                self.sel_pts.add(pid)
        for e in m.ents:
            if all(r.contains(self.to_screen(p)) for p in m.polyline(e)):
                self.sel_ents.add(e["id"])
        self.selectionChanged.emit()

    def _start_drag(self, h, q):
        m = self.model
        if h[0] == "pt":
            pts = {h[1]}
        else:
            e = m.ent(h[1])
            if e["type"] == "circle":
                self._drag = dict(kind="radius", ent=e["id"], start=q, moved=False)
                return
            pts = set(m.ent_points(e))
        pts |= self.sel_pts
        for eid in self.sel_ents:
            e = m.ent(eid)
            if e is not None and e["type"] != "circle":
                pts |= set(m.ent_points(e))
        self._drag = dict(kind="pts", pts={p: m.pts[p].copy() for p in pts}, start=self.to_model(q),
                          moved=False, before=m.copy())

    def _drag_move(self, q):
        d = self._drag
        if d["kind"] == "box":
            d["end"] = q
            return
        if not d["moved"]:
            if abs(q.x() - self._press.x()) + abs(q.y() - self._press.y()) < 3:
                return
            d["moved"] = True
            self.parent_editor().push_undo()
        m = self.model
        if d["kind"] == "radius":
            e = m.ent(d["ent"])
            e["r"] = max(float(np.linalg.norm(self.to_model(q) - m.pts[e["c"]])), 1e-3)
            m.solve(with_dof=False)
            return
        delta = self.to_model(q) - d["start"]
        target = {p: xy + delta for p, xy in d["pts"].items()}
        res = m.solve(drag=target, with_dof=False)
        if not res["ok"]:
            self.status.emit("Mouvement bloqué par les contraintes.")

    # ------------------------------------------------------------ outils de tracé
    def set_tool(self, tool):
        self.tool = tool
        self.temp = []
        self.chain_start = None
        self.setCursor(Qt.ArrowCursor if tool == "select" else Qt.CrossCursor)
        self.update()

    def _point_for(self, xy, pid):
        return pid if pid is not None else self.model.add_point(xy)

    def _tool_click(self):
        xy, pid, _ = self.mouse_snap
        self.temp.append((xy.copy(), pid))
        tool = self.tool
        need = STEPS.get(tool, 1)
        if tool == "line":
            if len(self.temp) >= 2:
                self._make_line()
            return
        if tool == "spline":
            if len(self.temp) >= 3 and pid is not None and pid == self.temp[0][1]:
                self.finish_tool()                       # clic sur le 1er point : spline fermée
            else:
                self.update()
            return
        if tool == "text":
            self.temp = []
            self.parent_editor().new_text(xy)
            return
        if len(self.temp) < need:
            self.update()
            return
        self.parent_editor().push_undo()
        self._create(tool)
        self.temp = []
        self.parent_editor().after_edit(solve=True)

    def _make_line(self):
        ed = self.parent_editor()
        (a, pa), (b, pb) = self.temp[-2], self.temp[-1]
        if np.linalg.norm(b - a) < 1e-9:
            self.temp.pop()
            return
        ed.push_undo()
        m = self.model
        ia = self.temp[-2][1] if self.temp[-2][1] is not None else self._point_for(a, None)
        self.temp[-2] = (a, ia)
        if self.chain_start is None:
            self.chain_start = ia
        ib = self._point_for(b, pb)
        self.temp[-1] = (b, ib)
        e = m.add_line(ia, ib, self.construction)
        self._auto_hv(e, a, b)
        ed.after_edit(solve=True)
        if pb is not None and pb == self.chain_start:      # boucle refermée : fin de la polyligne
            self.temp = []
            self.chain_start = None

    def _auto_hv(self, e, a, b):
        d = b - a
        ang = np.degrees(np.arctan2(abs(d[1]), abs(d[0])))
        if ang < 1.0:
            self.model.add_con("horizontal", [e["id"]])
        elif ang > 89.0:
            self.model.add_con("vertical", [e["id"]])

    def finish_tool(self):
        if self.tool == "spline" and len(self.temp) >= 2:
            ed = self.parent_editor()
            ed.push_undo()
            self._create("spline")
            self.temp = []
            ed.after_edit(solve=True)
        self.temp = []
        self.chain_start = None
        self.update()

    def _create(self, tool):
        m = self.model
        cons = self.construction
        T = self.temp
        if tool == "point":
            xy, pid = T[0]
            if pid is None:
                p = m.add_point(xy)
                m.add_ent("point", cons, p=p)
        elif tool == "rect":
            (a, pa), (b, pb) = T[0], T[1]
            if abs(a[0] - b[0]) < 1e-9 or abs(a[1] - b[1]) < 1e-9:
                return
            p = [self._point_for(a, pa), m.add_point((b[0], a[1])), self._point_for(b, pb), m.add_point((a[0], b[1]))]
            L = [m.add_line(p[i], p[(i + 1) % 4], cons) for i in range(4)]
            m.add_con("horizontal", [L[0]["id"]])
            m.add_con("horizontal", [L[2]["id"]])
            m.add_con("vertical", [L[1]["id"]])
            m.add_con("vertical", [L[3]["id"]])
        elif tool == "circle":
            (c, pc), (q, _) = T[0], T[1]
            r = np.linalg.norm(q - c)
            if r > 1e-9:
                m.add_circle(self._point_for(c, pc), r, cons)
        elif tool == "arc":
            (c, pc), (p1, pp1), (p2, pp2) = T
            r = np.linalg.norm(p1 - c)
            if r < 1e-9:
                return
            u = (p2 - c) / max(np.linalg.norm(p2 - c), 1e-12)
            p2 = c + u * r
            m.add_arc(self._point_for(c, pc), self._point_for(p1, pp1), m.add_point(p2) if pp2 is None else pp2, cons)
        elif tool == "arc3":
            (p1, pp1), (p2, pp2), (pm, _) = T
            arc = _arc3(p1, p2, pm)
            if arc is None:
                return
            c, r, a0, sw = arc
            s, e = (pp1, pp2)
            ip1, ip2 = self._point_for(p1, s), self._point_for(p2, e)
            # sens trigo : de p1 vers p2 si le point milieu est sur cet arc, sinon l'inverse
            if _ccw_contains(c, p1, p2, pm):
                m.add_arc(m.add_point(c), ip1, ip2, cons)
            else:
                m.add_arc(m.add_point(c), ip2, ip1, cons)
        elif tool == "slot":
            (c1, _), (c2, _), (q, _) = T
            r = _dist_line(q, c1, c2)
            if r < 1e-9 or np.linalg.norm(c2 - c1) < 1e-9:
                return
            d = (c2 - c1) / np.linalg.norm(c2 - c1)
            n = np.array([-d[1], d[0]])
            ic1, ic2 = m.add_point(c1), m.add_point(c2)
            a1, b1 = m.add_point(c1 + n * r), m.add_point(c1 - n * r)
            a2, b2 = m.add_point(c2 + n * r), m.add_point(c2 - n * r)
            arc1 = m.add_arc(ic1, a1, b1, cons)          # côté c1 (sens trigo : de +n vers -n en passant par -d)
            arc2 = m.add_arc(ic2, b2, a2, cons)
            l1 = m.add_line(b1, b2, cons)
            l2 = m.add_line(a2, a1, cons)
            m.add_con("tangent", [l1["id"], arc1["id"]])
            m.add_con("tangent", [l1["id"], arc2["id"]])
            m.add_con("tangent", [l2["id"], arc1["id"]])
            m.add_con("tangent", [l2["id"], arc2["id"]])
            m.add_con("equal", [arc1["id"], arc2["id"]])
        elif tool == "spline":
            ids = []
            for xy, pid in T:
                ids.append(self._point_for(xy, pid) if not ids or pid != ids[-1] else pid)
            if len(ids) == 2:
                m.add_line(ids[0], ids[1], cons)
            elif len(ids) >= 3:
                m.add_ent("spline", cons, pts=ids, p1=ids[0], p2=ids[-1])
        elif tool == "ellipse":
            (c, pc), (q, _), (k, _) = T
            a = np.linalg.norm(q - c)
            b = _dist_line(k, c, q)
            if a < 1e-9 or b < 1e-9:
                return
            m.add_ent("ellipse", cons, c=self._point_for(c, pc), p=m.add_point(q), b=float(b))
        elif tool == "polygon":
            (c, pc), (v, _) = T
            r = np.linalg.norm(v - c)
            if r < 1e-9:
                return
            a0 = np.arctan2(*(v - c)[::-1])
            n = int(self.poly_sides)
            ic = self._point_for(c, pc)
            circ = m.add_circle(ic, r, True)
            ang = a0 + 2 * np.pi * np.arange(n) / n
            ids = [m.add_point(c + r * np.array([np.cos(t), np.sin(t)])) for t in ang]
            L = [m.add_line(ids[i], ids[(i + 1) % n], cons) for i in range(n)]
            for i in ids:
                m.add_con("on", [i, circ["id"]])
            for i in range(1, n):
                m.add_con("equal", [L[0]["id"], L[i]["id"]])


# ================================================================= géométrie utilitaire
def _dist_line(q, a, b) -> float:
    d = b - a
    n = np.linalg.norm(d)
    if n < 1e-12:
        return float(np.linalg.norm(q - a))
    return float(abs(d[0] * (q - a)[1] - d[1] * (q - a)[0]) / n)


def _slot_outline(c1, c2, r):
    d = (c2 - c1) / max(np.linalg.norm(c2 - c1), 1e-12)
    a = np.arctan2(d[1], d[0])
    t1 = a + np.pi / 2 + np.linspace(0, np.pi, 32)
    t2 = a - np.pi / 2 + np.linspace(0, np.pi, 32)
    return np.vstack([c1 + r * np.column_stack([np.cos(t1), np.sin(t1)]),
                      c2 + r * np.column_stack([np.cos(t2), np.sin(t2)]), c1 + r * np.array([np.cos(t1[0]), np.sin(t1[0])])])


def _arc3(p1, p2, pm):
    """Cercle passant par p1, pm, p2 -> (centre, rayon, angle de départ, balayage) de p1 à p2 via pm."""
    ax, ay = p1
    bx, by = pm
    cx, cy = p2
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    c = np.array([ux, uy])
    r = float(np.linalg.norm(p1 - c))
    a0 = np.arctan2(*(p1 - c)[::-1])
    a1 = np.arctan2(*(p2 - c)[::-1])
    am = np.arctan2(*(pm - c)[::-1])
    sw = (a1 - a0) % (2 * np.pi)
    if (am - a0) % (2 * np.pi) > sw:          # le point milieu est de l'autre côté : sens horaire
        sw = sw - 2 * np.pi
    return c, r, a0, sw


def _ccw_contains(c, p1, p2, pm) -> bool:
    a0 = np.arctan2(*(p1 - c)[::-1])
    a1 = np.arctan2(*(p2 - c)[::-1])
    am = np.arctan2(*(pm - c)[::-1])
    return (am - a0) % (2 * np.pi) <= (a1 - a0) % (2 * np.pi)


# ================================================================= éditeur complet
class SketchEditor(QWidget):
    finished = Signal(bool)            # True = valider, False = abandonner les modifications

    def __init__(self, sketch, refs=None, parent=None):
        super().__init__(parent)
        self.sketch = sketch
        self.original = sketch.model.copy()
        self.undo_stack: list = []
        self.redo_stack: list = []
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------------------------------------------------- barre du haut
        top = QWidget()
        top.setStyleSheet("background: #2b2b30;")
        th = QHBoxLayout(top)
        th.setContentsMargins(8, 4, 8, 4)
        self.title = QLabel(f"<b>Esquisse :</b> {sketch.name}")
        th.addWidget(self.title)
        th.addSpacing(16)
        for text, slot, tip, ico in [("Annuler", self.undo, "Annuler (Ctrl+Z)", "undo"),
                                     ("Rétablir", self.redo, "Rétablir (Ctrl+Y)", "redo"),
                                     ("Ajuster la vue", lambda: self.canvas.fit(), "Tout afficher", "fit"),
                                     ("DXF…", self.import_dxf, "Importer un dessin DXF dans cette esquisse",
                                      "import"),
                                     ("→ DXF", self.export_dxf, "Exporter l'esquisse en DXF (R12)", "export_stl")]:
            b = QToolButton()                   # icône seule : la barre tient dans une fenêtre étroite
            b.setIcon(icon(ico))
            b.setToolTip(f"{text} — {tip}")
            b.setAutoRaise(True)
            b.clicked.connect(slot)
            th.addWidget(b)
        self.snap_box = QCheckBox("Grille")
        self.snap_box.setToolTip("Accrocher les points à la grille")
        self.snap_box.setChecked(True)
        th.addWidget(self.snap_box)
        self.grid_step = QDoubleSpinBox()
        self.grid_step.setRange(0, 1000)
        self.grid_step.setDecimals(2)
        self.grid_step.setValue(0)
        self.grid_step.setSpecialValueText("pas auto")
        self.grid_step.setSuffix(" mm")
        th.addWidget(self.grid_step)
        th.addStretch(1)
        cancel = QPushButton("Abandonner")
        cancel.setToolTip("Abandonner les modifications de cette esquisse")
        cancel.clicked.connect(self._cancel)
        th.addWidget(cancel)
        done = QPushButton("  ✔  Terminer l'esquisse  ")
        done.setStyleSheet("background: #3b8a4a; color: white; font-weight: bold; padding: 4px 10px;")
        done.clicked.connect(lambda: self.finished.emit(True))
        th.addWidget(done)
        root.addWidget(top)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        root.addLayout(body, 1)

        # ---------------------------------------------------------- outils (gauche)
        left = QWidget()
        left.setStyleSheet("QToolButton { padding: 3px; text-align: left; }")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(4, 4, 4, 4)
        g = QGroupBox("Tracé")
        gl = QVBoxLayout(g)
        gl.setSpacing(1)
        self.tool_group = QButtonGroup(self)
        self.tool_btns = {}
        for key, label, ico, sc in DRAW_TOOLS:
            b = QToolButton()
            b.setText(f"{label}  ({sc})")
            b.setIcon(icon(ico))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setCheckable(True)
            b.setShortcut(sc)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addButton(b)
            self.tool_btns[key] = b
            gl.addWidget(b)
        row = QHBoxLayout()
        row.addWidget(QLabel("Côtés"))
        self.sides = QSpinBox()
        self.sides.setRange(3, 64)
        self.sides.setValue(6)
        row.addWidget(self.sides)
        gl.addLayout(row)
        self.constr = QCheckBox("Construction (G)")
        self.constr.setToolTip("Les nouveaux tracés sont des références (pointillés bleus), hors profil. "
                               "Avec une sélection : bascule les éléments sélectionnés.")
        self.constr.setShortcut("G")
        gl.addWidget(self.constr)
        lv.addWidget(g)
        g = QGroupBox("Modifier")
        gl = QVBoxLayout(g)
        gl.setSpacing(1)
        for key, label, ico, sc in EDIT_TOOLS:
            b = QToolButton()
            b.setText(f"{label}  ({sc})")
            b.setIcon(icon(ico))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setCheckable(True)
            b.setShortcut(sc)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, k=key: self.set_tool(k))
            self.tool_group.addButton(b)
            self.tool_btns[key] = b
            gl.addWidget(b)
        for label, ico, slot, tip in [
                ("Décaler la sélection…", "sk_offset", self.offset_sel,
                 "Copie parallèle de lignes / arcs reliés ou de cercles (+ = vers l'extérieur)"),
                ("Symétrie…", "sk_mirror", self.mirror_sel,
                 "Sélection + une ligne de CONSTRUCTION comme axe : copie symétrique contrainte"),
                ("Répétition…", "sk_pattern", self.pattern_sel,
                 "Copies de la sélection en ligne / grille ou en cercle")]:
            b = QToolButton()
            b.setText(label)
            b.setIcon(icon(ico))
            b.setToolTip(tip)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.clicked.connect(slot)
            gl.addWidget(b)
        lv.addWidget(g)
        from .sketch_ref import RefTools
        self.win = parent
        self.ref_tools = RefTools(self, parent)
        lv.addWidget(self.ref_tools)
        lv.addStretch(1)
        lscroll = QScrollArea()
        lscroll.setWidgetResizable(True)
        lscroll.setWidget(left)
        lscroll.setFixedWidth(max(230, left.sizeHint().width() + lscroll.verticalScrollBar().sizeHint().width() + 2))
        lscroll.setFrameShape(QScrollArea.NoFrame)
        body.addWidget(lscroll)

        # ---------------------------------------------------------- canevas
        self.canvas = SketchCanvas(sketch.model, self)
        self.canvas.refs = refs or []
        if self.canvas.refs:
            self.canvas.ref_points = np.vstack(self.canvas.refs)
        body.addWidget(self.canvas, 1)

        # ---------------------------------------------------------- contraintes / propriétés (droite)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(4, 4, 4, 4)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setTextFormat(Qt.RichText)
        rv.addWidget(self.state)
        self.close_btn = QPushButton("Refermer les contours ouverts")
        self.close_btn.setToolTip("Extrémités libres (cercles rouges) : très proches → fusionnées en un point ; "
                                  "plus loin → reliées par un segment. Ctrl+Z pour annuler.")
        self.close_btn.clicked.connect(self.close_open)
        rv.addWidget(self.close_btn)
        g = QGroupBox("Contraintes (sur la sélection)")
        gg = QGridLayout(g)
        gg.setSpacing(2)
        self.con_btns = {}
        for i, (key, label) in enumerate(GEOM_CONS.items()):
            b = QPushButton(f"{GLYPH[key]}  {label}")
            b.clicked.connect(lambda _=False, k=key: self.apply_constraint(k))
            gg.addWidget(b, i // 2, i % 2)
            self.con_btns[key] = b
        rv.addWidget(g)
        g = QGroupBox("Cotes")
        gg = QGridLayout(g)
        gg.setSpacing(2)
        for i, (key, label) in enumerate(DIM_CONS.items()):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=key: self.apply_constraint(k))
            gg.addWidget(b, i // 2, i % 2)
            self.con_btns[key] = b
        rv.addWidget(g)
        g = QGroupBox("Sélection")
        self.prop_form = QFormLayout(g)
        self.sel_info = QLabel("—")
        self.sel_info.setWordWrap(True)
        self.prop_form.addRow(self.sel_info)
        self.px, self.py = QDoubleSpinBox(), QDoubleSpinBox()
        for s in (self.px, self.py):
            s.setRange(-1e6, 1e6)
            s.setDecimals(3)
            s.setSuffix(" mm")
            s.setKeyboardTracking(False)
        self.px.valueChanged.connect(self._point_edited)
        self.py.valueChanged.connect(self._point_edited)
        self.prop_form.addRow("X", self.px)
        self.prop_form.addRow("Y", self.py)
        b = QPushButton("Supprimer la sélection (Suppr)")
        b.clicked.connect(self.delete_selection)
        self.prop_form.addRow(b)
        rv.addWidget(g)
        g = QGroupBox("Liste des contraintes")
        gv = QVBoxLayout(g)
        self.con_list = QListWidget()
        self.con_list.setMinimumHeight(140)
        self.con_list.itemSelectionChanged.connect(self._con_list_sel)
        self.con_list.itemDoubleClicked.connect(lambda it: self.edit_dimension(it.data(Qt.UserRole)))
        gv.addWidget(self.con_list)
        b = QPushButton("Supprimer la contrainte")
        b.clicked.connect(self._delete_cons)
        gv.addWidget(b)
        rv.addWidget(g)
        hint = QLabel("<b>Molette</b> : zoom · <b>clic milieu / droit glissé</b> : déplacer la vue · "
                      "<b>clic droit</b> / <b>Échap</b> : terminer le tracé · <b>Maj</b> : ajouter à la sélection · "
                      "<b>glisser</b> un point / une ligne : déplacer (les contraintes suivent) · "
                      "<b>double-clic</b> sur une cote : la modifier.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #999;")
        rv.addWidget(hint)
        rv.addStretch(1)
        rscroll = QScrollArea()
        rscroll.setWidgetResizable(True)
        rscroll.setWidget(right)
        # largeur prise sur le contenu (taille du texte de Windows comprise) : aucun bouton coupé
        rscroll.setFixedWidth(max(300, right.sizeHint().width() + rscroll.verticalScrollBar().sizeHint().width() + 2))
        rscroll.setFrameShape(QScrollArea.NoFrame)
        rscroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body.addWidget(rscroll)

        # ---------------------------------------------------------- liaisons
        self.canvas.selectionChanged.connect(self._sel_changed)
        self.canvas.status.connect(self._status_msg)
        self.snap_box.toggled.connect(lambda on: setattr(self.canvas, "snap_grid", on))
        self.grid_step.valueChanged.connect(lambda v: setattr(self.canvas, "grid_step", v))
        self.sides.valueChanged.connect(lambda v: setattr(self.canvas, "poly_sides", v))
        self.constr.toggled.connect(self._construction_toggled)
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence.Undo, self, self.undo)
        QShortcut(QKeySequence.Redo, self, self.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, self.redo)
        self.set_tool("select")
        self._msg = ""
        self.after_edit(solve=True, push=False)

    # ------------------------------------------------------------ outils
    def set_tool(self, key):
        self.canvas.set_tool(key)
        self.tool_btns[key].setChecked(True)
        self.canvas.setFocus()

    def _construction_toggled(self, on):
        c = self.canvas
        if c.sel_ents:
            self.push_undo()
            for eid in c.sel_ents:
                e = self.sketch.model.ent(eid)
                if e is not None:
                    e["construction"] = on
            self.after_edit(solve=False)
        c.construction = on

    # ------------------------------------------------------------ DXF
    def import_dxf(self, path=None, fix=None):
        from PySide6.QtWidgets import QFileDialog
        from ..core import dxf as X
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Importer un DXF", "", "Dessin DXF (*.dxf)")
            if not path:
                return
        try:
            prims, _k, notes = X.read(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Import DXF", f"Lecture impossible :\n{exc}")
            return
        if fix is None:
            fix = QMessageBox.question(
                self, "Import DXF", f"{len(prims)} élément(s) lu(s).\n\nFixer la géométrie importée ?\n"
                "(Oui : le dessin ne bouge plus ; Non : il reste libre, à contraindre)") == QMessageBox.Yes
        self.push_undo()
        n = X.to_sketch(prims, self.sketch.model, fix=fix)
        self.after_edit(solve=False)
        self.canvas.fit()
        msg = f"DXF importé : {n} élément(s)" + (" — " + " ; ".join(notes) if notes else "")
        if self.win is not None:
            self.win.statusBar().showMessage(msg, 8000)
        return n

    def export_dxf(self, path=None):
        from PySide6.QtWidgets import QFileDialog
        from ..core import dxf as X
        if not self.sketch.model.ents:
            QMessageBox.information(self, "Export DXF", "L'esquisse est vide.")
            return
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Exporter l'esquisse en DXF", f"{self.sketch.name}.dxf",
                                                  "Dessin DXF (*.dxf)")
            if not path:
                return
        X.write(path, X.sketch_items(self.sketch.model))
        if self.win is not None:
            self.win.statusBar().showMessage(f"Esquisse exportée : {path}", 6000)
        return path

    # ------------------------------------------------------------ annulation
    def push_undo(self):
        self.undo_stack.append(self.sketch.model.copy())
        self.redo_stack.clear()
        if len(self.undo_stack) > 200:
            self.undo_stack.pop(0)

    def _set_model(self, m):
        self.sketch.model = m
        self.canvas.model = m
        self.canvas.clear_selection(emit=False)
        self.after_edit(solve=False, push=False)

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.sketch.model.copy())
            self._set_model(self.undo_stack.pop())

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.sketch.model.copy())
            self._set_model(self.redo_stack.pop())

    def _cancel(self):
        if self.undo_stack and QMessageBox.question(
                self, "Esquisse", "Abandonner toutes les modifications de cette esquisse ?") != QMessageBox.Yes:
            return
        self.sketch.model = self.original
        self.finished.emit(False)

    # ------------------------------------------------------------ après modification
    def close_open(self):
        m = self.sketch.model
        self.push_undo()
        merged, added = m.close_open()
        self._msg = ""
        self.after_edit(solve=True)
        left = len(m.open_ends())
        info = f"Contours refermés : {merged} point(s) fusionné(s), {added} segment(s) ajouté(s)."
        if left:
            info += f" Reste {left} extrémité(s) libre(s) (tracé ramifié ?)."
        self.state.setText(self.state.text() + f"<br><span style='color:#7CF29A'>{info}</span>")

    def after_edit(self, solve=True, push=False):
        m = self.sketch.model
        res = m.solve() if solve else dict(ok=True, error=0.0, dof=m.dof())
        self.canvas.dof = res["dof"]
        self.canvas.fully = res["dof"] == 0 and bool(m.ents)
        polys, notes = m.profiles()
        self.canvas.open_ends = m.open_ends()
        self.close_btn.setVisible(bool(self.canvas.open_ends))
        if self.canvas.open_ends:
            notes = notes + [f"{len(self.canvas.open_ends)} extrémité(s) libre(s), entourée(s) en rouge."]
        dof = res["dof"]
        state = ("<span style='color:#aaa'><b>Esquisse vide</b></span> : tracez à gauche, ou « Contour d'un objet… »"
                 if not m.ents else
                 "<span style='color:#7CF29A'><b>Entièrement contrainte</b></span>" if dof == 0 else
                 f"<span style='color:#ffcf5a'><b>{dof} degré(s) de liberté</b></span> (sous-contrainte)")
        if not res["ok"]:
            state = f"<span style='color:#ff7070'><b>Contraintes incompatibles</b> (écart {res['error']:.2g})</span>"
        txt = f"{state}<br>{len(polys)} profil(s) fermé(s) · {len(m.ents)} élément(s) · {len(m.cons)} contrainte(s)"
        if notes:
            txt += "<br><span style='color:#ff9f2e'>" + "<br>".join(notes) + "</span>"
        if self._msg if hasattr(self, "_msg") else False:
            txt += f"<br><span style='color:#ff7070'>{self._msg}</span>"
        self.state.setText(txt)
        self._fill_cons()
        self._sel_changed()
        self.canvas.update()
        return res

    def _status_msg(self, msg):
        self._msg = msg
        self.after_edit(solve=False)
        self._msg = ""

    def _fill_cons(self):
        m = self.sketch.model
        self.con_list.blockSignals(True)
        self.con_list.clear()
        for c in m.cons:
            label = GEOM_CONS.get(c["type"]) or DIM_CONS.get(c["type"], c["type"])
            if c.get("value") is not None:
                unit = "°" if c["type"] == "angle" else " mm"
                label += f" = {c['value']:g}{unit}"
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, c["id"])
            self.con_list.addItem(it)
            if c["id"] in self.canvas.sel_cons:
                it.setSelected(True)
        self.con_list.blockSignals(False)

    def _con_list_sel(self):
        self.canvas.sel_cons = {it.data(Qt.UserRole) for it in self.con_list.selectedItems()}
        self.canvas.update()

    def _delete_cons(self):
        ids = {it.data(Qt.UserRole) for it in self.con_list.selectedItems()} | self.canvas.sel_cons
        if ids:
            self.push_undo()
            self.sketch.model.delete(con_ids=ids)
            self.canvas.sel_cons.clear()
            self.after_edit(solve=True)

    # ------------------------------------------------------------ sélection
    def _sel_kinds(self):
        m = self.sketch.model
        c = self.canvas
        ents = [m.ent(i) for i in c.sel_ents if m.ent(i) is not None]
        pts = [p for p in c.sel_pts if p in m.pts]
        return pts, ents

    def _sel_changed(self):
        pts, ents = self._sel_kinds()
        lines = [e for e in ents if e["type"] == "line"]
        rounds = [e for e in ents if e["type"] in ("circle", "arc")]
        n = len(pts) + len(ents)
        parts = []
        if pts:
            parts.append(f"{len(pts)} point(s)")
        if lines:
            parts.append(f"{len(lines)} ligne(s)")
        if rounds:
            parts.append(f"{len(rounds)} cercle(s)/arc(s)")
        contours = [e for e in ents if e["type"] == "contour"]
        for e in contours:
            parts.append(f"contour « {e.get('source', '')} », décalage {e.get('offset', 0.0):g} mm")
        info = ", ".join(parts) or "rien (cliquez des points / éléments ; Maj pour en ajouter)"
        m = self.sketch.model
        if len(lines) == 1 and not pts and len(ents) == 1:
            a, b = m.pts[lines[0]["p1"]], m.pts[lines[0]["p2"]]
            d = b - a
            info += f"<br>longueur {np.linalg.norm(d):.3f} mm · angle {np.degrees(np.arctan2(d[1], d[0])):.2f}°"
        if len(rounds) == 1 and len(ents) == 1:
            info += f"<br>rayon {m.radius(rounds[0]):.3f} mm"
        self.sel_info.setText(info)
        one = len(pts) == 1 and not ents
        for s in (self.px, self.py):
            s.setEnabled(one)
            s.blockSignals(True)
        if one:
            self.px.setValue(m.pts[pts[0]][0])
            self.py.setValue(m.pts[pts[0]][1])
        for s in (self.px, self.py):
            s.blockSignals(False)
        # boutons de contraintes possibles
        ok = {k: self._can(k, pts, ents) for k in self.con_btns}
        for k, b in self.con_btns.items():
            b.setEnabled(ok[k] and n > 0)
        if ents:
            self.constr.blockSignals(True)
            self.constr.setChecked(all(e["construction"] for e in ents))
            self.constr.blockSignals(False)

    def _point_edited(self):
        pts, ents = self._sel_kinds()
        if len(pts) != 1 or ents:
            return
        self.push_undo()
        res = self.sketch.model.solve(drag={pts[0]: (self.px.value(), self.py.value())})
        if not res["ok"]:
            self._msg = "Ce point est bloqué par ses contraintes."
        self.after_edit(solve=False)
        self._msg = ""

    @staticmethod
    def _can(kind, pts, ents):
        L = [e for e in ents if e["type"] == "line"]
        C = [e for e in ents if e["type"] in ("circle", "arc")]
        if kind == "coincident":
            return len(pts) == 2 and not ents
        if kind in ("horizontal", "vertical"):
            return (len(L) >= 1 and len(L) == len(ents) and not pts) or (len(pts) == 2 and not ents)
        if kind in ("parallel", "perpendicular", "angle"):
            return len(L) == 2 and len(ents) == 2 and not pts
        if kind == "equal":
            return len(ents) >= 2 and not pts and (len(L) == len(ents) or len(C) == len(ents))
        if kind == "tangent":
            return len(ents) == 2 and len(C) >= 1 and not pts
        if kind == "on":
            return len(pts) == 1 and len(ents) == 1 and ents[0]["type"] in ("line", "circle", "arc")
        if kind == "midpoint":
            return len(pts) == 1 and len(L) == 1 and len(ents) == 1
        if kind == "concentric":
            return len(C) == 2 and len(ents) == 2 and not pts
        if kind == "symmetric":
            return len(pts) == 2 and len(L) == 1 and len(ents) == 1
        if kind == "fix":
            return bool(pts) or bool(ents)
        if kind == "distance":
            return (len(pts) == 2 and not ents) or (len(L) == 1 and len(ents) == 1 and len(pts) <= 1)
        if kind in ("hdistance", "vdistance"):
            return (len(pts) == 2 and not ents) or (len(L) == 1 and len(ents) == 1 and not pts)
        if kind == "pdistance":
            return len(pts) == 1 and len(L) == 1 and len(ents) == 1
        if kind == "ldistance":
            return len(L) == 2 and len(ents) == 2 and not pts
        if kind == "cdistance":
            return len(C) == 2 and len(ents) == 2 and not pts
        if kind == "length":
            return len(L) == 1 and len(ents) == 1 and not pts
        if kind in ("radius", "diameter"):
            return len(C) >= 1 and len(C) == len(ents) and not pts
        return False

    # ------------------------------------------------------------ contraintes
    def _values(self):
        win = self.parent()
        while win is not None and not hasattr(win, "doc"):
            win = win.parent()
        return win.doc.param_values() if win is not None else {}

    def _ask(self, title, value, unit="mm", lo=0.0, expr=None):
        """Valeur d'une cote : un nombre ou une expression de variables (« L/2 »). self._ask_expr garde
        l'expression saisie (None si nombre)."""
        from ..core.params import ExprError, evaluate, is_number
        vals = self._values()
        text = expr or f"{float(value):.4f}".rstrip("0").rstrip(".").replace(".", ",")
        hint = f"Valeur ({unit})"
        if vals:
            hint += " ou expression — variables : " + ", ".join(f"{k} = {v:g}" for k, v in list(vals.items())[:8])
        while True:
            t, ok = QInputDialog.getText(self, title, hint + " :", text=text)
            if not ok:
                return None
            try:
                v = evaluate(t, vals)
            except ExprError as exc:
                QMessageBox.warning(self, title, str(exc))
                text = t
                continue
            if v < lo:
                QMessageBox.warning(self, title, f"La valeur doit être ≥ {lo:g}.")
                text = t
                continue
            self._ask_expr = None if is_number(t) else t.strip()
            return v

    def apply_constraint(self, kind):
        m = self.sketch.model
        pts, ents = self._sel_kinds()
        if not self._can(kind, pts, ents):
            return
        before = m.copy()
        n_cons = len(m.cons)
        self._ask_expr = None
        L = [e for e in ents if e["type"] == "line"]
        C = [e for e in ents if e["type"] in ("circle", "arc")]
        P = m.pts
        add = m.add_con
        if kind == "coincident":
            add("coincident", pts)
        elif kind in ("horizontal", "vertical"):
            if L:
                for e in L:
                    add(kind, [e["id"]])
            else:
                add(kind, pts)
        elif kind in ("parallel", "perpendicular"):
            add(kind, [L[0]["id"], L[1]["id"]])
        elif kind == "angle":
            d1 = P[L[0]["p2"]] - P[L[0]["p1"]]
            d2 = P[L[1]["p2"]] - P[L[1]["p1"]]
            cur = np.degrees(np.arctan2(d1[0] * d2[1] - d1[1] * d2[0], d1 @ d2))
            v = self._ask("Angle", cur, "°", -360)
            if v is None:
                return
            add("angle", [L[0]["id"], L[1]["id"]], v)
        elif kind == "equal":
            for e in ents[1:]:
                add("equal", [ents[0]["id"], e["id"]])
        elif kind == "tangent":
            a, b = ents
            inner = False
            if a["type"] != "line" and b["type"] != "line":
                dc = np.linalg.norm(P[a["c"]] - P[b["c"]])
                inner = dc < max(m.radius(a), m.radius(b))
            add("tangent", [a["id"], b["id"]], inner=inner)
        elif kind == "on":
            add("on", [pts[0], ents[0]["id"]])
        elif kind == "midpoint":
            add("midpoint", [pts[0], L[0]["id"]])
        elif kind == "concentric":
            add("concentric", [C[0]["id"], C[1]["id"]])
        elif kind == "symmetric":
            add("symmetric", [pts[0], pts[1], L[0]["id"]])
        elif kind == "fix":
            ids = set(pts)
            for e in ents:
                ids |= set(m.ent_points(e))
            for p in ids:
                add("fix", [p], at=P[p].tolist())
        elif kind == "distance":
            if len(pts) == 2:
                cur = np.linalg.norm(P[pts[1]] - P[pts[0]])
                v = self._ask("Distance", cur)
                if v is None:
                    return
                add("distance", pts, v)
            elif pts:
                e = L[0]
                v = self._ask("Distance point - ligne", _dist_line(P[pts[0]], P[e["p1"]], P[e["p2"]]))
                if v is None:
                    return
                add("distance", [pts[0], e["id"]], v)
            else:
                e = L[0]
                v = self._ask("Longueur", np.linalg.norm(P[e["p2"]] - P[e["p1"]]))
                if v is None:
                    return
                add("length", [e["id"]], v)
        elif kind in ("hdistance", "vdistance"):
            a, b = (pts if len(pts) == 2 else [L[0]["p1"], L[0]["p2"]])
            k = 0 if kind == "hdistance" else 1
            v = self._ask(DIM_CONS[kind], P[b][k] - P[a][k], "mm", -1e6)
            if v is None:
                return
            add(kind, [a, b], v)
        elif kind == "pdistance":
            e = L[0]
            v = self._ask("Distance perpendiculaire point - ligne", _dist_line(P[pts[0]], P[e["p1"]], P[e["p2"]]))
            if v is None:
                return
            add("pdistance", [pts[0], e["id"]], v)
        elif kind == "ldistance":
            a, b = L
            mid = (P[b["p1"]] + P[b["p2"]]) / 2
            v = self._ask("Distance entre lignes", _dist_line(mid, P[a["p1"]], P[a["p2"]]))
            if v is None:
                return
            if not any(c["type"] == "parallel" and set(c["refs"]) == {a["id"], b["id"]} for c in m.cons):
                add("parallel", [a["id"], b["id"]])          # une distance entre lignes suppose qu'elles sont //
            add("ldistance", [a["id"], b["id"]], v)
        elif kind == "cdistance":
            a, b = C
            v = self._ask("Distance entre centres", np.linalg.norm(P[a["c"]] - P[b["c"]]))
            if v is None:
                return
            add("cdistance", [a["id"], b["id"]], v)
        elif kind == "length":
            e = L[0]
            v = self._ask("Longueur", np.linalg.norm(P[e["p2"]] - P[e["p1"]]))
            if v is None:
                return
            add("length", [e["id"]], v)
        elif kind in ("radius", "diameter"):
            cur = m.radius(C[0]) * (1 if kind == "radius" else 2)
            v = self._ask(DIM_CONS[kind], cur)
            if v is None or v <= 0:
                return
            for e in C:
                add(kind, [e["id"]], v)
        if self._ask_expr:
            for c in m.cons[n_cons:]:
                if c.get("value") is not None:
                    c["expr"] = self._ask_expr
        self.undo_stack.append(before)
        self.redo_stack.clear()
        res = self.after_edit(solve=True)
        if not res["ok"]:
            self.sketch.model = before.copy()
            self.canvas.model = self.sketch.model
            self.undo_stack.pop()
            self._msg = ("Contrainte refusée : elle est incompatible avec les autres (esquisse sur-contrainte). "
                         "Supprimez une contrainte ou une cote redondante.")
            self.after_edit(solve=False)
            self._msg = ""

    def edit_dimension(self, cid):
        m = self.sketch.model
        c = next((x for x in m.cons if x["id"] == cid), None)
        if c is None or c.get("value") is None:
            return
        unit = "°" if c["type"] == "angle" else "mm"
        lo = -1e6 if c["type"] in ("angle", "hdistance", "vdistance") else 0.0
        v = self._ask(DIM_CONS.get(c["type"], "Cote"), c["value"], unit, lo, expr=c.get("expr"))
        if v is None:
            return
        before = m.copy()
        c["value"] = v
        if self._ask_expr:
            c["expr"] = self._ask_expr
        else:
            c.pop("expr", None)
        res = self.after_edit(solve=True)
        if not res["ok"]:
            self.sketch.model = before
            self.canvas.model = before
            self._msg = "Valeur impossible avec les autres contraintes."
            self.after_edit(solve=False)
            self._msg = ""
        else:
            self.undo_stack.append(before)
            self.redo_stack.clear()

    def delete_selection(self):
        c = self.canvas
        if not (c.sel_pts or c.sel_ents or c.sel_cons):
            return
        self.push_undo()
        self.sketch.model.delete(c.sel_ents, c.sel_pts, c.sel_cons)
        c.clear_selection(emit=False)
        self.after_edit(solve=True)

    # ------------------------------------------------------------ congé 2D
    def fillet_at(self, pid):
        m = self.sketch.model
        lines = [e for e in m.ents if e["type"] == "line" and pid in (e["p1"], e["p2"])]
        if len(lines) != 2:
            self._msg = "Congé : cliquez un coin où se rejoignent exactement deux lignes."
            self.after_edit(solve=False)
            self._msg = ""
            return
        r = self._ask("Rayon du congé", 2.0)
        if not r:
            return
        P = m.pts
        o = P[pid]
        oth = [e["p2"] if e["p1"] == pid else e["p1"] for e in lines]
        d1 = (P[oth[0]] - o) / np.linalg.norm(P[oth[0]] - o)
        d2 = (P[oth[1]] - o) / np.linalg.norm(P[oth[1]] - o)
        half = np.arccos(np.clip(d1 @ d2, -1, 1)) / 2
        if half < 1e-3 or half > np.pi / 2 - 1e-3:
            self._msg = "Congé impossible : lignes alignées."
            self.after_edit(solve=False)
            self._msg = ""
            return
        t = r / np.tan(half)
        if t >= min(np.linalg.norm(P[oth[0]] - o), np.linalg.norm(P[oth[1]] - o)):
            self._msg = "Congé trop grand pour ces lignes."
            self.after_edit(solve=False)
            self._msg = ""
            return
        self.push_undo()
        bis = (d1 + d2) / np.linalg.norm(d1 + d2)
        c = o + bis * r / np.sin(half)
        t1, t2 = o + d1 * t, o + d2 * t
        i1, i2 = m.add_point(t1), m.add_point(t2)
        for e, ni in zip(lines, (i1, i2)):
            if e["p1"] == pid:
                e["p1"] = ni
            else:
                e["p2"] = ni
        ic = m.add_point(c)
        cr = np.cross(np.append(t1 - c, 0), np.append(t2 - c, 0))[2]
        arc = m.add_arc(ic, i1, i2) if cr > 0 else m.add_arc(ic, i2, i1)
        m.add_con("tangent", [lines[0]["id"], arc["id"]])
        m.add_con("tangent", [lines[1]["id"], arc["id"]])
        m.add_con("radius", [arc["id"]], r)
        # le coin d'origine disparaît (et ses contraintes)
        m.cons = [k for k in m.cons if pid not in k["refs"]]
        m.pts.pop(pid, None)
        self.after_edit(solve=True)

    # ------------------------------------------------------------ outils de modification
    def _fail(self, msg):
        self._msg = msg
        self.after_edit(solve=False)
        self._msg = ""

    def chamfer_at(self, pid):
        from ..core.sketch_ops import SketchOpError, chamfer
        d, ok = QInputDialog.getDouble(self, "Chanfrein 2D", "Distance le long de chaque ligne (mm) :", 2.0, 0.001,
                                       1e5, 3)
        if not ok:
            return
        before = self.sketch.model.copy()
        try:
            chamfer(self.sketch.model, pid, d)
        except SketchOpError as exc:
            self.sketch.model = self.canvas.model = before
            self._fail(str(exc))
            return
        self.undo_stack.append(before)
        self.redo_stack.clear()
        self.after_edit(solve=True)

    def trim_extend(self, tool, eid, xy):
        from ..core.sketch_ops import SketchOpError, extend, trim
        before = self.sketch.model.copy()
        try:
            msg = (trim if tool == "trim" else extend)(self.sketch.model, eid, xy)
        except SketchOpError as exc:
            self.sketch.model = self.canvas.model = before
            self._fail(str(exc).capitalize() + ".")
            return
        self.undo_stack.append(before)
        self.redo_stack.clear()
        self.canvas.clear_selection(emit=False)
        res = self.after_edit(solve=True)
        if not res["ok"]:
            self.sketch.model = self.canvas.model = before
            self.undo_stack.pop()
            self._fail("Impossible : les contraintes de cet élément ne le permettent pas.")
        else:
            self.canvas.status.emit(msg.capitalize())

    def _text_dialog(self, e=None):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFontComboBox, QLineEdit
        from PySide6.QtGui import QFont
        d = QDialog(self)
        d.setWindowTitle("Texte")
        f = QFormLayout(d)
        txt = QLineEdit(e["text"] if e else "Atlas-Fab")
        font = QFontComboBox()
        font.setCurrentFont(QFont(e.get("font", "Segoe UI") if e else "Segoe UI"))
        h = QDoubleSpinBox()
        h.setRange(0.1, 1e4)
        h.setDecimals(2)
        h.setSuffix(" mm")
        h.setValue(e.get("height", 10.0) if e else 10.0)
        bold = QCheckBox("Gras")
        bold.setChecked(bool(e.get("bold", False)) if e else False)
        ang = QDoubleSpinBox()
        ang.setRange(-360, 360)
        ang.setSuffix(" °")
        ang.setValue(e.get("angle", 0.0) if e else 0.0)
        f.addRow("Texte", txt)
        f.addRow("Police", font)
        f.addRow("Hauteur (majuscules)", h)
        f.addRow("", bold)
        f.addRow("Angle", ang)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() != QDialog.Accepted or not txt.text().strip():
            return None
        return dict(text=txt.text(), font=font.currentFont().family(), height=h.value(), bold=bold.isChecked(),
                    angle=ang.value())

    def new_text(self, xy):
        vals = self._text_dialog()
        if vals is None:
            return
        self.push_undo()
        m = self.sketch.model
        m.add_ent("text", self.canvas.construction, p=m.add_point(xy), **vals)
        self.after_edit(solve=True)

    def edit_text(self, e):
        vals = self._text_dialog(e)
        if vals is None:
            return
        self.push_undo()
        e.update(vals)
        self.after_edit(solve=False)

    def _sel_ids(self):
        return [i for i in self.canvas.sel_ents if self.sketch.model.ent(i) is not None]

    def _run_op(self, fn):
        from ..core.sketch_ops import SketchOpError
        before = self.sketch.model.copy()
        try:
            fn(self.sketch.model)
        except SketchOpError as exc:
            self.sketch.model = self.canvas.model = before
            self._fail(str(exc).capitalize() + ".")
            return
        self.undo_stack.append(before)
        self.redo_stack.clear()
        res = self.after_edit(solve=True)
        if not res["ok"]:
            self.sketch.model = self.canvas.model = before
            self.undo_stack.pop()
            self._fail("Résultat incompatible avec les contraintes existantes.")

    def offset_sel(self):
        from ..core.sketch_ops import offset
        ids = self._sel_ids()
        if not ids:
            self._fail("Décaler : sélectionnez d'abord des lignes / arcs reliés ou des cercles.")
            return
        d, ok = QInputDialog.getDouble(self, "Décaler", "Distance (mm, + = vers l'extérieur, − = vers "
                                       "l'intérieur) :", 2.0, -1e5, 1e5, 3)
        if ok and d:
            self._run_op(lambda m: offset(m, ids, d))

    def mirror_sel(self):
        from ..core.sketch_ops import mirror
        m = self.sketch.model
        ids = self._sel_ids()
        axes = [i for i in ids if m.ent(i)["type"] == "line" and m.ent(i)["construction"]]
        if len(axes) != 1:
            lines = [i for i in ids if m.ent(i)["type"] == "line"]
            if len(lines) == len(ids) == 1:
                self._fail("Symétrie : sélectionnez aussi les éléments à copier.")
                return
            self._fail("Symétrie : sélectionnez les éléments à copier ET une seule ligne de construction (l'axe).")
            return
        self._run_op(lambda mm: mirror(mm, [i for i in ids if i != axes[0]], axes[0]))

    def pattern_sel(self):
        from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QSpinBox
        from ..core.sketch_ops import pattern_circular, pattern_linear
        ids = self._sel_ids()
        if not ids:
            self._fail("Répétition : sélectionnez d'abord les éléments à répéter.")
            return
        m = self.sketch.model
        d = QDialog(self)
        d.setWindowTitle("Répétition")
        f = QFormLayout(d)
        kind = QComboBox()
        kind.addItems(["Linéaire (ligne ou grille)", "Circulaire"])
        f.addRow("Type", kind)

        def spin(v, lo=-1e5, hi=1e5, suf=" mm"):
            x = QDoubleSpinBox()
            x.setRange(lo, hi)
            x.setDecimals(3)
            x.setValue(v)
            x.setSuffix(suf)
            return x
        n1 = QSpinBox()
        n1.setRange(2, 500)
        n1.setValue(3)
        dx, dy = spin(10.0), spin(0.0)
        n2 = QSpinBox()
        n2.setRange(1, 500)
        n2.setValue(1)
        dx2, dy2 = spin(0.0), spin(10.0)
        sel_pts = [p for p in self.canvas.sel_pts if p in m.pts]
        cx, cy = spin(float(m.pts[sel_pts[0]][0]) if sel_pts else 0.0), \
            spin(float(m.pts[sel_pts[0]][1]) if sel_pts else 0.0)
        tot = spin(360.0, 1, 360, " °")
        rows = [("Nombre (avec l'original)", n1), ("Pas X", dx), ("Pas Y", dy), ("2e direction : nombre", n2),
                ("2e direction : pas X", dx2), ("2e direction : pas Y", dy2), ("Centre X", cx), ("Centre Y", cy),
                ("Angle total", tot)]
        for lab, w in rows:
            f.addRow(lab, w)
        lin_w, circ_w = [dx, dy, n2, dx2, dy2], [cx, cy, tot]

        def upd():
            lin = kind.currentIndex() == 0
            for w in lin_w:
                w.setEnabled(lin)
            for w in circ_w:
                w.setEnabled(not lin)
        kind.currentIndexChanged.connect(upd)
        upd()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() != QDialog.Accepted:
            return
        if kind.currentIndex() == 0:
            self._run_op(lambda mm: pattern_linear(mm, ids, n1.value(), dx.value(), dy.value(), n2.value(),
                                                   dx2.value(), dy2.value()))
        else:
            self._run_op(lambda mm: pattern_circular(mm, ids, n1.value(), (cx.value(), cy.value()), tot.value()))
