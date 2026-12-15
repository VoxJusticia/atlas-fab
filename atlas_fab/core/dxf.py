"""Lecture / écriture DXF (ASCII), sans dépendance externe.

Lecture : LINE, CIRCLE, ARC, LWPOLYLINE et POLYLINE (avec arrondis « bulge »), SPLINE (points de passage ou
points de contrôle), ELLIPSE, POINT, TEXT / MTEXT, et les blocs (INSERT : position, échelle, rotation).
Unités : $INSUNITS (pouces, cm, m… convertis en mm). Repère : le plan XY du dessin.
Écriture : DXF R12 (lu par tous les logiciels) : LINE, CIRCLE, ARC, POLYLINE, POINT, TEXT ; calques
« 0 » (géométrie), « CONSTRUCTION » et « REFERENCE »."""
from __future__ import annotations

import math

import numpy as np

UNITS_TO_MM = {0: 1.0, 1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0, 8: 0.0254, 9: 0.0254, 10: 914.4,
               12: 1e-6, 13: 1e-3, 14: 100.0}


class DxfError(ValueError):
    pass


# ====================================================================== lecture
def _pairs(text: str):
    lines = text.splitlines()
    if len(lines) % 2:
        lines.append("")
    for i in range(0, len(lines) - 1, 2):
        try:
            code = int(lines[i].strip())
        except ValueError:
            raise DxfError(f"fichier DXF illisible (ligne {i + 1}) — un DXF binaire n'est pas pris en charge") from None
        yield code, lines[i + 1].strip()


def _read_text(path) -> str:
    raw = open(path, "rb").read()
    if raw.startswith(b"AutoCAD Binary DXF"):
        raise DxfError("DXF binaire non pris en charge : enregistrez-le en DXF ASCII")
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def _sections(pairs):
    """{nom de section: [(code, valeur), …]}"""
    out, cur, name, expect = {}, None, None, False
    for code, val in pairs:
        if code == 0 and val == "SECTION":
            cur, expect = [], True
            continue
        if expect and code == 2:
            name, expect = val, False
            continue
        if code == 0 and val == "ENDSEC":
            if name:
                out[name] = cur
            cur, name = None, None
            continue
        if cur is not None:
            cur.append((code, val))
    return out


def _entities(pairs):
    """Découpe une liste de paires en entités : [(type, [(code, valeur), …])]."""
    ents, cur = [], None
    for code, val in pairs:
        if code == 0:
            if cur is not None:
                ents.append(cur)
            cur = (val, [])
        elif cur is not None:
            cur[1].append((code, val))
    if cur is not None:
        ents.append(cur)
    return ents


def _f(d, code, default=0.0):
    for c, v in d:
        if c == code:
            try:
                return float(v)
            except ValueError:
                return default
    return default


def _s(d, code, default=""):
    for c, v in d:
        if c == code:
            return v
    return default


def _all(d, code):
    out = []
    for c, v in d:
        if c == code:
            try:
                out.append(float(v))
            except ValueError:
                pass
    return out


def _bulge_arc(a, b, bulge):
    """Arc d'un segment de polyligne à arrondi : (centre, rayon, angle départ, angle fin) en sens trigo."""
    theta = 4 * math.atan(bulge)
    chord = b - a
    L = float(np.linalg.norm(chord))
    if L < 1e-12:
        return None
    r = L / (2 * abs(math.sin(theta / 2)))
    mid = (a + b) / 2
    n = np.array([-chord[1], chord[0]]) / L            # à gauche de a -> b
    c = mid + n * (L / 2) / math.tan(theta / 2)
    a0, a1 = math.atan2(a[1] - c[1], a[0] - c[0]), math.atan2(b[1] - c[1], b[0] - c[0])
    if bulge < 0:
        a0, a1 = a1, a0
    return c, r, a0, a1


def _bspline(ctrl, knots, degree, weights=None, n=64):
    from scipy.interpolate import BSpline
    ctrl = np.asarray(ctrl, float)
    k = int(degree)
    t = np.asarray(knots, float)
    if len(t) != len(ctrl) + k + 1:                    # nœuds absents ou faux : uniformes « clampés »
        inner = max(len(ctrl) - k - 1, 0)
        t = np.concatenate([np.zeros(k + 1), np.linspace(0, 1, inner + 2)[1:-1], np.ones(k + 1)])
    u = np.linspace(t[k], t[len(ctrl)], n)
    if weights is not None and len(weights) == len(ctrl) and not np.allclose(weights, 1):
        w = np.asarray(weights, float)
        num = BSpline(t, ctrl * w[:, None], k)(u)
        den = BSpline(t, w, k)(u)
        return num / den[:, None]
    return BSpline(t, ctrl, k)(u)


def _ocs(d):
    """Repère objet : extrusion (0, 0, -1) = dessin vu de dessous -> X inversé."""
    return -1.0 if _f(d, 230, 1.0) < 0 else 1.0


def _prims_of(kind, d, blocks, xf, depth=0):
    """Primitives 2D (avant transformation de bloc xf : fonction point -> point)."""
    out = []
    sx = _ocs(d)

    def P(x, y):
        return xf(np.array([sx * x, y]))

    if kind == "LINE":
        out.append(("line", P(_f(d, 10), _f(d, 20)), P(_f(d, 11), _f(d, 21))))
    elif kind in ("CIRCLE", "ARC"):
        c = P(_f(d, 10), _f(d, 20))
        r = _f(d, 40) * xf.scale
        if kind == "CIRCLE":
            out.append(("circle", c, r))
        else:
            a0, a1 = _f(d, 50), _f(d, 51)
            if sx < 0:
                a0, a1 = 180 - a1, 180 - a0
            out.append(("arc", c, r, a0 + xf.rot, a1 + xf.rot, xf.mirror))
    elif kind == "POINT":
        out.append(("point", P(_f(d, 10), _f(d, 20))))
    elif kind == "LWPOLYLINE":
        xs, ys = _all(d, 10), _all(d, 20)
        bul = [0.0] * len(xs)
        k = -1
        for c, v in d:                                     # les arrondis suivent chaque sommet
            if c == 10:
                k += 1
            elif c == 42 and 0 <= k < len(bul):
                bul[k] = float(v)
        closed = int(_f(d, 70)) & 1
        out += _poly_prims([P(x, y) for x, y in zip(xs, ys)], [b * sx * (-1 if xf.mirror else 1) for b in bul],
                           closed)
    elif kind == "SPLINE":
        fit = list(zip(_all(d, 11), _all(d, 21)))
        ctrl = list(zip(_all(d, 10), _all(d, 20)))
        closed = int(_f(d, 70)) & 1
        if len(fit) >= 2:
            pts = [P(x, y) for x, y in fit]
        elif len(ctrl) >= 2:
            curve = _bspline(ctrl, _all(d, 40), int(_f(d, 71, 3)), _all(d, 41) or None, n=max(16, 4 * len(ctrl)))
            idx = np.linspace(0, len(curve) - 1, min(len(curve), max(6, 2 * len(ctrl)))).round().astype(int)
            pts = [P(x, y) for x, y in curve[idx]]
        else:
            return out
        out.append(("spline", pts, bool(closed) or np.allclose(pts[0], pts[-1])))
    elif kind == "ELLIPSE":
        c = np.array([_f(d, 10), _f(d, 20)])
        mj = np.array([_f(d, 11), _f(d, 21)])
        ratio = _f(d, 40, 1.0)
        t0, t1 = _f(d, 41, 0.0), _f(d, 42, 2 * math.pi)
        full = abs((t1 - t0) - 2 * math.pi) < 1e-6 or abs(t1 - t0) < 1e-9
        if full:
            out.append(("ellipse", P(*c), P(*(c + mj)), float(np.linalg.norm(mj)) * ratio * xf.scale))
        else:
            if t1 < t0:
                t1 += 2 * math.pi
            mn = np.array([-mj[1], mj[0]]) * ratio
            ts = np.linspace(t0, t1, 25)
            out.append(("spline", [P(*(c + math.cos(t) * mj + math.sin(t) * mn)) for t in ts], False))
    elif kind in ("TEXT", "MTEXT"):
        txt = _s(d, 1)
        if kind == "MTEXT":
            txt = "".join(v for c, v in d if c in (3, 1))
            import re
            txt = re.sub(r"\\[A-Za-z][^;]*;|[{}]|\\P", " ", txt).strip()
        if txt:
            out.append(("text", P(_f(d, 10), _f(d, 20)), txt, _f(d, 40, 2.5) * xf.scale,
                        _f(d, 50) + xf.rot))
    elif kind == "INSERT" and depth < 8:
        name = _s(d, 2)
        blk = blocks.get(name)
        if blk is None:
            return out
        base, ents = blk
        ins = np.array([_f(d, 10), _f(d, 20)])
        scx, scy = _f(d, 41, 1.0), _f(d, 42, 1.0)
        rot = _f(d, 50)
        inner = _Xf(ins, scx, scy, rot, base, xf)
        for k2, d2 in ents:
            out += _prims_of(k2, d2, blocks, inner, depth + 1)
    return out


class _Xf:
    """Transformation de bloc : p -> parent(ins + R(rot) · S · (p - base))."""

    def __init__(self, ins=None, sx=1.0, sy=1.0, rot=0.0, base=None, parent=None):
        self.ins = np.zeros(2) if ins is None else np.asarray(ins, float)
        self.S = np.array([sx, sy])
        a = math.radians(rot)
        self.R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
        self.base = np.zeros(2) if base is None else np.asarray(base, float)
        self.parent = parent
        self.scale = abs(sx) * (parent.scale if parent else 1.0)
        self.rot = rot + (parent.rot if parent else 0.0)
        self.mirror = (sx * sy < 0) != (parent.mirror if parent else False)

    def __call__(self, p):
        q = self.ins + self.R @ (self.S * (np.asarray(p, float) - self.base))
        return self.parent(q) if self.parent else q


def _poly_prims(pts, bulges, closed):
    out = []
    n = len(pts)
    segs = n if closed else n - 1
    for i in range(segs):
        a, b = pts[i], pts[(i + 1) % n]
        bg = bulges[i] if i < len(bulges) else 0.0
        if abs(bg) > 1e-9:
            arc = _bulge_arc(a, b, bg)
            if arc is not None:
                c, r, a0, a1 = arc
                out.append(("arcpts", c, a, b) if bg > 0 else ("arcpts", c, b, a))
                continue
        if np.linalg.norm(b - a) > 1e-12:
            out.append(("line", a, b))
    return out


def read(path) -> tuple[list, float, list]:
    """Primitives 2D en mm, facteur d'unité appliqué, notes. Primitives :
    ("line", a, b) · ("circle", c, r) · ("arcpts", c, début, fin) (sens trigo) · ("spline", pts, fermée) ·
    ("ellipse", c, extrémité du grand axe, petit demi-axe) · ("point", p) · ("text", p, texte, hauteur, angle)."""
    text = _read_text(path)
    secs = _sections(_pairs(text))
    notes = []
    units = 4
    hdr = secs.get("HEADER", [])
    for i, (c, v) in enumerate(hdr):
        if c == 9 and v == "$INSUNITS" and i + 1 < len(hdr):
            try:
                units = int(float(hdr[i + 1][1]))
            except ValueError:
                pass
    k = UNITS_TO_MM.get(units, 1.0)
    if units not in (0, 4):
        notes.append(f"unités du fichier converties en mm (× {k:g})")
    blocks = {}
    cur_name, cur_base, cur = None, None, None
    for kind, d in _entities(secs.get("BLOCKS", [])):
        if kind == "BLOCK":
            cur_name, cur_base, cur = _s(d, 2), np.array([_f(d, 10), _f(d, 20)]), []
        elif kind == "ENDBLK":
            if cur_name is not None:
                blocks[cur_name] = (cur_base, cur)
            cur_name, cur = None, None
        elif cur is not None:
            cur.append((kind, d))
    ents = _entities(secs.get("ENTITIES", []))
    # anciennes POLYLINE + VERTEX + SEQEND
    prims, skipped = [], {}
    i = 0
    root = _Xf()
    while i < len(ents):
        kind, d = ents[i]
        if kind == "POLYLINE":
            pts, bul = [], []
            j = i + 1
            while j < len(ents) and ents[j][0] == "VERTEX":
                vd = ents[j][1]
                pts.append(np.array([_f(vd, 10), _f(vd, 20)]))
                bul.append(_f(vd, 42))
                j += 1
            prims += _poly_prims(pts, bul, int(_f(d, 70)) & 1)
            i = j + 1
            continue
        got = _prims_of(kind, d, blocks, root)
        if not got and kind not in ("SEQEND", "VERTEX", "HATCH", "DIMENSION", "VIEWPORT", "ATTRIB", "ATTDEF"):
            skipped[kind] = skipped.get(kind, 0) + 1
        prims += got
        i += 1
    if skipped:
        notes.append("ignorés : " + ", ".join(f"{n} × {k2}" for k2, n in skipped.items()))
    # arcs (centre, rayon, angles) -> arcs par points ; unités
    out = []
    for p in prims:
        if p[0] == "arc":
            _k, c, r, a0, a1, mirror = p
            q0 = c + r * np.array([math.cos(math.radians(a0)), math.sin(math.radians(a0))])
            q1 = c + r * np.array([math.cos(math.radians(a1)), math.sin(math.radians(a1))])
            p = ("arcpts", c, q1, q0) if mirror else ("arcpts", c, q0, q1)
        out.append(_scale(p, k))
    if not out:
        raise DxfError("aucun élément 2D lisible dans ce DXF")
    return out, k, notes


def _scale(p, k):
    if k == 1.0:
        return p
    kind = p[0]
    if kind == "line":
        return (kind, p[1] * k, p[2] * k)
    if kind == "circle":
        return (kind, p[1] * k, p[2] * k)
    if kind == "arcpts":
        return (kind, p[1] * k, p[2] * k, p[3] * k)
    if kind == "spline":
        return (kind, [q * k for q in p[1]], p[2])
    if kind == "ellipse":
        return (kind, p[1] * k, p[2] * k, p[3] * k)
    if kind == "point":
        return (kind, p[1] * k)
    if kind == "text":
        return (kind, p[1] * k, p[2], p[3] * k, p[4])
    return p


def to_sketch(prims, model, fix: bool = False, construction: bool = False, offset=(0.0, 0.0), tol=1e-6) -> int:
    """Ajoute les primitives au modèle d'esquisse (extrémités communes fusionnées). Renvoie le nombre d'éléments."""
    off = np.asarray(offset, float)
    pid = {}

    def pt(q):
        q = np.asarray(q, float) + off
        key = (round(q[0] / tol), round(q[1] / tol)) if tol > 0 else None
        for kk in ([key] if key else []):
            if kk in pid:
                return pid[kk]
        # tolérance plus large : 1e-4 mm (DXF arrondis)
        for (kx, ky), i in pid.items():
            if abs(kx * tol - q[0]) < 1e-4 and abs(ky * tol - q[1]) < 1e-4:
                return i
        i = model.add_point(q)
        pid[key] = i
        return i

    n = 0
    for p in prims:
        kind = p[0]
        if kind == "line":
            a, b = pt(p[1]), pt(p[2])
            if a != b:
                model.add_line(a, b, construction)
                n += 1
        elif kind == "circle":
            if p[2] > 1e-9:
                model.add_circle(pt(p[1]), float(p[2]), construction)
                n += 1
        elif kind == "arcpts":
            c, a, b = pt(p[1]), pt(p[2]), pt(p[3])
            if a != b:
                model.add_arc(c, a, b, construction)
            else:
                model.add_circle(c, float(np.linalg.norm(np.asarray(p[2]) - np.asarray(p[1]))), construction)
            n += 1
        elif kind == "spline":
            pts = p[1]
            if len(pts) < 2:
                continue
            ids = [pt(q) for q in pts]
            ids = [x for i, x in enumerate(ids) if i == 0 or x != ids[i - 1]]
            if p[2] and ids[0] != ids[-1]:
                ids.append(ids[0])
            if len(ids) == 2:
                model.add_line(ids[0], ids[1], construction)
            elif len(ids) >= 3:
                model.add_ent("spline", construction, pts=ids, p1=ids[0], p2=ids[-1])
            n += 1
        elif kind == "ellipse":
            model.add_ent("ellipse", construction, c=pt(p[1]), p=pt(p[2]), b=float(p[3]))
            n += 1
        elif kind == "point":
            model.add_ent("point", construction, p=pt(p[1]))
            n += 1
        elif kind == "text":
            model.add_ent("text", construction, p=pt(p[1]), text=p[2], height=float(p[3]) or 2.5,
                          font="Arial", angle=float(p[4]))
            n += 1
    if fix:
        for i in set(pid.values()):
            model.add_con("fix", [i], at=model.pts[i].tolist())
    return n


# ====================================================================== écriture
class _W:
    def __init__(self):
        self.out = []

    def g(self, code, val):
        if isinstance(val, float):
            val = f"{val:.6f}".rstrip("0").rstrip(".") if abs(val) < 1e12 else repr(val)
            if val in ("", "-"):
                val = "0"
        self.out.append(f"{code}\n{val}")

    def text(self):
        return "\n".join(self.out) + "\n"


def write(path, items, layers=("0", "CONSTRUCTION", "REFERENCE")):
    """items : liste de ("line", a, b, calque) · ("circle", c, r, calque) · ("arc", c, r, a0°, a1°, calque) ·
    ("poly", pts, fermée, calque) · ("point", p, calque) · ("text", p, texte, hauteur, angle°, calque)."""
    w = _W()
    g = w.g
    g(0, "SECTION"), g(2, "HEADER")
    g(9, "$ACADVER"), g(1, "AC1009")
    g(9, "$INSUNITS"), g(70, 4)
    g(9, "$MEASUREMENT"), g(70, 1)
    g(0, "ENDSEC")
    g(0, "SECTION"), g(2, "TABLES")
    g(0, "TABLE"), g(2, "LTYPE"), g(70, 2)
    g(0, "LTYPE"), g(2, "CONTINUOUS"), g(70, 0), g(3, "Solid line"), g(72, 65), g(73, 0), g(40, 0.0)
    g(0, "LTYPE"), g(2, "DASHED"), g(70, 0), g(3, "__ __ __"), g(72, 65), g(73, 2), g(40, 6.0), g(49, 4.0), g(49, -2.0)
    g(0, "ENDTAB")
    g(0, "TABLE"), g(2, "LAYER"), g(70, len(layers))
    colors = {"0": 7, "CONSTRUCTION": 5, "REFERENCE": 6, "CACHEES": 8, "AXES": 1, "COTES": 3, "CADRE": 7}
    for name in layers:
        g(0, "LAYER"), g(2, name), g(70, 0), g(62, colors.get(name, 7))
        g(6, "DASHED" if name in ("CONSTRUCTION", "CACHEES", "AXES") else "CONTINUOUS")
    g(0, "ENDTAB")
    g(0, "ENDSEC")
    g(0, "SECTION"), g(2, "ENTITIES")
    for it in items:
        kind, lay = it[0], it[-1]
        if kind == "line":
            g(0, "LINE"), g(8, lay)
            g(10, float(it[1][0])), g(20, float(it[1][1])), g(30, 0.0)
            g(11, float(it[2][0])), g(21, float(it[2][1])), g(31, 0.0)
        elif kind == "circle":
            g(0, "CIRCLE"), g(8, lay), g(10, float(it[1][0])), g(20, float(it[1][1])), g(30, 0.0), g(40, float(it[2]))
        elif kind == "arc":
            g(0, "ARC"), g(8, lay), g(10, float(it[1][0])), g(20, float(it[1][1])), g(30, 0.0), g(40, float(it[2]))
            g(50, float(it[3]) % 360), g(51, float(it[4]) % 360)
        elif kind == "poly":
            pts, closed = it[1], it[2]
            if len(pts) < 2:
                continue
            if closed and np.allclose(pts[0], pts[-1]):
                pts = pts[:-1]
            g(0, "POLYLINE"), g(8, lay), g(66, 1), g(10, 0.0), g(20, 0.0), g(30, 0.0), g(70, 1 if closed else 0)
            for q in pts:
                g(0, "VERTEX"), g(8, lay), g(10, float(q[0])), g(20, float(q[1])), g(30, 0.0)
            g(0, "SEQEND"), g(8, lay)
        elif kind == "point":
            g(0, "POINT"), g(8, lay), g(10, float(it[1][0])), g(20, float(it[1][1])), g(30, 0.0)
        elif kind == "text":
            g(0, "TEXT"), g(8, lay), g(10, float(it[1][0])), g(20, float(it[1][1])), g(30, 0.0)
            g(40, float(it[3])), g(1, str(it[2]).replace("\n", " ")), g(50, float(it[4]))
    g(0, "ENDSEC")
    g(0, "EOF")
    with open(path, "w", encoding="cp1252", errors="replace", newline="\r\n") as fh:
        fh.write(w.text())


def sketch_items(model) -> list:
    """Éléments d'esquisse -> items DXF (géométrie exacte pour lignes, cercles, arcs ; polylignes sinon)."""
    items = []
    P = model.pts
    for e in model.ents:
        lay = "REFERENCE" if e.get("ref") else "CONSTRUCTION" if e["construction"] else "0"
        t = e["type"]
        if t == "line":
            items.append(("line", P[e["p1"]], P[e["p2"]], lay))
        elif t == "circle":
            items.append(("circle", P[e["c"]], model.radius(e), lay))
        elif t == "arc":
            a0, sw = model.arc_angles(e)
            items.append(("arc", P[e["c"]], model.radius(e), math.degrees(a0), math.degrees(a0 + sw), lay))
        elif t == "point":
            items.append(("point", P[e["p"]], lay))
        elif t == "text":
            items.append(("text", P[e["p"]], e.get("text", ""), float(e.get("height", 10.0)),
                          float(e.get("angle", 0.0)), lay))
        else:                                           # spline, ellipse, contour, polygones de texte
            for pl in model.polylines(e):
                closed = len(pl) > 2 and np.allclose(pl[0], pl[-1])
                items.append(("poly", np.asarray(pl), closed, lay))
    return items
