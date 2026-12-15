"""Mise en plan : vues 2D d'une pièce (lignes cachées calculées sur le solide exact), cotes d'encombrement,
diamètres des perçages, cartouche. Projection européenne (ISO E) : vue de dessus SOUS la vue de face, vue de
gauche À DROITE de la vue de face.

`build_sheet` produit une feuille = liste de primitives en mm (origine en haut à gauche, y vers le bas) :
    ("line", a, b, style) · ("poly", pts, style) · ("text", p, texte, hauteur_mm, alignement, angle°) ·
    ("arrow", pointe, direction)
styles : visible (trait fort), hidden (interrompu fin), thin (fin), axis (mixte fin), frame (cadre).
Les mêmes primitives servent au PDF (QPainter) et au DXF."""
from __future__ import annotations

import datetime as _dt
import math

import numpy as np

SHEETS = {"A4 paysage": (297.0, 210.0), "A3 paysage": (420.0, 297.0), "A2 paysage": (594.0, 420.0)}
SCALES = [10, 5, 2, 1, 1 / 2, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100]
# vue : (direction de regard (de l'œil vers la pièce), haut)
VIEWS = {"face": ((0, 1, 0), (0, 0, 1)), "dessus": ((0, 0, -1), (0, 1, 0)), "gauche": ((1, 0, 0), (0, 0, 1)),
         "iso": ((-1, 1, -1), (0, 0, 1))}
VIEW_NAMES = {"face": "Vue de face", "dessus": "Vue de dessus", "gauche": "Vue de gauche", "iso": "Vue isométrique"}


def scale_label(s: float) -> str:
    return f"{int(round(s))}:1" if s >= 1 else f"1:{int(round(1 / s))}"


def fmt(v: float) -> str:
    v = round(float(v), 2) + 0.0
    t = f"{v:.2f}".rstrip("0").rstrip(".")
    return t.replace(".", ",")


# ====================================================================== projection d'une vue
class View2D:
    """Courbes d'une vue, en mm à l'échelle 1, repère de la vue (x à droite, y en haut)."""

    def __init__(self, key):
        self.key = key
        self.visible, self.hidden = [], []        # listes de polylignes (N×2)
        self.smooth = []                         # arêtes de raccordement tangent (trait fin)
        self.circles = []                        # (centre, rayon, cercle complet, point milieu) visibles

    def bounds(self):
        pts = [p for pl in self.visible + self.hidden + self.smooth for p in pl]
        if not pts:
            return np.zeros(2), np.zeros(2)
        P = np.asarray(pts)
        return P.min(axis=0), P.max(axis=0)


def _basis(key):
    d, up = (np.asarray(v, float) for v in VIEWS[key])
    d = d / np.linalg.norm(d)
    up = up - (up @ d) * d
    up = up / np.linalg.norm(up)
    right = np.cross(d, up)
    return d, up, right


def project_shape(shape, key, hidden=True) -> View2D:
    """Lignes vues / cachées exactes (HLR d'OpenCASCADE)."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from .io import _static
    d, up, right = _basis(key)
    ax = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*(-d)), gp_Dir(*right))       # Z vers l'observateur, X à droite
    algo = HLRBRep_Algo()
    algo.Add(shape)
    algo.Projector(HLRAlgo_Projector(ax))
    algo.Update()
    algo.Hide()
    hl = HLRBRep_HLRToShape(algo)
    v = View2D(key)
    to_edge = _static(TopoDS, "Edge")

    def edges(comp, target, circles=False):
        if comp is None or comp.IsNull():
            return
        ex = TopExp_Explorer(comp, TopAbs_EDGE)
        while ex.More():
            e = to_edge(ex.Current())
            ex.Next()
            try:
                c = BRepAdaptor_Curve(e)
                t0, t1 = c.FirstParameter(), c.LastParameter()
                typ = c.GetType()
                n = 2 if typ == GeomAbs_Line else max(8, min(96, int(abs(t1 - t0) / (2 * math.pi) * 72) + 8))
                pts = np.array([(q.X(), q.Y()) for q in (c.Value(t) for t in np.linspace(t0, t1, n))])
            except Exception:  # noqa: BLE001
                continue
            if len(pts) >= 2 and np.ptp(pts, axis=0).max() > 1e-6:
                target.append(pts)
                if circles and typ == GeomAbs_Circle:
                    ci = c.Circle()
                    o = ci.Location()
                    v.circles.append((np.array([o.X(), o.Y()]), ci.Radius(), abs(abs(t1 - t0) - 2 * math.pi) < 1e-6,
                                      pts[len(pts) // 2]))

    for name in ("VCompound", "OutLineVCompound"):
        edges(getattr(hl, name)(), v.visible, circles=name == "VCompound")
    edges(hl.Rg1LineVCompound(), v.smooth)
    if hidden:
        for name in ("HCompound", "OutLineHCompound"):
            edges(getattr(hl, name)(), v.hidden)
    return v


def project_mesh(mesh, key) -> View2D:
    """Maillage (scan…) : silhouette seulement."""
    from .sketch import Plane, projection_on_plane
    d, up, right = _basis(key)
    pl = Plane(np.zeros(3), right, up)
    v = View2D(key)
    for poly in projection_on_plane(mesh, pl):
        P = np.asarray(poly, float)
        if len(P) > 2 and not np.allclose(P[0], P[-1]):
            P = np.vstack([P, P[:1]])
        v.visible.append(P)
    return v


def views_of(obj, keys, hidden=True) -> dict:
    out = {}
    shape = None
    if obj.source_brep is not None:
        from .cadsolid import transform
        shape = transform(obj.source_brep, obj.matrix() if obj.has_transform() else None)
    for k in keys:
        out[k] = project_shape(shape, k, hidden and k != "iso") if shape is not None else \
            project_mesh(obj.world_mesh(), k)
    return out


# ====================================================================== feuille
class Sheet:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.prims = []

    def line(self, a, b, style="thin"):
        self.prims.append(("line", np.asarray(a, float), np.asarray(b, float), style))

    def poly(self, pts, style):
        self.prims.append(("poly", np.asarray(pts, float), style))

    def text(self, p, s, size=3.5, align="c", angle=0.0):
        self.prims.append(("text", np.asarray(p, float), str(s), float(size), align, float(angle)))

    def arrow(self, tip, direction):
        d = np.asarray(direction, float)
        self.prims.append(("arrow", np.asarray(tip, float), d / max(np.linalg.norm(d), 1e-12)))

    def dim(self, a, b, normal, offset, text):
        """Cote linéaire entre a et b (feuille, mm), ligne de cote décalée de `offset` selon normal."""
        a, b, n = (np.asarray(x, float) for x in (a, b, normal))
        n = n / np.linalg.norm(n)
        a2, b2 = a + n * offset, b + n * offset
        self.line(a + n * 1.5, a2 + n * 2, "thin")
        self.line(b + n * 1.5, b2 + n * 2, "thin")
        self.line(a2, b2, "thin")
        u = (b2 - a2) / max(np.linalg.norm(b2 - a2), 1e-9)
        self.arrow(a2, -u)
        self.arrow(b2, u)
        ang = math.degrees(math.atan2(-u[1], u[0]))
        if ang > 90.1 or ang < -89.9:
            ang += 180
        self.text((a2 + b2) / 2 + n * 2.2, text, 3.5, "c", ang)


def _place(sheet, v: View2D, s, origin, flip_y=True, style_vis="visible"):
    """Dessine la vue : point de vue (x, y) -> feuille origin + s·(x - xmin, ymax - y)."""
    lo, hi = v.bounds()

    def T(P):
        P = np.asarray(P, float)
        return np.column_stack([origin[0] + s * (P[:, 0] - lo[0]), origin[1] + s * (hi[1] - P[:, 1])])

    for pl in v.hidden:
        sheet.poly(T(pl), "hidden")
    for pl in v.smooth:
        sheet.poly(T(pl), "thin")
    for pl in v.visible:
        sheet.poly(T(pl), style_vis)
    return T


def build_sheet(obj, views: dict, fmt_name="A3 paysage", scale=None, title="", author="", material="",
                mass_g=None, dims=True, holes=True) -> tuple:
    """Renvoie (feuille, échelle retenue, notes)."""
    W, H = SHEETS[fmt_name]
    sh = Sheet(W, H)
    notes = []
    # cadre (ISO 5457 : 20 mm à gauche, 10 ailleurs) et cartouche
    fx0, fy0, fx1, fy1 = 20.0, 10.0, W - 10.0, H - 10.0
    sh.poly([(fx0, fy0), (fx1, fy0), (fx1, fy1), (fx0, fy1), (fx0, fy0)], "frame")
    tb_w, tb_h = 180.0, 42.0
    tx0, ty0 = fx1 - tb_w, fy1 - tb_h
    # zone de dessin
    gap = 26.0
    keys = [k for k in ("face", "dessus", "gauche") if k in views]
    size = {k: (lambda b: b[1] - b[0])(views[k].bounds()) for k in views}
    wF = size.get("face", np.zeros(2))[0]
    hF = size.get("face", np.zeros(2))[1]
    wL = size.get("gauche", np.zeros(2))[0] if "gauche" in views else 0.0
    hT = size.get("dessus", np.zeros(2))[1] if "dessus" in views else 0.0
    if "face" not in views:                       # vue de face indispensable à la mise en page
        raise ValueError("la vue de face est nécessaire")
    avail_w = (fx1 - fx0) - 24 - 12 - (gap if wL else 0)
    avail_h = (fy1 - fy0) - 2 * 12 - (gap if hT else 0) - 8
    if scale is None:
        def clear_of_title(sc):                      # la vue de dessus ne doit pas chevaucher le cartouche
            bottom = fy0 + 14 + (hF + hT) * sc + (gap if hT else 0) + 10
            return bottom <= ty0 or fx0 + 24 + max(wF * sc, 0) + 10 <= tx0
        fits = [s for s in SCALES if (wF + wL) * s <= avail_w and (hF + hT) * s <= avail_h and clear_of_title(s)]
        scale = fits[0] if fits else SCALES[-1]
    s = scale
    if (wF + wL) * s > avail_w + 1e-6 or (hF + hT) * s > avail_h + 1e-6:
        notes.append("les vues dépassent du cadre à cette échelle")
    x0 = fx0 + 24
    y0 = fy0 + 14
    placed = {}
    placed["face"] = (x0, y0)
    if "gauche" in views:
        placed["gauche"] = (x0 + wF * s + gap, y0)
    if "dessus" in views:
        placed["dessus"] = (x0, y0 + hF * s + gap)
    T = {}
    for k in keys:
        T[k] = _place(sh, views[k], s, placed[k])
        sh.text((placed[k][0] + size[k][0] * s / 2, placed[k][1] - 4.5), VIEW_NAMES[k], 3.0, "c")
    # vue isométrique : coin libre (à droite de la vue de dessus, au-dessus du cartouche)
    if "iso" in views:
        iw, ih = size["iso"]
        rx0 = x0 + max(wF * s + gap, 0) if "gauche" not in views else placed["gauche"][0]
        ry0 = (placed["gauche"][1] + size["gauche"][1] * s + gap) if "gauche" in views else y0
        free_w, free_h = fx1 - 8 - rx0, ty0 - 8 - ry0
        si = min(s, free_w / max(iw, 1e-9), free_h / max(ih, 1e-9))
        si = next((x for x in SCALES if x <= si), SCALES[-1])
        if si * iw > 5 and si * ih > 5 and free_w > 20 and free_h > 20:
            org = (rx0 + (free_w - iw * si) / 2, ry0 + (free_h - ih * si) / 2)
            _place(sh, views["iso"], si, org)
            sh.text((org[0] + iw * si / 2, org[1] - 4.5), VIEW_NAMES["iso"] + (f" ({scale_label(si)})" if si != s
                                                                                 else ""), 3.0, "c")
        else:
            notes.append("pas de place pour la vue isométrique")
    # cotes
    if dims:
        for k in keys:
            lo, hi = views[k].bounds()
            ox, oy = placed[k]
            wv, hv = (hi - lo) * s
            if k == "face":
                sh.dim((ox, oy + hv), (ox + wv, oy + hv), (0, 1), 8, fmt(hi[0] - lo[0]))
                sh.dim((ox + wv, oy + hv), (ox + wv, oy), (1, 0), 8, fmt(hi[1] - lo[1]))
            elif k == "dessus":
                sh.dim((ox + wv, oy + hv), (ox + wv, oy), (1, 0), 8, fmt(hi[1] - lo[1]))
            elif k == "gauche" and "dessus" not in views:
                sh.dim((ox, oy + hv), (ox + wv, oy + hv), (0, 1), 8, fmt(hi[0] - lo[0]))
    if holes:
        for k in keys:
            _annotate_circles(sh, views[k], T[k], s)
    # cartouche
    cols = [tx0, tx0 + 60, tx0 + 120, fx1]
    rows = [ty0, ty0 + 14, ty0 + 24, ty0 + 33, fy1]
    sh.poly([(tx0, ty0), (fx1, ty0), (fx1, fy1), (tx0, fy1), (tx0, ty0)], "frame")
    for y in rows[1:-1]:
        sh.line((tx0, y), (fx1, y), "thin")
    for x in cols[1:-1]:
        sh.line((x, rows[1]), (x, fy1), "thin")
    sh.text((tx0 + 3, ty0 + 9), title or obj.name, 6.0, "l")
    sh.text((fx1 - 3, ty0 + 9), "Atlas-Fab", 3.5, "r")

    def cell(ci, ri, label, value):
        x, y = cols[ci] + 2, rows[ri] + 1.5
        sh.text((x, y + 2.2), label, 2.0, "l")
        sh.text((x, y + 6.4), value, 3.2, "l")

    cell(0, 1, "Pièce", obj.name[:28])
    cell(1, 1, "Matière", material or "—")
    cell(2, 1, "Masse", f"{fmt(mass_g)} g" if mass_g is not None else "—")
    cell(0, 2, "Échelle", scale_label(s))
    cell(1, 2, "Format", fmt_name.split()[0])
    cell(2, 2, "Date", f"{_dt.date.today():%d/%m/%Y}")
    cell(0, 3, "Dessiné par", author or "—")
    cell(1, 3, "Tolérances générales", "ISO 2768-m · cotes en mm")
    # symbole de projection européenne (cône tronqué : vue de face + vue de gauche)
    cx, cy = cols[2] + 20, rows[3] + 4.5
    sh.poly([(cx - 9, cy - 2.5), (cx - 1, cy - 1.2), (cx - 1, cy + 1.2), (cx - 9, cy + 2.5), (cx - 9, cy - 2.5)],
            "thin")
    for rr in (2.5, 1.2):
        sh.poly([(cx + 5 + rr * math.cos(t), cy + rr * math.sin(t)) for t in np.linspace(0, 2 * math.pi, 25)],
                "thin")
    sh.line((cx - 11, cy), (cx + 9, cy), "axis")
    return sh, s, notes


def _annotate_circles(sh, view, T, s, max_labels=10):
    """Perçages : croix d'axes, un repère par groupe (« 4 × Ø6,6 / Ø11 » pour un lamage) ; congés : « 2 × R5 »."""
    full = [(c, r) for c, r, f, _m in view.circles if f]
    arcs = [(c, r, m) for c, r, f, m in view.circles if not f]
    # groupes concentriques
    centers = []
    for c, r in full:
        for g in centers:
            if np.linalg.norm(g[0] - c) < 1e-3:
                if all(abs(r - x) > 1e-3 for x in g[1]):
                    g[1].append(r)
                break
        else:
            centers.append([c, [r]])
    sigs = {}
    for c, rs in centers:
        sigs.setdefault(tuple(sorted(round(x, 3) for x in rs)), []).append(c)
    n = 0
    for rs, cs in sorted(sigs.items(), key=lambda t: -max(t[0])):
        for c in cs:                                          # croix d'axes de chaque trou
            cc = T(np.array([c]))[0]
            R = max(rs) * s
            if R < 0.6:
                continue
            sh.line(cc - (R + 2, 0), cc + (R + 2, 0), "axis")
            sh.line(cc - (0, R + 2), cc + (0, R + 2), "axis")
        if n >= max_labels:
            continue
        c = min(cs, key=lambda q: (q[1], q[0]))               # repère sur le trou le plus bas à gauche
        cc = T(np.array([c]))[0]
        R = min(rs) * s
        d45 = np.array([math.cos(math.radians(-45)), math.sin(math.radians(-45))])
        p1 = cc + d45 * R
        p2 = cc + d45 * (max(rs) * s + 7)
        label = (f"{len(cs)} × " if len(cs) > 1 else "") + " / ".join(f"Ø{fmt(2 * r)}" for r in rs)
        sh.arrow(p1, -d45)
        sh.line(p1, p2, "thin")
        sh.line(p2, p2 + (len(label) * 2.1 + 1, 0), "thin")
        sh.text(p2 + (1, -1.6), label, 3.2, "l")
        n += 1
    # arcs (congés, arrondis) : un repère par rayon
    by_r = {}
    for c, r, m in arcs:
        by_r.setdefault(round(r, 3), []).append((c, m))
    for r, lst in sorted(by_r.items(), key=lambda t: -t[0]):
        if n >= max_labels or r * s < 0.8:
            continue
        c, m = lst[0]
        cc, mm_ = T(np.array([c, m]))
        u = mm_ - cc
        if np.linalg.norm(u) < 1e-9:
            continue
        u = u / np.linalg.norm(u)
        p2 = mm_ + u * 6
        label = (f"{len(lst)} × " if len(lst) > 1 else "") + f"R{fmt(r)}"
        sh.arrow(mm_, -u)
        sh.line(mm_, p2, "thin")
        right = u[0] >= 0
        sh.line(p2, p2 + ((1 if right else -1) * (len(label) * 2.1 + 1), 0), "thin")
        sh.text(p2 + ((1 if right else -1), -1.6), label, 3.2, "l" if right else "r")
        n += 1


# ====================================================================== rendu
STYLES = {"visible": (0.5, "solid"), "hidden": (0.25, "dash"), "thin": (0.18, "solid"),
          "axis": (0.18, "dashdot"), "frame": (0.5, "solid")}


def paint(sheet: Sheet, painter, px_per_mm: float, color_bg=None):
    """Dessine la feuille avec un QPainter (PDF ou image)."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QBrush, QColor, QFont, QPainterPath, QPen, QPolygonF
    k = px_per_mm
    if color_bg is not None:
        painter.fillRect(QRectF(0, 0, sheet.w * k, sheet.h * k), QColor(color_bg))
    painter.setRenderHint(painter.RenderHint.Antialiasing, True)
    black = QColor("#000")
    pens = {}
    for name, (wmm, dash) in STYLES.items():
        pen = QPen(black, max(wmm * k, 0.6))
        pen.setCapStyle(Qt.RoundCap)
        if dash == "dash":
            pen.setDashPattern([3.0 / wmm, 1.5 / wmm])
        elif dash == "dashdot":
            pen.setDashPattern([8.0 / wmm, 1.5 / wmm, 0.6 / wmm, 1.5 / wmm])
        pens[name] = pen
    for p in sheet.prims:
        kind = p[0]
        if kind == "line":
            painter.setPen(pens[p[3]])
            painter.drawLine(QPointF(*(p[1] * k)), QPointF(*(p[2] * k)))
        elif kind == "poly":
            painter.setPen(pens[p[2]])
            path = QPainterPath(QPointF(*(p[1][0] * k)))
            for q in p[1][1:]:
                path.lineTo(QPointF(*(q * k)))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)
        elif kind == "arrow":
            tip, d = p[1], p[2]
            n = np.array([-d[1], d[0]])
            a = tip - d * 2.8 + n * 0.55
            b = tip - d * 2.8 - n * 0.55
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(black))
            painter.drawPolygon(QPolygonF([QPointF(*(tip * k)), QPointF(*(a * k)), QPointF(*(b * k))]))
            painter.setBrush(Qt.NoBrush)
        elif kind == "text":
            pos, txt, size, align, ang = p[1], p[2], p[3], p[4], p[5]
            if not txt:
                continue
            f = QFont("Arial")
            f.setPixelSize(max(1, int(round(size * k))))
            painter.setFont(f)
            painter.setPen(black)
            painter.save()
            painter.translate(QPointF(*(pos * k)))
            painter.rotate(-ang)
            fm = painter.fontMetrics()
            w = fm.horizontalAdvance(txt)
            x = {"l": 0, "c": -w / 2, "r": -w}[align]
            painter.drawText(QPointF(x, 0), txt)
            painter.restore()


def write_pdf(sheet: Sheet, path: str, title: str = ""):
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter
    from PySide6.QtCore import QSizeF
    pdf = QPdfWriter(path)
    size = QPageSize(QSizeF(sheet.w, sheet.h), QPageSize.Millimeter, "", QPageSize.ExactMatch)
    pdf.setPageLayout(QPageLayout(size, QPageLayout.Portrait, QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter))
    pdf.setResolution(600)
    pdf.setTitle(title)
    pdf.setCreator("Atlas-Fab")
    p = QPainter(pdf)
    paint(sheet, p, pdf.resolution() / 25.4)
    p.end()


def render_image(sheet: Sheet, width_px: int):
    from PySide6.QtGui import QImage, QPainter
    k = width_px / sheet.w
    img = QImage(int(width_px), int(sheet.h * k), QImage.Format_RGB32)
    img.fill(0xFFFFFF)
    p = QPainter(img)
    paint(sheet, p, k)
    p.end()
    return img


def dxf_items(sheet: Sheet) -> list:
    """Feuille -> éléments DXF (y vers le haut, calques par style)."""
    H = sheet.h
    lay = {"visible": "0", "hidden": "CACHEES", "thin": "COTES", "axis": "AXES", "frame": "CADRE"}

    def F(q):
        return np.array([q[0], H - q[1]])
    items = []
    for p in sheet.prims:
        if p[0] == "line":
            items.append(("line", F(p[1]), F(p[2]), lay[p[3]]))
        elif p[0] == "poly":
            pts = [F(q) for q in p[1]]
            if len(pts) == 2:
                items.append(("line", pts[0], pts[1], lay[p[2]]))
            else:
                items.append(("poly", pts, False, lay[p[2]]))
        elif p[0] == "arrow":
            tip, d = p[1], p[2]
            n = np.array([-d[1], d[0]])
            a, b = tip - d * 2.8 + n * 0.55, tip - d * 2.8 - n * 0.55
            items.append(("poly", [F(tip), F(a), F(b), F(tip)], True, "COTES"))
        elif p[0] == "text" and p[2]:
            pos, txt, size, align, ang = p[1], p[2], p[3], p[4], p[5]
            w = 0.6 * size * len(txt)
            dx = {"l": 0.0, "c": -w / 2, "r": -w}[align]
            u = np.array([math.cos(math.radians(ang)), -math.sin(math.radians(ang))])
            items.append(("text", F(pos + u * dx), txt, size * 0.75, ang, "COTES"))
    return items
