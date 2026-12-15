"""Esquisses : formes 2D sur un plan, puis extrusion ou révolution (Manifold, résultat exact et fermé).

Une esquisse = un plan (origine, axes u / v, normale n = u × v) + une liste ordonnée de formes.
Chaque forme ajoute ou retire de la matière dans l'ordre de la liste (rectangle, cercle, oblong,
polygone régulier, contour libre ; coins arrondis possibles).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

import numpy as np

TOL = 0.01          # écart max corde / arc (mm) pour discrétiser les cercles

KINDS = {           # type -> (libellé, paramètres numériques (clé, libellé, défaut, unité))
    "rect": ("Rectangle", [("x", "Centre X", 0.0, "mm"), ("y", "Centre Y", 0.0, "mm"),
                           ("w", "Largeur", 20.0, "mm"), ("h", "Hauteur", 10.0, "mm"),
                           ("r", "Rayon des coins", 0.0, "mm"), ("a", "Rotation", 0.0, "°")]),
    "circle": ("Cercle", [("x", "Centre X", 0.0, "mm"), ("y", "Centre Y", 0.0, "mm"),
                          ("d", "Diamètre", 10.0, "mm")]),
    "slot": ("Oblong", [("x", "Centre X", 0.0, "mm"), ("y", "Centre Y", 0.0, "mm"),
                        ("l", "Entraxe", 20.0, "mm"), ("d", "Largeur", 6.0, "mm"), ("a", "Rotation", 0.0, "°")]),
    "ngon": ("Polygone régulier", [("x", "Centre X", 0.0, "mm"), ("y", "Centre Y", 0.0, "mm"),
                                   ("n", "Côtés", 6, ""), ("d", "Sur plats", 10.0, "mm"),
                                   ("a", "Rotation", 0.0, "°")]),
    "poly": ("Contour", [("r", "Rayon des coins", 0.0, "mm")]),
}


@dataclass
class Shape:
    kind: str
    p: dict
    sub: bool = False                                # True = retire de la matière (trou, poche)
    pts: list = field(default_factory=list)         # contour libre : [(x, y), ...]

    @staticmethod
    def new(kind: str, **kw) -> "Shape":
        p = {k: d for k, _, d, _ in KINDS[kind][1]}
        pts = kw.pop("pts", [])
        sub = kw.pop("sub", False)
        p.update(kw)
        return Shape(kind, p, sub, [tuple(map(float, q)) for q in pts])

    def label(self) -> str:
        p = self.p
        name = KINDS[self.kind][0]
        k = self.kind
        dims = (f"{p['w']:g} × {p['h']:g}" if k == "rect" else f"Ø{p['d']:g}" if k == "circle" else
                f"{p['l']:g} × {p['d']:g}" if k == "slot" else f"{int(p['n'])} côtés, {p['d']:g}" if k == "ngon"
                else f"{len(self.pts)} points")
        return f"{'−' if self.sub else '+'} {name} {dims}"

    def outline(self) -> list[np.ndarray]:
        """Contours (polylignes fermées, mm) — pour l'affichage et le calcul."""
        cs = self.cross_section()
        return [np.asarray(q, float) for q in cs.to_polygons()]

    def cross_section(self):
        import manifold3d as m3
        p = self.p
        k = self.kind
        if k == "rect":
            w, h = max(p["w"], 1e-6), max(p["h"], 1e-6)
            cs = m3.CrossSection.square((w, h), True)
            r = min(max(p["r"], 0.0), 0.499 * min(w, h))
            if r > 0:
                cs = m3.CrossSection.square((w - 2 * r, h - 2 * r), True).offset(r, m3.JoinType.Round,
                                                                                  circular_segments=_segs(r))
            return cs.rotate(p["a"]).translate((p["x"], p["y"]))
        if k == "circle":
            r = max(p["d"], 1e-6) / 2
            return m3.CrossSection.circle(r, _segs(r)).translate((p["x"], p["y"]))
        if k == "slot":
            r = max(p["d"], 1e-6) / 2
            ln = max(p["l"], 0.0)
            c = m3.CrossSection.circle(r, _segs(r))
            cs = m3.CrossSection.batch_hull([c.translate((-ln / 2, 0)), c.translate((ln / 2, 0))])
            return cs.rotate(p["a"]).translate((p["x"], p["y"]))
        if k == "ngon":
            n = max(int(p["n"]), 3)
            ro = max(p["d"], 1e-6) / 2 / np.cos(np.pi / n)       # cote sur plats -> rayon du cercle circonscrit
            t = np.radians(p["a"]) + np.pi / n + 2 * np.pi * np.arange(n) / n
            return m3.CrossSection([np.column_stack([ro * np.cos(t), ro * np.sin(t)])]).translate((p["x"], p["y"]))
        if k == "poly":
            if len(self.pts) < 3:
                return m3.CrossSection()
            pts = np.asarray(self.pts, float)
            cs = m3.CrossSection([pts], m3.FillRule.NonZero)
            if cs.is_empty():
                cs = m3.CrossSection([pts[::-1]], m3.FillRule.NonZero)
            r = max(p.get("r", 0.0), 0.0)
            if r > 0:   # coins convexes puis concaves arrondis (ouverture puis fermeture)
                s = _segs(r)
                cs = cs.offset(-r, m3.JoinType.Round, circular_segments=s).offset(r, m3.JoinType.Round,
                                                                                 circular_segments=s)
                cs = cs.offset(r, m3.JoinType.Round, circular_segments=s).offset(-r, m3.JoinType.Round,
                                                                                circular_segments=s)
            return cs
        raise ValueError(k)

    def move(self, dx: float, dy: float):
        if self.kind == "poly":
            self.pts = [(x + dx, y + dy) for x, y in self.pts]
        else:
            self.p["x"] += dx
            self.p["y"] += dy


def _segs(r: float) -> int:
    if r <= TOL:
        return 16
    return int(np.clip(np.ceil(np.pi / np.arccos(max(1 - TOL / r, -1))), 24, 720))


@dataclass
class Plane:
    origin: np.ndarray
    u: np.ndarray
    v: np.ndarray

    @property
    def n(self) -> np.ndarray:
        return np.cross(self.u, self.v)

    @staticmethod
    def make(origin, normal, up) -> "Plane":
        n = np.asarray(normal, float)
        n /= np.linalg.norm(n)
        v = np.asarray(up, float) - (np.asarray(up, float) @ n) * n
        if np.linalg.norm(v) < 1e-6:
            v = np.cross(n, [1, 0, 0]) if abs(n[0]) < 0.9 else np.cross(n, [0, 1, 0])
        v /= np.linalg.norm(v)
        u = np.cross(v, n)
        return Plane(np.asarray(origin, float), u, v)

    def to_world(self, pts2: np.ndarray, h: float = 0.0) -> np.ndarray:
        pts2 = np.asarray(pts2, float)
        return self.origin + pts2[:, :1] * self.u + pts2[:, 1:2] * self.v + h * self.n

    def to_plane(self, pts3: np.ndarray) -> np.ndarray:
        d = np.asarray(pts3, float) - self.origin
        return np.column_stack([d @ self.u, d @ self.v, d @ self.n])

    def matrix(self) -> np.ndarray:
        """3×4 : repère de l'esquisse -> monde."""
        return np.column_stack([self.u, self.v, self.n, self.origin])


PRESETS = {   # nom -> (u, v) ; la normale est u × v
    "XY (dessus)": ((1, 0, 0), (0, 1, 0)),
    "XZ (face)": ((1, 0, 0), (0, 0, 1)),
    "YZ (côté)": ((0, 1, 0), (0, 0, 1)),
}


def preset_plane(name: str, offset: float) -> Plane:
    """offset = coordonnée du plan sur l'axe perpendiculaire (Z pour XY, Y pour XZ, X pour YZ)."""
    u, v = (np.array(a, float) for a in PRESETS[name])
    return Plane(np.abs(np.cross(u, v)) * offset, u, v)


@dataclass
class Sketch:
    shapes: list = field(default_factory=list)

    def copy(self) -> "Sketch":
        return copy.deepcopy(self)

    def cross_section(self):
        import manifold3d as m3
        cs = m3.CrossSection()
        for s in self.shapes:
            c = s.cross_section()
            cs = (cs - c) if s.sub else (cs + c)
        return cs


# ================================================================= solides
EXTRUDE_DIRS = ["Selon la normale", "Sens opposé", "Symétrique (des deux côtés)"]


def extrude(sketch: Sketch, plane: Plane, distance: float, direction: str = EXTRUDE_DIRS[0],
            start: float = 0.0, taper_deg: float = 0.0):
    """Extrusion le long de la normale du plan. taper_deg > 0 : dépouille (le haut rétrécit)."""
    import manifold3d as m3
    cs = sketch.cross_section()
    if cs.is_empty():
        raise ValueError("L'esquisse est vide (ou les formes retirées couvrent tout).")
    d = float(distance)
    if d <= 0:
        raise ValueError("La distance d'extrusion doit être positive.")
    if taper_deg:
        (x0, y0, x1, y1) = cs.bounds()
        half = max(min(x1 - x0, y1 - y0) / 2, 1e-9)
        k = max(1 - d * np.tan(np.radians(taper_deg)) / half, 0.0)
        # mise à l'échelle autour du centre de la boîte englobante (forme centrée pendant l'extrusion)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        solid = m3.Manifold.extrude(cs.translate((-cx, -cy)), d, 0, 0, (k, k)).translate((cx, cy, 0))
    else:
        solid = m3.Manifold.extrude(cs, d)
    if direction == EXTRUDE_DIRS[1]:
        solid = solid.mirror((0, 0, 1))
    elif direction == EXTRUDE_DIRS[2]:
        solid = solid.translate((0, 0, -d / 2))
    solid = solid.translate((0, 0, float(start)))
    return solid.transform(plane.matrix())


REV_AXES = ["Axe vertical de l'esquisse (X = valeur)", "Axe horizontal de l'esquisse (Y = valeur)"]


def revolve(sketch: Sketch, plane: Plane, axis: str = REV_AXES[0], pos: float = 0.0, angle: float = 360.0):
    """Révolution du profil autour d'une droite du plan. Le profil doit être d'un seul côté de l'axe."""
    import manifold3d as m3
    cs = sketch.cross_section()
    if cs.is_empty():
        raise ValueError("L'esquisse est vide.")
    vertical = axis == REV_AXES[0]
    a2 = np.array([0.0, 1.0]) if vertical else np.array([1.0, 0.0])     # direction de l'axe (2D)
    r2 = np.array([1.0, 0.0]) if vertical else np.array([0.0, -1.0])    # direction radiale (2D)
    p0 = np.array([pos, 0.0]) if vertical else np.array([0.0, pos])
    # côté où se trouve le profil
    (x0, y0, x1, y1) = cs.bounds()
    lo, hi = ((x0 - pos, x1 - pos) if vertical else (-(y1 - pos), -(y0 - pos)))
    if hi <= 1e-9 < -lo:
        r2 = -r2
        lo, hi = -hi, -lo
    if lo < -1e-6:
        raise ValueError("Le profil traverse l'axe de révolution : il doit rester d'un seul côté "
                         "(déplacez l'axe ou coupez le profil).")
    # repère 2D (radial, axial) : x = (p - p0)·r2, y = (p - p0)·a2
    m = np.array([[r2[0], r2[1], -p0 @ r2], [a2[0], a2[1], -p0 @ a2]])
    prof = cs.transform(m)
    rmax = max(hi, 1e-3)
    segs = int(np.clip(np.ceil(np.pi / np.arccos(max(1 - TOL / rmax, -1))), 48, 720))
    ang = float(np.clip(angle, 0.1, 360.0))
    # Manifold tourne de X vers Y ; miroir en Y : le balayage part du plan vers sa normale
    solid = m3.Manifold.revolve(prof, int(np.ceil(segs * ang / 360)), ang).mirror((0, 1, 0))
    # repère du résultat : X = radial (dans le plan à l'angle 0), Z = axe, Y = Z × X (= -normale)
    X3 = r2[0] * plane.u + r2[1] * plane.v
    Z3 = a2[0] * plane.u + a2[1] * plane.v
    Y3 = np.cross(Z3, X3)
    origin = plane.origin + p0[0] * plane.u + p0[1] * plane.v
    return solid.transform(np.column_stack([X3, Y3, Z3, origin]))


def _to_plane(mesh, plane: Plane) -> np.ndarray:
    """Sommets dans le repère du plan (u, v, n)."""
    return (np.asarray(mesh.vertices, float) - plane.origin) @ np.vstack([plane.u, plane.v, plane.n]).T


def _section_open(mesh, plane: Plane) -> list[np.ndarray]:
    """Section d'un maillage quelconque (ouvert, non manifold : scan, STL abîmé) : segments triangle par triangle,
    chaînés ; seules les boucles fermées sont gardées (un trou du maillage sur la section est refermé à vol
    d'oiseau s'il fait moins de 10 % du périmètre)."""
    P = _to_plane(mesh, plane)
    f = np.asarray(mesh.faces)
    z = P[f, 2]
    z = np.where(np.abs(z) < 1e-9, 1e-9, z)
    cut = (z.min(1) < 0) & (z.max(1) > 0)
    segs = []
    for tri, zz in zip(f[cut], z[cut]):
        pts = []
        for a, b in ((0, 1), (1, 2), (2, 0)):
            if (zz[a] < 0) != (zz[b] < 0):
                t = zz[a] / (zz[a] - zz[b])
                pts.append(P[tri[a], :2] + t * (P[tri[b], :2] - P[tri[a], :2]))
        if len(pts) == 2:
            segs.append(pts)
    if not segs:
        return []
    S = np.asarray(segs)
    key = lambda p: tuple(np.round(p / 1e-6).astype(np.int64))  # noqa: E731
    adj: dict = {}
    for i, (p, q) in enumerate(S):
        adj.setdefault(key(p), []).append((i, 1))
        adj.setdefault(key(q), []).append((i, 0))
    used = np.zeros(len(S), bool)
    loops = []
    for i0 in range(len(S)):
        if used[i0]:
            continue
        used[i0] = True
        chain = [S[i0, 0], S[i0, 1]]
        for _ in range(2):                                    # prolonge des deux côtés
            while True:
                nxt = [(j, end) for j, end in adj.get(key(chain[-1]), []) if not used[j]]
                if not nxt:
                    break
                j, end = nxt[0]
                used[j] = True
                chain.append(S[j, end])
            chain.reverse()
        C = np.asarray(chain)
        per = float(np.linalg.norm(np.diff(C, axis=0), axis=1).sum())
        if len(C) >= 4 and np.linalg.norm(C[0] - C[-1]) <= max(1e-6, 0.10 * per):
            loops.append(C[:-1] if np.linalg.norm(C[0] - C[-1]) < 1e-9 else C)
    return loops


def _projection_open(mesh, plane: Plane) -> list[np.ndarray]:
    """Silhouette d'un maillage quelconque : union des triangles projetés (Clipper, via Manifold)."""
    import manifold3d as m3
    P = _to_plane(mesh, plane)[:, :2]
    T = P[np.asarray(mesh.faces)]
    area = (T[:, 1, 0] - T[:, 0, 0]) * (T[:, 2, 1] - T[:, 0, 1]) - (T[:, 2, 0] - T[:, 0, 0]) * (T[:, 1, 1] - T[:, 0, 1])
    keep = np.abs(area) > 1e-12
    T, area = T[keep], area[keep]
    T[area < 0] = T[area < 0][:, ::-1]                        # tous dans le sens direct
    cs = m3.CrossSection([t for t in T], m3.FillRule.Positive)
    return [np.asarray(q, float) for q in cs.to_polygons()]


def section_on_plane(mesh, plane: Plane) -> list[np.ndarray]:
    """Contour de la pièce coupée par le plan (repère 2D de l'esquisse), pour s'en servir de référence."""
    try:
        mf = mesh.to_manifold()
    except Exception:  # noqa: BLE001 — maillage ouvert ou abîmé : section triangle par triangle
        return _section_open(mesh, plane)
    inv = np.eye(4)
    inv[:3, :3] = np.vstack([plane.u, plane.v, plane.n])
    inv[:3, 3] = -inv[:3, :3] @ plane.origin
    cs = mf.transform(inv[:3]).slice(0.0)
    return [np.asarray(q, float) for q in cs.to_polygons()]


def projection_on_plane(mesh, plane: Plane) -> list[np.ndarray]:
    """Silhouette de la pièce projetée sur le plan (repère 2D de l'esquisse)."""
    try:
        mf = mesh.to_manifold()
    except Exception:  # noqa: BLE001 — maillage ouvert ou abîmé : union des triangles projetés
        return _projection_open(mesh, plane)
    inv = np.eye(4)
    inv[:3, :3] = np.vstack([plane.u, plane.v, plane.n])
    inv[:3, 3] = -inv[:3, :3] @ plane.origin
    return [np.asarray(q, float) for q in mf.transform(inv[:3]).project().to_polygons()]
