"""Courbes sur surface : points de contrôle éditables -> spline lisse -> projection sur le maillage.

Les points de contrôle sont stockés dans le repère local de l'objet porteur. La courbe est donc
liée à l'objet (elle suit ses déplacements) et elle est reprojetée automatiquement si le maillage
change (réparation, remaillage, découpe…).
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

import numpy as np
from scipy.spatial import cKDTree

from .mesh import Mesh

_ids = itertools.count(1)
CURVE_COLOR = "#FFD34D"


@dataclass
class Curve:
    name: str
    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))  # repère local de l'objet
    closed: bool = True
    id: int = field(default_factory=lambda: next(_ids))

    def __post_init__(self):
        self.points = np.asarray(self.points, dtype=float).reshape(-1, 3)

    def copy(self, matrix: np.ndarray | None = None) -> "Curve":
        pts = self.points.copy()
        if matrix is not None and len(pts):
            pts = pts @ matrix[:3, :3].T + matrix[:3, 3]
        return Curve(self.name, pts, self.closed)


@dataclass
class CurveData:
    """Courbe évaluée en coordonnées monde, prête pour les opérations."""
    points: np.ndarray    # (M, 3) polyligne sur la surface (sans répéter le 1er point si fermée)
    normals: np.ndarray   # (M, 3) normale de la surface en chaque point
    faces: np.ndarray     # (M,) face portant chaque point
    closed: bool
    controls: np.ndarray  # points de contrôle (monde)

    def length(self) -> float:
        p = np.vstack([self.points, self.points[:1]]) if self.closed else self.points
        return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


# =============================================================== spline
def catmull_rom(points: np.ndarray, closed: bool, spacing: float) -> np.ndarray:
    """Spline de Catmull-Rom centripète : passe par chaque point, sans boucle ni rebroussement."""
    p = np.asarray(points, dtype=float)
    n = len(p)
    if n < 2:
        return p.copy()
    if n == 2 and not closed:
        k = max(int(np.linalg.norm(p[1] - p[0]) / spacing), 1)
        t = np.linspace(0, 1, k + 1)[:, None]
        return p[0] * (1 - t) + p[1] * t
    if closed:
        ext = np.vstack([p[-1], p, p[0], p[1]])
        nseg = n
    else:  # points fantômes réfléchis aux extrémités
        ext = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
        nseg = n - 1
    out = []
    for i in range(nseg):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        t0 = 0.0
        t1 = t0 + max(np.linalg.norm(p1 - p0), 1e-9) ** 0.5
        t2 = t1 + max(np.linalg.norm(p2 - p1), 1e-9) ** 0.5
        t3 = t2 + max(np.linalg.norm(p3 - p2), 1e-9) ** 0.5
        k = max(int(np.ceil(np.linalg.norm(p2 - p1) / spacing)), 2)
        t = np.linspace(t1, t2, k, endpoint=False)[:, None]
        a1 = (t1 - t) / (t1 - t0) * p0 + (t - t0) / (t1 - t0) * p1
        a2 = (t2 - t) / (t2 - t1) * p1 + (t - t1) / (t2 - t1) * p2
        a3 = (t3 - t) / (t3 - t2) * p2 + (t - t2) / (t3 - t2) * p3
        b1 = (t2 - t) / (t2 - t0) * a1 + (t - t0) / (t2 - t0) * a2
        b2 = (t3 - t) / (t3 - t1) * a2 + (t - t1) / (t3 - t1) * a3
        out.append((t2 - t) / (t2 - t1) * b1 + (t - t1) / (t2 - t1) * b2)
    if not closed:
        out.append(p[-1:])
    return np.vstack(out)


# =============================================================== projection
def closest_on_triangles(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Point le plus proche de p sur les triangles (a, b, c). Tableaux (..., 3), vectorisé (Ericson)."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = (ab * ap).sum(-1), (ac * ap).sum(-1)
    bp = p - b
    d3, d4 = (ab * bp).sum(-1), (ac * bp).sum(-1)
    cp = p - c
    d5, d6 = (ab * cp).sum(-1), (ac * cp).sum(-1)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    denom = va + vb + vc
    denom = np.where(np.abs(denom) < 1e-30, 1e-30, denom)
    v = vb / denom
    w = vc / denom
    res = a + ab * v[..., None] + ac * w[..., None]  # intérieur

    def put(mask, val):
        nonlocal res
        res = np.where(mask[..., None], val, res)

    # arêtes
    m = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
    t = (d4 - d3) / np.where((d4 - d3) + (d5 - d6) == 0, 1, (d4 - d3) + (d5 - d6))
    put(m, b + (c - b) * t[..., None])
    m = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    t = d2 / np.where(d2 - d6 == 0, 1, d2 - d6)
    put(m, a + ac * t[..., None])
    m = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    t = d1 / np.where(d1 - d3 == 0, 1, d1 - d3)
    put(m, a + ab * t[..., None])
    # sommets
    put((d6 >= 0) & (d5 <= d6), c)
    put((d3 >= 0) & (d4 <= d3), b)
    put((d1 <= 0) & (d2 <= 0), a)
    return res


class SurfaceProjector:
    """Projection rapide de points sur un maillage (k plus proches triangles + calcul exact)."""

    def __init__(self, mesh: Mesh):
        self.mesh = mesh
        v, f = mesh.vertices, mesh.faces
        self.a, self.b, self.c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
        # points d'ancrage : centre de chaque triangle + grille sur les grands triangles, sinon un
        # grand triangle proche peut être ignoré au profit de petits triangles plus lointains
        pts, owner = [(self.a + self.b + self.c) / 3], [np.arange(len(f))]
        if len(f):
            el = np.stack([np.linalg.norm(self.b - self.a, axis=1), np.linalg.norm(self.c - self.b, axis=1),
                           np.linalg.norm(self.a - self.c, axis=1)], 1).max(1)
            s = float(np.median(el))
            ndiv = np.ceil(el / max(s, 1e-12)).astype(int)
            while (ndiv ** 2).sum() > 4_000_000:
                s *= 1.5
                ndiv = np.ceil(el / s).astype(int)
            for n in np.unique(ndiv[ndiv >= 2]):
                ids = np.nonzero(ndiv == n)[0]
                i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
                keep = i + j <= n
                wb, wc = (i[keep] / n), (j[keep] / n)
                wa = 1 - wb - wc
                g = (wa[None, :, None] * self.a[ids, None] + wb[None, :, None] * self.b[ids, None]
                     + wc[None, :, None] * self.c[ids, None])
                pts.append(g.reshape(-1, 3))
                owner.append(np.repeat(ids, keep.sum()))
        self.owner = np.concatenate(owner)
        self.tree = cKDTree(np.concatenate(pts))
        n = np.cross(self.b - self.a, self.c - self.a)
        ln = np.linalg.norm(n, axis=1, keepdims=True)
        ln[ln == 0] = 1
        self.fn = n / ln
        self.k = int(min(24, len(f)))

    def project(self, pts: np.ndarray):
        pts = np.asarray(pts, dtype=float).reshape(-1, 3)
        _, idx = self.tree.query(pts, k=self.k)
        idx = self.owner[idx.reshape(len(pts), -1)]
        q = closest_on_triangles(pts[:, None, :], self.a[idx], self.b[idx], self.c[idx])
        d = ((q - pts[:, None, :]) ** 2).sum(-1)
        best = d.argmin(axis=1)
        rows = np.arange(len(pts))
        face = idx[rows, best]
        return q[rows, best], face, self.fn[face]


_proj_cache: dict = {}


def projector_for(mesh: Mesh) -> SurfaceProjector:
    key = (id(mesh.vertices), id(mesh.faces))
    pr = _proj_cache.get(key)
    if pr is None or pr.mesh is not mesh:
        if len(_proj_cache) > 8:
            _proj_cache.clear()
        pr = SurfaceProjector(mesh)
        _proj_cache[key] = pr
    return pr


def default_spacing(mesh: Mesh) -> float:
    e = mesh.edge_lengths()
    return float(np.median(e)) / 2 if len(e) else 1.0


def evaluate(controls_world: np.ndarray, closed: bool, mesh_world: Mesh, spacing: float | None = None,
             iterations: int = 2) -> CurveData | None:
    """Spline par les points de contrôle, projetée sur la surface, rééchantillonnée régulièrement."""
    if len(controls_world) < 2:
        return None
    closed = closed and len(controls_world) >= 3
    pr = projector_for(mesh_world)
    spacing = spacing or default_spacing(mesh_world)
    ctrl, _, _ = pr.project(controls_world)
    pts = catmull_rom(ctrl, closed, spacing)
    if closed and len(pts) > 1 and np.allclose(pts[0], pts[-1]):
        pts = pts[:-1]
    for _ in range(iterations):  # projection + lissage léger pour suivre la surface sans à-coups
        pts, faces, normals = pr.project(pts)
        if len(pts) > 4:
            if closed:
                sm = (np.roll(pts, 1, 0) + 2 * pts + np.roll(pts, -1, 0)) / 4
            else:
                sm = pts.copy()
                sm[1:-1] = (pts[:-2] + 2 * pts[1:-1] + pts[2:]) / 4
            pts = sm
    pts, faces, normals = pr.project(pts)
    return CurveData(pts, normals, faces, closed, ctrl)
