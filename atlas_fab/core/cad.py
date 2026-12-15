"""Atelier CAO : esquisses paramétriques 2D (contraintes + cotes, solveur) et fonctions volumiques.

Modèle d'esquisse
-----------------
- points : id -> (x, y) en mm dans le repère du plan de l'esquisse ;
- entités : ligne (p1, p2), arc (centre, p1, p2 ; sens trigonométrique de p1 vers p2), cercle (centre,
  rayon r), point isolé ; chaque entité peut être « de construction » (référence, hors profil) ;
- contraintes : géométriques (coïncident, horizontal, vertical, parallèle, perpendiculaire, égal, tangent,
  point sur objet, milieu, concentrique, symétrique, fixe) et cotes (distance, distance horizontale /
  verticale, longueur, rayon, diamètre, angle).

Solveur : moindres carrés (scipy) sur les coordonnées des points et les rayons des cercles. On cherche
la configuration la plus proche de l'état courant qui respecte toutes les contraintes (une esquisse sous-
contrainte ne « saute » donc pas). Le nombre de degrés de liberté restants est calculé à partir du rang
de la jacobienne des contraintes.

Profils : boucles fermées formées par les lignes / arcs (hors construction) reliés par leurs extrémités,
plus les cercles. Les boucles imbriquées font des trous (règle pair-impair).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

import numpy as np

from .sketch import EXTRUDE_DIRS, Plane, extrude as _extrude, revolve as _revolve, REV_AXES

TOL = 0.01          # mm : tolérance de tessellation des arcs

GEOM_CONS = {
    "coincident": "Coïncident", "horizontal": "Horizontal", "vertical": "Vertical", "parallel": "Parallèle",
    "perpendicular": "Perpendiculaire", "equal": "Égal", "tangent": "Tangent", "on": "Point sur objet",
    "midpoint": "Milieu", "concentric": "Concentrique", "symmetric": "Symétrique", "fix": "Fixe",
}
DIM_CONS = {
    "distance": "Distance (alignée)", "hdistance": "Distance horizontale", "vdistance": "Distance verticale",
    "pdistance": "Distance perpendiculaire", "ldistance": "Distance entre lignes",
    "cdistance": "Entre centres", "length": "Longueur", "radius": "Rayon", "diameter": "Diamètre",
    "angle": "Angle",
}
GLYPH = {"coincident": "●", "horizontal": "H", "vertical": "V", "parallel": "∥", "perpendicular": "⊥",
         "equal": "=", "tangent": "T", "on": "∈", "midpoint": "M", "concentric": "◎", "symmetric": "⇹",
         "fix": "⚓"}


def _segs(r: float, sweep: float = 2 * np.pi) -> int:
    r = max(abs(r), 1e-6)
    n = np.pi / np.arccos(max(1 - TOL / r, -1.0))
    return int(np.clip(np.ceil(n * sweep / (2 * np.pi)), 8 if sweep < 2 * np.pi else 24, 720))


def _area(P) -> float:
    P = np.asarray(P, float)
    return float(np.sum(P[:, 0] * np.roll(P[:, 1], -1) - np.roll(P[:, 0], -1) * P[:, 1]) / 2)


_CONTOUR_CACHE: dict = {}
_CURVE_CACHE: dict = {}


def text_outline(text: str, font: str = "Segoe UI", height: float = 10.0, bold: bool = False) -> list:
    """Contours (mm) d'un texte : hauteur des majuscules = height, point d'ancrage bas-gauche en (0, 0)."""
    from PySide6.QtGui import QFont, QPainterPath
    if not text.strip():
        return []
    f = QFont(font)
    f.setPixelSize(1000)
    f.setBold(bool(bold))
    path = QPainterPath()
    path.addText(0, 0, f, text)
    ref = QPainterPath()
    ref.addText(0, 0, f, "H")
    cap = max(-ref.boundingRect().top(), 1e-9)
    k = float(height) / cap
    out = []
    for poly in path.toSubpathPolygons():
        q = np.array([(pt.x() * k, -pt.y() * k) for pt in poly], float)
        if len(q) > 2 and np.allclose(q[0], q[-1]):
            q = q[:-1]
        if len(q) >= 3 and abs(_area(q)) > 1e-9:
            out.append(q)
    if out:
        lo = np.vstack(out).min(0)
        out = [q - np.array([lo[0], 0.0]) for q in out]
    return out


def contour_polygon(e) -> np.ndarray:
    """Polygone du contour décalé (coins arrondis, décalage 2D exact)."""
    off = float(e.get("offset", 0.0))
    base = e["base"]
    key = (id(base), len(base), off)
    hit = _CONTOUR_CACHE.get(key)
    if hit is not None and hit[0] is base:
        return hit[1]
    P = np.asarray(base, float)
    if abs(off) < 1e-12:
        Q = P
    else:
        import manifold3d as m3
        cs = m3.CrossSection([P], m3.FillRule.EvenOdd)
        n = max(32, int(np.ceil(np.pi / np.arccos(max(1 - TOL / max(abs(off), 1e-6), -1.0)))) * 2)
        polys = [np.asarray(q, float) for q in cs.offset(off, m3.JoinType.Round, 2.0, n).to_polygons()]
        if not polys:
            raise ValueError("Décalage trop grand : le contour disparaît.")
        Q = max(polys, key=lambda q: abs(_area(q)))
        if _area(Q) < 0:
            Q = Q[::-1]
    if len(_CONTOUR_CACHE) > 64:
        _CONTOUR_CACHE.clear()
    _CONTOUR_CACHE[key] = (base, Q)
    return Q


def rest2_count(edges, model) -> int:
    """Nombre de tracés ouverts (composantes) parmi des arêtes restantes."""
    pts = {}
    for e in edges:
        pts.setdefault(e["p1"], []).append(e["p2"])
        pts.setdefault(e["p2"], []).append(e["p1"])
    seen, n = set(), 0
    for p in pts:
        if p in seen:
            continue
        n += 1
        stack = [p]
        while stack:
            q = stack.pop()
            if q not in seen:
                seen.add(q)
                stack.extend(pts[q])
    return n


def regions(polys):
    """Surface du profil, règle « CAO » : une boucle entièrement à l'intérieur d'une autre est un trou
    (une île dans un trou redevient pleine…), des boucles qui se chevauchent seulement se réunissent.
    Profondeur d'une boucle = nombre de boucles qui la contiennent entièrement ; surface =
    N0 − N1 + N2 − … où Nk est la réunion des boucles de profondeur k."""
    import manifold3d as m3
    cs = []
    for p in polys:
        p = np.asarray(p, float)
        if _area(p) < 0:
            p = p[::-1]
        cs.append(m3.CrossSection([p], m3.FillRule.NonZero))
    areas = [c.area() for c in cs]
    depth = []
    for i, ci in enumerate(cs):
        k = 0
        for j, cj in enumerate(cs):
            if i != j and areas[j] > areas[i] and (ci - cj).area() < 1e-9 * max(areas[i], 1e-12) + 1e-9:
                k += 1
        depth.append(k)
    out = m3.CrossSection()
    for k in sorted(set(depth)):
        level = m3.CrossSection()
        for c, d in zip(cs, depth):
            if d == k:
                level = level + c
        out = out + level if k % 2 == 0 else out - level
    return out


def contour_ray(poly, angle_deg: float, origin=(0.0, 0.0), smooth: float = 8.0):
    """Point où le rayon issu de `origin` à `angle_deg` sort du contour (dernier croisement) et normale
    extérieure, moyennée sur les segments à moins de `smooth` mm (règle du générateur de moule)."""
    d = np.array([np.cos(np.radians(angle_deg)), np.sin(np.radians(angle_deg))])
    o = np.asarray(origin, float)
    A = np.asarray(poly, float)
    B = np.roll(A, -1, axis=0)
    best = None
    for a, b in zip(A, B):
        ex, ey = b - a
        den = d[0] * ey - d[1] * ex
        if abs(den) < 1e-12:
            continue
        t = ((a[0] - o[0]) * ey - (a[1] - o[1]) * ex) / den
        u = ((a[0] - o[0]) * d[1] - (a[1] - o[1]) * d[0]) / den
        if t > 0 and 0 <= u <= 1 and (best is None or t > best[0]):
            best = (t, o + t * d)
    if best is None:
        raise ValueError(f"Le rayon à {angle_deg:g}° ne coupe pas le contour.")
    pt = best[1]
    mid = (A + B) / 2
    near = np.hypot(*(mid - pt).T) <= smooth
    n = np.array([np.sum(B[near, 1] - A[near, 1]), np.sum(-(B[near, 0] - A[near, 0]))])
    n = n / (np.linalg.norm(n) or 1.0)
    if n @ d < 0:
        n = -n
    return pt, n


def contour_samples(poly, step: float = 0.5):
    """Points régulièrement espacés le long d'un contour fermé : (points, longueur de chaque pas)."""
    A = np.asarray(poly, float)
    B = np.roll(A, -1, axis=0)
    out, dl = [], []
    for a, b in zip(A, B):
        seg = float(np.hypot(*(b - a)))
        k = max(1, int(np.ceil(seg / step)))
        for i in range(k):
            out.append(a + (i / k) * (b - a))
            dl.append(seg / k)
    return np.array(out), np.array(dl)


@dataclass
class SketchModel:
    pts: dict = field(default_factory=dict)       # id -> np.array([x, y])
    ents: list = field(default_factory=list)      # dicts
    cons: list = field(default_factory=list)      # dicts
    next_id: int = 1
    fixed_pts: dict = field(default_factory=dict)  # points des références projetées : id -> [x, y] (fixes)

    # ------------------------------------------------------------ construction
    def _nid(self) -> int:
        i = self.next_id
        self.next_id += 1
        return i

    def add_point(self, xy) -> int:
        i = self._nid()
        self.pts[i] = np.array(xy, float)
        return i

    def add_ent(self, kind: str, construction: bool = False, **kw) -> dict:
        e = dict(id=self._nid(), type=kind, construction=bool(construction), **kw)
        self.ents.append(e)
        return e

    def add_line(self, a, b, construction=False) -> dict:
        pa = a if isinstance(a, (int, np.integer)) else self.add_point(a)
        pb = b if isinstance(b, (int, np.integer)) else self.add_point(b)
        return self.add_ent("line", construction, p1=int(pa), p2=int(pb))

    def add_circle(self, c, r, construction=False) -> dict:
        pc = c if isinstance(c, (int, np.integer)) else self.add_point(c)
        return self.add_ent("circle", construction, c=int(pc), r=float(r))

    def add_arc(self, c, p1, p2, construction=False) -> dict:
        ids = [x if isinstance(x, (int, np.integer)) else self.add_point(x) for x in (c, p1, p2)]
        return self.add_ent("arc", construction, c=int(ids[0]), p1=int(ids[1]), p2=int(ids[2]))

    def add_contour(self, pts, offset: float = 0.0, construction=False, source: str = "") -> dict:
        """Contour fixe tiré d'une pièce (section ou silhouette), décalé de `offset` (mm, + = vers l'extérieur,
        coins arrondis). Il ne bouge pas avec le solveur : c'est une référence exacte, utilisable comme profil."""
        P = np.asarray(pts, float)
        if len(P) > 2 and np.allclose(P[0], P[-1]):
            P = P[:-1]
        if _area(P) < 0:
            P = P[::-1]
        return self.add_ent("contour", construction, base=P.tolist(), offset=float(offset), source=source)

    def add_con(self, kind: str, refs: list, value: float | None = None, **kw) -> dict:
        c = dict(id=self._nid(), type=kind, refs=list(refs), value=value, **kw)
        self.cons.append(c)
        return c

    def ent(self, eid):
        return next((e for e in self.ents if e["id"] == eid), None)

    def add_contour_frame(self, contour_id: int, angle_deg: float, smooth: float = 8.0, length: float = 10.0):
        """Repère sur le contour : point fixe P où le rayon (origine, angle) sort du contour et ligne de
        construction fixe P -> P + length·normale. Sert à poser une forme perpendiculaire au contour."""
        e = self.ent(contour_id)
        pt, n = contour_ray(contour_polygon(e), angle_deg, smooth=smooth)
        a = self.add_point(pt)
        b = self.add_point(pt + length * n)
        ln = self.add_line(a, b, construction=True)
        self.add_con("fix", [a], at=pt.tolist())
        self.add_con("fix", [b], at=(pt + length * n).tolist())
        return a, ln

    def add_radial_rect(self, contour_id: int, angle_deg: float, width: float, out: float, inward: float = 0.0,
                        smooth: float = 8.0, construction=False):
        """Rectangle posé sur le contour, perpendiculaire à sa normale au point visé par l'angle :
        largeur `width` (le long du contour), dépasse de `out` vers l'extérieur et rentre de `inward`.
        Entièrement contraint (repère sur contour + cotes), modifiable ensuite par double-clic sur les cotes."""
        pid, axis = self.add_contour_frame(contour_id, angle_deg, smooth)
        P = self.pts[pid]
        Q = self.pts[axis["p2"]]
        n = (Q - P) / np.linalg.norm(Q - P)
        t = np.array([-n[1], n[0]])
        c = [P - inward * n - width / 2 * t, P + out * n - width / 2 * t,
             P + out * n + width / 2 * t, P - inward * n + width / 2 * t]
        ids = [self.add_point(x) for x in c]
        L = [self.add_line(ids[i], ids[(i + 1) % 4], construction) for i in range(4)]
        self.add_con("perpendicular", [L[3]["id"], axis["id"]])
        self.add_con("parallel", [L[0]["id"], axis["id"]])
        self.add_con("parallel", [L[2]["id"], axis["id"]])
        self.add_con("perpendicular", [L[1]["id"], axis["id"]])
        self.add_con("symmetric", [ids[0], ids[3], axis["id"]])
        self.add_con("symmetric", [ids[1], ids[2], axis["id"]])
        self.add_con("length", [L[3]["id"]], width)
        self.add_con("distance", [pid, L[3]["id"]], inward) if inward > 0 else \
            self.add_con("on", [pid, L[3]["id"]])
        self.add_con("length", [L[0]["id"]], out + inward)
        return ids, L

    def pattern_on_contour(self, contour_id: int, diameter: float, pitch: float | None = None,
                           count: int | None = None, rect=None, construction=False):
        """Cercles répartis régulièrement le long du contour (pas ou nombre), uniquement dans le rectangle
        rect = (umin, vmin, umax, vmax) s'il est donné. Même règle que le générateur de moule : longueur utile
        L, n = arrondi(L / pas), un cercle au milieu de chaque tronçon L / n. Centres fixés, diamètre coté."""
        e = self.ent(contour_id)
        S, dl = contour_samples(contour_polygon(e), 0.5)
        if rect is not None:
            u0, v0, u1, v1 = rect
            ok = (S[:, 0] >= u0) & (S[:, 0] <= u1) & (S[:, 1] > v0) & (S[:, 1] < v1)
            S, dl = S[ok], dl[ok]
        total = float(dl.sum())
        if total <= 0:
            raise ValueError("Aucune portion du contour dans la zone autorisée.")
        n = int(count) if count else max(1, int(round(total / pitch)))
        step = total / n
        acc, nxt, out = 0.0, step / 2, []
        for p, d in zip(S, dl):
            acc += d
            if acc >= nxt and len(out) < n:
                out.append(p.copy())
                nxt += step
        made = []
        for c in out:
            pc = self.add_point(c)
            ci = self.add_circle(pc, diameter / 2, construction)
            self.add_con("fix", [pc], at=c.tolist())
            self.add_con("diameter", [ci["id"]], diameter)
            made.append(ci)
        return made

    def copy(self) -> "SketchModel":
        return copy.deepcopy(self)

    # ------------------------------------------------------------ suppression
    def delete(self, ent_ids=(), point_ids=(), con_ids=()):
        ent_ids, point_ids, con_ids = set(ent_ids), set(point_ids), set(con_ids)
        # supprimer un point supprime les entités qui en dépendent
        for e in self.ents:
            if set(self.ent_points(e)) & point_ids:
                ent_ids.add(e["id"])
        self.ents = [e for e in self.ents if e["id"] not in ent_ids]
        used = {p for e in self.ents for p in self.ent_points(e)}
        orphan = {p for p in self.pts if p not in used} - {p for c in self.cons for p in c["refs"]
                                                            if c["type"] == "fix"}
        point_ids |= {p for p in orphan if p not in used}
        for p in point_ids:
            self.pts.pop(p, None)
            self.fixed_pts.pop(p, None)
        alive = set(self.pts) | {e["id"] for e in self.ents}
        self.cons = [c for c in self.cons if c["id"] not in con_ids and all(r in alive for r in c["refs"])]

    @staticmethod
    def ent_points(e) -> list[int]:
        if e["type"] == "line":
            return [e["p1"], e["p2"]]
        if e["type"] == "arc":
            return [e["c"], e["p1"], e["p2"]]
        if e["type"] == "circle":
            return [e["c"]]
        if e["type"] == "contour":
            return []
        if e["type"] == "spline":
            return list(e["pts"])
        if e["type"] == "ellipse":
            return [e["c"], e["p"]]
        return [e["p"]]

    # ------------------------------------------------------------ géométrie
    def radius(self, e) -> float:
        if e["type"] == "circle":
            return float(e["r"])
        return float(np.linalg.norm(self.pts[e["p1"]] - self.pts[e["c"]]))

    def arc_angles(self, e):
        c = self.pts[e["c"]]
        a0 = np.arctan2(*(self.pts[e["p1"]] - c)[::-1])
        a1 = np.arctan2(*(self.pts[e["p2"]] - c)[::-1])
        sweep = (a1 - a0) % (2 * np.pi)
        if sweep < 1e-9:
            sweep = 2 * np.pi
        return a0, sweep

    def polyline(self, e) -> np.ndarray:
        """Points de tracé de l'entité (lignes : 2 points ; arcs / cercles : tessellés)."""
        P = self.pts
        if e["type"] == "line":
            return np.array([P[e["p1"]], P[e["p2"]]])
        if e["type"] == "circle":
            n = _segs(e["r"])
            t = np.linspace(0, 2 * np.pi, n + 1)
            return P[e["c"]] + e["r"] * np.column_stack([np.cos(t), np.sin(t)])
        if e["type"] == "arc":
            a0, sw = self.arc_angles(e)
            r = self.radius(e)
            n = _segs(r, sw)
            t = a0 + np.linspace(0, sw, n + 1)
            pts = P[e["c"]] + r * np.column_stack([np.cos(t), np.sin(t)])
            pts[0], pts[-1] = P[e["p1"]], P[e["p2"]]
            return pts
        if e["type"] == "contour":
            Q = contour_polygon(e)
            return np.vstack([Q, Q[:1]])
        if e["type"] == "spline":
            pts = np.array([P[i] for i in e["pts"]])
            if len(pts) < 3:
                return pts
            key = ("spline", pts.round(9).tobytes())
            hit = _CURVE_CACHE.get(key)
            if hit is None:
                from .cadsolid import spline2d
                L = float(np.sum(np.linalg.norm(np.diff(pts, axis=0), axis=1)))
                _, hit = spline2d(pts, int(np.clip(L / 0.2, 40, 600)))
                hit[0], hit[-1] = pts[0], pts[-1] if np.linalg.norm(pts[0] - pts[-1]) > 1e-9 else pts[0]
                if len(_CURVE_CACHE) > 256:
                    _CURVE_CACHE.clear()
                _CURVE_CACHE[key] = hit
            return hit
        if e["type"] == "ellipse":
            c, q = P[e["c"]], P[e["p"]]
            a = float(np.linalg.norm(q - c))
            d = (q - c) / max(a, 1e-12)
            nrm = np.array([-d[1], d[0]])
            t = np.linspace(0, 2 * np.pi, _segs(max(a, e["b"])) + 1)
            return c + np.outer(a * np.cos(t), d) + np.outer(float(e["b"]) * np.sin(t), nrm)
        if e["type"] == "text":
            polys = self.text_polys(e)
            if not polys:
                return np.array([P[e["p"]]])
            q = np.vstack(polys)
            lo, hi = q.min(0), q.max(0)
            return np.array([lo, (hi[0], lo[1]), hi, (lo[0], hi[1]), lo])
        return np.array([P[e["p"]]])

    def polylines(self, e) -> list:
        """Tracés de l'entité (le texte en a un par contour de lettre)."""
        if e["type"] == "text":
            return [np.vstack([q, q[:1]]) for q in self.text_polys(e)] or [self.polyline(e)]
        return [self.polyline(e)]

    def text_polys(self, e) -> list:
        """Contours des lettres (polygones fermés, mm, repère de l'esquisse), ancrés au point bas-gauche."""
        key = ("text", e.get("text", ""), e.get("font", "Segoe UI"), float(e.get("height", 10.0)),
               bool(e.get("bold", False)))
        base = _CURVE_CACHE.get(key)
        if base is None:
            base = text_outline(*key[1:])
            _CURVE_CACHE[key] = base
        anchor = self.pts[e["p"]]
        ang = np.radians(float(e.get("angle", 0.0)))
        R = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
        return [q @ R.T + anchor for q in base]

    def bounds(self):
        allp = [self.polyline(e) for e in self.ents] or [np.zeros((1, 2))]
        q = np.vstack(allp)
        return q.min(0), q.max(0)

    # ------------------------------------------------------------ solveur
    def _layout(self):
        pids = sorted(self.pts)
        circles = [e for e in self.ents if e["type"] == "circle"]
        idx = {p: 2 * i for i, p in enumerate(pids)}
        ridx = {e["id"]: 2 * len(pids) + k for k, e in enumerate(circles)}
        x = np.concatenate([np.concatenate([self.pts[p] for p in pids]) if pids else np.zeros(0),
                            np.array([e["r"] for e in circles], float)])
        return pids, circles, idx, ridx, x

    def _residual_fn(self, idx, ridx):
        ents = {e["id"]: e for e in self.ents}

        def P(x, p):
            i = idx[p]
            return x[i:i + 2]

        def R(x, e):
            if e["type"] == "circle":
                return x[ridx[e["id"]]]
            return np.linalg.norm(P(x, e["p1"]) - P(x, e["c"]))

        def line(x, e):
            return P(x, e["p1"]), P(x, e["p2"])

        def cross(a, b):
            return a[0] * b[1] - a[1] * b[0]

        cons = list(self.cons)
        arcs = [e for e in self.ents if e["type"] == "arc"]

        fixed = [(p, np.asarray(xy, float)) for p, xy in self.fixed_pts.items() if p in idx]
        locked = [e for e in self.ents if e["type"] == "circle" and e.get("lock_r") is not None]

        def fn(x):
            out = []
            for p, xy in fixed:                              # références projetées : immobiles
                out.extend(P(x, p) - xy)
            for e in locked:
                out.append(R(x, e) - float(e["lock_r"]))
            for e in arcs:                                   # implicite : extrémités à même distance du centre
                c = P(x, e["c"])
                out.append(np.linalg.norm(P(x, e["p2"]) - c) - np.linalg.norm(P(x, e["p1"]) - c))
            for c in cons:
                t, r, v = c["type"], c["refs"], c.get("value")
                try:
                    if t == "coincident":
                        out.extend(P(x, r[0]) - P(x, r[1]))
                    elif t in ("horizontal", "vertical"):
                        if len(r) == 1:
                            a, b = line(x, ents[r[0]])
                        else:
                            a, b = P(x, r[0]), P(x, r[1])
                        out.append((a - b)[1 if t == "horizontal" else 0])
                    elif t in ("parallel", "perpendicular"):
                        a1, b1 = line(x, ents[r[0]])
                        a2, b2 = line(x, ents[r[1]])
                        d1, d2 = b1 - a1, b2 - a2
                        n = max(np.linalg.norm(d1) * np.linalg.norm(d2), 1e-12)
                        out.append((cross(d1, d2) if t == "parallel" else d1 @ d2) / n)
                    elif t == "equal":
                        e1, e2 = ents[r[0]], ents[r[1]]
                        if e1["type"] == "line" and e2["type"] == "line":
                            a1, b1 = line(x, e1)
                            a2, b2 = line(x, e2)
                            out.append(np.linalg.norm(b1 - a1) - np.linalg.norm(b2 - a2))
                        else:
                            out.append(R(x, e1) - R(x, e2))
                    elif t == "tangent":
                        e1, e2 = ents[r[0]], ents[r[1]]
                        if e1["type"] != "line" and e2["type"] == "line":
                            e1, e2 = e2, e1
                        if e1["type"] == "line":
                            a, b = line(x, e1)
                            d = b - a
                            dist = cross(d, P(x, e2["c"]) - a) / max(np.linalg.norm(d), 1e-12)
                            out.append(abs(dist) - R(x, e2))
                        else:
                            dc = np.linalg.norm(P(x, e1["c"]) - P(x, e2["c"]))
                            out.append(dc - abs(R(x, e1) - R(x, e2)) if c.get("inner") else dc - (R(x, e1) + R(x, e2)))
                    elif t == "on":
                        p, e = P(x, r[0]), ents[r[1]]
                        if e["type"] == "line":
                            a, b = line(x, e)
                            d = b - a
                            out.append(cross(d, p - a) / max(np.linalg.norm(d), 1e-12))
                        else:
                            out.append(np.linalg.norm(p - P(x, e["c"])) - R(x, e))
                    elif t == "midpoint":
                        a, b = line(x, ents[r[1]])
                        out.extend(P(x, r[0]) - (a + b) / 2)
                    elif t == "concentric":
                        out.extend(P(x, ents[r[0]]["c"]) - P(x, ents[r[1]]["c"]))
                    elif t == "symmetric":
                        p, q = P(x, r[0]), P(x, r[1])
                        a, b = line(x, ents[r[2]])
                        d = b - a
                        m = (p + q) / 2
                        out.append(cross(d, m - a) / max(np.linalg.norm(d), 1e-12))
                        out.append((q - p) @ d / max(np.linalg.norm(d), 1e-12))
                    elif t == "fix":
                        out.extend(P(x, r[0]) - np.asarray(c["at"], float))
                    elif t == "distance":
                        if len(r) == 2 and r[1] in ents and ents[r[1]]["type"] == "line" and r[0] in idx:
                            a, b = line(x, ents[r[1]])
                            d = b - a
                            out.append(abs(cross(d, P(x, r[0]) - a)) / max(np.linalg.norm(d), 1e-12) - v)
                        else:
                            out.append(np.linalg.norm(P(x, r[0]) - P(x, r[1])) - v)
                    elif t == "pdistance":                   # point - ligne, perpendiculairement
                        a, b = line(x, ents[r[1]])
                        d = b - a
                        out.append(abs(cross(d, P(x, r[0]) - a)) / max(np.linalg.norm(d), 1e-12) - v)
                    elif t == "cdistance":                   # entre les centres de deux cercles / arcs
                        out.append(np.linalg.norm(P(x, ents[r[0]]["c"]) - P(x, ents[r[1]]["c"])) - v)
                    elif t == "ldistance":                   # distance entre deux lignes (parallèles)
                        a1, b1 = line(x, ents[r[0]])
                        a2, b2 = line(x, ents[r[1]])
                        d = b1 - a1
                        m = (a2 + b2) / 2
                        out.append(abs(cross(d, m - a1)) / max(np.linalg.norm(d), 1e-12) - v)
                    elif t in ("hdistance", "vdistance"):
                        k = 0 if t == "hdistance" else 1
                        out.append((P(x, r[1]) - P(x, r[0]))[k] - v)
                    elif t == "length":
                        a, b = line(x, ents[r[0]])
                        out.append(np.linalg.norm(b - a) - v)
                    elif t in ("radius", "diameter"):
                        out.append(R(x, ents[r[0]]) - (v if t == "radius" else v / 2))
                    elif t == "angle":
                        a1, b1 = line(x, ents[r[0]])
                        a2, b2 = line(x, ents[r[1]])
                        d1, d2 = b1 - a1, b2 - a2
                        ang = np.arctan2(cross(d1, d2), d1 @ d2)
                        err = (ang - np.radians(v) + np.pi) % (2 * np.pi) - np.pi
                        out.append(err * max(np.linalg.norm(d1), 1.0))
                except KeyError:
                    continue
            return np.array(out, float)
        return fn

    def solve(self, drag: dict | None = None, with_dof: bool = True) -> dict:
        """Résout les contraintes. drag = {point_id: (x, y)} : points tirés par la souris.
        Renvoie dict(ok, error, dof)."""
        from scipy.optimize import least_squares
        pids, circles, idx, ridx, x0 = self._layout()
        if len(x0) == 0:
            return dict(ok=True, error=0.0, dof=0)
        fn = self._residual_fn(idx, ridx)
        target = x0.copy()
        wd = np.full(len(x0), 1e-3)
        for p, xy in (drag or {}).items():
            if p in idx:
                target[idx[p]:idx[p] + 2] = xy
                wd[idx[p]:idx[p] + 2] = 1.0
        scale = max(float(np.ptp(x0)) if len(x0) else 1.0, 1.0)

        def full(x):
            return np.concatenate([fn(x) * 1e3, wd * (x - target)])

        x = x0.copy()
        if len(fn(x0)) or drag:
            res = least_squares(full, x, method="trf", x_scale=scale, xtol=1e-12, ftol=1e-12, gtol=1e-12,
                                max_nfev=60 if drag else 400)
            x = res.x
            # polissage : contraintes quasi exactes, la régularisation devient négligeable
            wd *= 1e-3
            res = least_squares(full, x, method="trf", xtol=1e-14, ftol=1e-14, gtol=1e-14, max_nfev=200)
            x = res.x
        err = float(np.abs(fn(x)).max(initial=0.0))
        ok = err < 1e-5
        if ok or drag is None:
            self._write(x, pids, circles, idx, ridx)
        dof = self.dof(x, fn) if with_dof else -1
        return dict(ok=ok, error=err, dof=dof)

    def _write(self, x, pids, circles, idx, ridx):
        for p in pids:
            self.pts[p] = x[idx[p]:idx[p] + 2].copy()
        for e in circles:
            e["r"] = float(abs(x[ridx[e["id"]]]))

    def dof(self, x=None, fn=None) -> int:
        if x is None:
            pids, circles, idx, ridx, x = self._layout()
            fn = self._residual_fn(idx, ridx)
        f0 = fn(x)
        if len(f0) == 0:
            return len(x)
        J = np.zeros((len(f0), len(x)))
        h = 1e-6
        for i in range(len(x)):
            xp = x.copy()
            xp[i] += h
            J[:, i] = (fn(xp) - f0) / h
        rank = np.linalg.matrix_rank(J, tol=1e-6)
        return int(len(x) - rank)

    # ------------------------------------------------------------ profils
    def profiles(self):
        """(liste de polygones fermés, liste de messages). Les boucles fermées seulement.

        1re passe : topologie du tracé (points partagés, contraintes « coïncident ») -> chaque rectangle,
        cercle, polyligne fermée est une boucle, même si elle touche une autre forme par un coin.
        2e passe, sur les tracés restés ouverts : extrémités superposées (< 1e-6 mm) réunies."""
        P = self.pts
        polys, notes = [], []
        for e in self.ents:
            if e["type"] in ("circle", "contour", "ellipse") and not e["construction"]:
                polys.append(self.polyline(e)[:-1])
            elif e["type"] == "text" and not e["construction"]:
                polys += self.text_polys(e)
        edges = [e for e in self.ents if e["type"] in ("line", "arc", "spline") and not e["construction"]]
        loops, rest = self._loops(edges, auto_merge=False)
        polys += loops
        loops2, rest2 = self._loops(rest, auto_merge=True)
        polys += loops2
        if rest2:
            notes.append(f"{rest2_count(rest2, self)} contour(s) ouvert(s) ou ramifié(s) ignoré(s) : fermez-les "
                         "(extrémités coïncidentes) ou passez-les en construction.")
        return polys, notes

    def _open_graph(self):
        """(arêtes du tracé, find) : extrémités réunies par « coïncident » ou superposées (< 1e-6 mm)."""
        edges = [e for e in self.ents if e["type"] in ("line", "arc", "spline") and not e["construction"]]
        ids = sorted({p for e in edges for p in (e["p1"], e["p2"])})
        parent = {p: p for p in ids}

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for c in self.cons:
            if c["type"] == "coincident" and all(r in parent for r in c["refs"]):
                parent[find(c["refs"][0])] = find(c["refs"][1])
        if ids:
            from scipy.spatial import cKDTree
            arr = np.array([self.pts[i] for i in ids])
            for a, b in cKDTree(arr).query_pairs(1e-6):
                parent[find(ids[a])] = find(ids[b])
        return edges, find

    def open_ends(self) -> list[int]:
        """Extrémités libres du tracé (reliées à un seul élément) : ce qui empêche un contour d'être fermé."""
        edges, find = self._open_graph()
        deg: dict = {}
        rep: dict = {}
        for e in edges:
            for p in (e["p1"], e["p2"]):
                r = find(p)
                deg[r] = deg.get(r, 0) + 1
                rep.setdefault(r, p)
        return [rep[r] for r, d in deg.items() if d == 1]

    def close_open(self, merge_tol: float | None = None) -> tuple[int, int]:
        """Referme les contours ouverts : les extrémités libres sont appariées (les plus proches d'abord). Très proches
        (≤ merge_tol, par défaut 1 % de la taille du tracé, au moins 0,05 mm) : fusionnées en un seul point ;
        plus loin : reliées par un segment. Renvoie (points fusionnés, segments ajoutés)."""
        ends = self.open_ends()
        if len(ends) < 2:
            return 0, 0
        if merge_tol is None:
            allp = np.array([self.pts[p] for e in self.ents if not e["construction"] for p in self.ent_points(e)]
                            or [[0.0, 0.0]])
            merge_tol = max(0.01 * float(np.linalg.norm(np.ptp(allp, axis=0))), 0.05)
        X = np.array([self.pts[p] for p in ends])
        D = np.linalg.norm(X[:, None] - X[None], axis=2)
        np.fill_diagonal(D, np.inf)
        free = set(range(len(ends)))
        merged = added = 0
        for flat in np.argsort(D, axis=None):
            i, j = divmod(int(flat), len(ends))
            if i not in free or j not in free or not np.isfinite(D[i, j]):
                continue
            free -= {i, j}
            a, b = ends[i], ends[j]
            if D[i, j] <= merge_tol:
                self._merge_point(b, a)
                merged += 1
            else:
                self.add_line(a, b, False)
                added += 1
            if len(free) < 2:
                break
        return merged, added

    def _merge_point(self, old: int, new: int):
        """Remplace le point `old` par `new` partout (entités, contraintes), puis le supprime."""
        for e in self.ents:
            for k in ("p1", "p2", "c", "p"):
                if e.get(k) == old:
                    e[k] = new
            if "pts" in e:
                e["pts"] = [new if q == old else q for q in e["pts"]]
        for c in self.cons:
            c["refs"] = [new if r == old else r for r in c["refs"]]
        self.cons = [c for c in self.cons if not (c["type"] == "coincident" and len(set(c["refs"])) < 2)]
        self.pts.pop(old, None)
        self.fixed_pts.pop(old, None)

    def _loops(self, edges, auto_merge: bool, with_ents: bool = False):
        """Boucles simples formées par `edges` ; renvoie (polygones, arêtes non utilisées).
        with_ents : chaque boucle est (polygone, [entités dans l'ordre du parcours])."""
        P = self.pts
        ids = sorted({p for e in edges for p in (e["p1"], e["p2"])})
        parent = {p: p for p in ids}

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for c in self.cons:
            if c["type"] == "coincident" and all(r in parent for r in c["refs"]):
                parent[find(c["refs"][0])] = find(c["refs"][1])
        if auto_merge and ids:
            from scipy.spatial import cKDTree
            arr = np.array([P[i] for i in ids])
            for a, b in cKDTree(arr).query_pairs(1e-6):
                parent[find(ids[a])] = find(ids[b])
        adj: dict = {}
        for e in edges:
            a, b = find(e["p1"]), find(e["p2"])
            adj.setdefault(a, []).append((e, b))
            adj.setdefault(b, []).append((e, a))
        polys, rest, seen = [], [], set()
        for start in list(adj):
            if start in seen:
                continue
            comp, stack = set(), [start]
            while stack:
                n = stack.pop()
                if n in comp:
                    continue
                comp.add(n)
                stack.extend(m for _, m in adj[n])
            seen |= comp
            comp_edges = {ee["id"]: ee for n in comp for ee, _ in adj[n]}
            if any(len(adj[n]) != 2 for n in comp):
                rest.extend(comp_edges.values())
                continue
            loop, used, order = [], set(), []
            node = start
            while True:
                e, nxt = next((ee, m) for ee, m in adj[node] if ee["id"] not in used)
                used.add(e["id"])
                order.append(e)
                pl = self.polyline(e)
                if find(e["p1"]) != node:
                    pl = pl[::-1]
                loop.append(pl[:-1])
                node = nxt
                if node == start or len(used) == len(comp_edges):
                    break
            poly = np.vstack(loop)
            if len(poly) >= 3:
                polys.append((poly, order) if with_ents else poly)
        return polys, rest

    def cross_section(self):
        import manifold3d as m3
        polys, _ = self.profiles()
        if not polys:
            return m3.CrossSection()
        return regions(polys)

    # ------------------------------------------------------------ sérialisation
    def to_dict(self) -> dict:
        return dict(pts={str(k): v.tolist() for k, v in self.pts.items()}, ents=copy.deepcopy(self.ents),
                    fixed_pts={str(k): list(map(float, v)) for k, v in self.fixed_pts.items()},
                    cons=[{**c, "at": list(map(float, c["at"]))} if "at" in c else dict(c) for c in self.cons],
                    next_id=self.next_id)

    @staticmethod
    def from_dict(d) -> "SketchModel":
        m = SketchModel()
        m.pts = {int(k): np.array(v, float) for k, v in d["pts"].items()}
        m.ents = [dict(e) for e in d["ents"]]
        m.cons = [dict(c) for c in d["cons"]]
        m.next_id = int(d["next_id"])
        m.fixed_pts = {int(k): list(v) for k, v in d.get("fixed_pts", {}).items()}
        return m


# ================================================================= esquisse (objet du document)
@dataclass
class SketchObject:
    name: str
    plane: Plane
    model: SketchModel = field(default_factory=SketchModel)
    visible: bool = True
    ref_object: int | None = None       # id de l'objet de référence (contour affiché en fond)
    uid: str = field(default_factory=lambda: __import__("uuid").uuid4().hex[:10])   # lien avec les fonctions
    plane_id: str | None = None         # posée sur un plan de construction (suit ses modifications)

    def to_dict(self):
        return dict(name=self.name, origin=self.plane.origin.tolist(), u=self.plane.u.tolist(),
                    v=self.plane.v.tolist(), model=self.model.to_dict(), visible=self.visible, uid=self.uid,
                    ref_object=self.ref_object, plane_id=self.plane_id)

    @staticmethod
    def from_dict(d) -> "SketchObject":
        pl = Plane(np.array(d["origin"], float), np.array(d["u"], float), np.array(d["v"], float))
        sk = SketchObject(d["name"], pl, SketchModel.from_dict(d["model"]), d.get("visible", True))
        if d.get("uid"):
            sk.uid = d["uid"]
        sk.ref_object = d.get("ref_object")
        sk.plane_id = d.get("plane_id")
        return sk

    def status(self) -> str:
        polys, notes = self.model.profiles()
        dof = self.model.dof()
        s = f"{len(polys)} profil(s) fermé(s)"
        s += " · entièrement contrainte" if dof == 0 else f" · {dof} degré(s) de liberté"
        if notes:
            s += " · contour ouvert"
        return s


def plane_from_pick(point, normal, up_hint=(0, 0, 1)) -> Plane:
    n = np.asarray(normal, float)
    n /= max(np.linalg.norm(n), 1e-30)
    up = np.asarray(up_hint, float)
    if abs(up @ n) > 0.95:
        up = np.array([0, 1.0, 0]) if abs(n[1]) < 0.95 else np.array([1.0, 0, 0])
    return Plane.make(point, n, up)


# ================================================================= fonctions volumiques
class _Adapter:
    def __init__(self, cs):
        self._cs = cs

    def cross_section(self):
        return self._cs


FEATURES = {"extrude": "Extrusion", "pocket": "Poche (enlèvement extrudé)", "revolve": "Révolution",
            "groove": "Rainure (enlèvement par révolution)"}
RESULTS = ["Nouvel objet", "Ajouter à l'objet (union)", "Enlever de l'objet (différence)",
           "Garder l'intersection avec l'objet"]


def feature_solid(sk: SketchObject, kind: str, p: dict):
    """Solide (Manifold, monde) de la fonction, avant combinaison avec la pièce."""
    cs = sk.model.cross_section()
    if cs.is_empty():
        raise ValueError("L'esquisse n'a aucun profil fermé.")
    if kind in ("extrude", "pocket"):
        d = float(p.get("distance", 10.0))
        if p.get("through"):
            d = float(p.get("through_len", 1e4))
        direction = p.get("direction", EXTRUDE_DIRS[0 if kind == "extrude" else 1])
        if p.get("two_sides") and p.get("distance2", 0) > 0:
            a = _extrude(_Adapter(cs), sk.plane, d, EXTRUDE_DIRS[0], 0.0, p.get("taper", 0.0))
            b = _extrude(_Adapter(cs), sk.plane, float(p["distance2"]), EXTRUDE_DIRS[1], 0.0, p.get("taper", 0.0))
            return a + b
        return _extrude(_Adapter(cs), sk.plane, d, direction, float(p.get("offset", 0.0)), p.get("taper", 0.0))
    # révolution : axe = ligne de l'esquisse (id) ou axe du repère
    axis = p.get("axis", "v")
    m = sk.model
    if isinstance(axis, int) and m.ent(axis) is not None:
        e = m.ent(axis)
        a, b = m.pts[e["p1"]], m.pts[e["p2"]]
    elif axis == "h":
        a, b = np.zeros(2), np.array([1.0, 0])
    else:
        a, b = np.zeros(2), np.array([0, 1.0])
    d = (b - a) / max(np.linalg.norm(b - a), 1e-12)
    # repère 2D tourné : l'axe devient la verticale x = 0
    nx = np.array([d[1], -d[0]])
    rot = np.array([[nx[0], nx[1], -(nx @ a)], [d[0], d[1], -(d @ a)]])
    cs2 = cs.transform(rot)
    pl = sk.plane
    origin = pl.origin + a[0] * pl.u + a[1] * pl.v
    u2 = nx[0] * pl.u + nx[1] * pl.v
    v2 = d[0] * pl.u + d[1] * pl.v
    plane2 = Plane(origin, u2, v2)
    return _revolve(_Adapter(cs2), plane2, REV_AXES[0], 0.0, float(p.get("angle", 360.0)))


def apply_feature(solid, target_mesh, kind: str, result: str):
    """Combine le solide avec la pièce cible -> Mesh."""
    from .mesh import Mesh
    if result == RESULTS[0] or target_mesh is None:
        return Mesh.from_manifold(solid)
    body = target_mesh.to_manifold()
    if result == RESULTS[1]:
        out = body + solid
    elif result == RESULTS[2]:
        out = body - solid
    else:
        out = body ^ solid
    if out.is_empty():
        raise ValueError("Le résultat est vide (l'esquisse ne touche pas la pièce ?).")
    return Mesh.from_manifold(out)
