"""Sélection de faces : pinceau, zone lisse (remplissage par angle), agrandir / réduire, inverser.

Une sélection est un masque booléen de longueur n_faces. Elle porte sur les indices de faces,
donc elle reste valable quelle que soit la position / l'échelle de l'objet.
"""
from __future__ import annotations

import numpy as np
from scipy import sparse
from scipy.sparse.csgraph import connected_components

from .mesh import Mesh


def _cache(mesh: Mesh) -> dict:
    c = mesh.__dict__.get("_topo_cache")
    if c is None or c.get("faces_id") is not id(mesh.faces):
        c = {"faces_id": id(mesh.faces)}
        mesh.__dict__["_topo_cache"] = c
    return c


# ================================================================= géométrie
def face_normals(mesh: Mesh) -> np.ndarray:
    v, f = mesh.vertices, mesh.faces
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    ln[ln == 0] = 1
    return n / ln


def face_centroids(mesh: Mesh) -> np.ndarray:
    return mesh.vertices[mesh.faces].mean(axis=1)


def face_adjacency(mesh: Mesh) -> np.ndarray:
    """Paires (fa, fb) de faces partageant une arête. Mise en cache (topologie seulement)."""
    c = _cache(mesh)
    if "adj" not in c:
        f = mesh.faces
        m = len(f)
        e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
        fid = np.tile(np.arange(m), 3)
        key = e[:, 0] * (mesh.n_vertices + 1) + e[:, 1]
        order = np.argsort(key, kind="stable")
        ks, fs = key[order], fid[order]
        same = ks[1:] == ks[:-1]
        c["adj"] = np.stack([fs[:-1][same], fs[1:][same]], axis=1)
    return c["adj"]


def vertex_face_matrix(mesh: Mesh) -> sparse.csr_matrix:
    """Matrice d'incidence (n_vertices × n_faces). Mise en cache."""
    c = _cache(mesh)
    if "vf" not in c:
        f = mesh.faces
        rows = f.reshape(-1)
        cols = np.repeat(np.arange(len(f)), 3)
        c["vf"] = sparse.csr_matrix((np.ones(len(rows), dtype=np.int8), (rows, cols)),
                                    shape=(mesh.n_vertices, len(f)))
    return c["vf"]


# ================================================================= outils
def face_reach(mesh: Mesh, centroids: np.ndarray) -> np.ndarray:
    """Distance du centre de chaque face à son sommet le plus éloigné (filtre rapide du pinceau)."""
    T = mesh.vertices[mesh.faces]
    return np.sqrt(((T - centroids[:, None, :]) ** 2).sum(axis=2).max(axis=1))


def point_triangle_dist2(p: np.ndarray, A: np.ndarray, B: np.ndarray, C: np.ndarray) -> np.ndarray:
    """Carré de la distance du point p à chaque triangle (A, B, C) : point le plus proche exact (Ericson)."""
    ab, ac, ap = B - A, C - A, p - A
    d1, d2 = (ab * ap).sum(1), (ac * ap).sum(1)
    bp = p - B
    d3, d4 = (ab * bp).sum(1), (ac * bp).sum(1)
    cp = p - C
    d5, d6 = (ab * cp).sum(1), (ac * cp).sum(1)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    den = np.where(np.abs(va + vb + vc) < 1e-30, 1e-30, va + vb + vc)
    v = vb / den
    w = vc / den
    Q = A + ab * v[:, None] + ac * w[:, None]                      # intérieur du triangle
    with np.errstate(divide="ignore", invalid="ignore"):
        e_ab = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
        t = np.clip(d1 / np.where(d1 - d3 == 0, 1, d1 - d3), 0, 1)
        Q = np.where(e_ab[:, None], A + ab * t[:, None], Q)
        e_ac = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
        t = np.clip(d2 / np.where(d2 - d6 == 0, 1, d2 - d6), 0, 1)
        Q = np.where(e_ac[:, None], A + ac * t[:, None], Q)
        e_bc = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
        t = np.clip((d4 - d3) / np.where((d4 - d3) + (d5 - d6) == 0, 1, (d4 - d3) + (d5 - d6)), 0, 1)
        Q = np.where(e_bc[:, None], B + (C - B) * t[:, None], Q)
    Q = np.where(((d1 <= 0) & (d2 <= 0))[:, None], A, Q)
    Q = np.where(((d3 >= 0) & (d4 <= d3))[:, None], B, Q)
    Q = np.where(((d6 >= 0) & (d5 <= d6))[:, None], C, Q)
    return ((p - Q) ** 2).sum(1)


def brush(centroids: np.ndarray, normals: np.ndarray, point: np.ndarray, radius: float,
          view_dir: np.ndarray | None = None, mesh: Mesh | None = None,
          reach: np.ndarray | None = None) -> np.ndarray:
    """Faces touchées par la sphère du pinceau (et orientées vers la caméra si view_dir donné).
    Avec le maillage : toute face que la sphère touche, même un grand triangle dont le centre est loin
    (bouchage de trou, zones peu maillées) ; sinon, faces dont le centre est dans la sphère."""
    d2 = ((centroids - point) ** 2).sum(axis=1)
    mask = d2 <= radius * radius
    if mesh is not None and reach is not None:
        cand = np.nonzero(~mask & (np.sqrt(d2) <= radius + reach))[0]
        if len(cand):
            T = mesh.vertices[mesh.faces[cand]]
            mask[cand] = point_triangle_dist2(np.asarray(point, float), T[:, 0], T[:, 1], T[:, 2]) <= radius * radius
    if view_dir is not None:
        mask &= normals @ view_dir < 0.15
    return mask


def smooth_region(mesh: Mesh, normals: np.ndarray, seed: int, max_angle_deg: float) -> np.ndarray:
    """Remplissage depuis `seed` tant que l'angle entre faces voisines reste < max_angle_deg."""
    adj = face_adjacency(mesh)
    cos = np.cos(np.radians(max_angle_deg))
    ok = (normals[adj[:, 0]] * normals[adj[:, 1]]).sum(axis=1) >= cos
    a, b = adj[ok, 0], adj[ok, 1]
    m = mesh.n_faces
    g = sparse.csr_matrix((np.ones(len(a), dtype=np.int8), (a, b)), shape=(m, m))
    _, labels = connected_components(g, directed=False)
    return labels == labels[seed]


def grow(mesh: Mesh, mask: np.ndarray, rings: int = 1) -> np.ndarray:
    vf = vertex_face_matrix(mesh)
    out = mask.copy()
    for _ in range(rings):
        vsel = (vf @ out.astype(np.int8)) > 0
        out = (vf.T @ vsel.astype(np.int8)) > 0
    return np.asarray(out).reshape(-1)


def shrink(mesh: Mesh, mask: np.ndarray, rings: int = 1) -> np.ndarray:
    return ~grow(mesh, ~mask, rings)


def near_object(mesh: Mesh, other: Mesh, distance: float) -> np.ndarray:
    """Faces de `mesh` dont un point (sommet ou centre) est à moins de `distance` de la surface de `other`
    (mêmes coordonnées) : ex. le pied d'un ergot sur le noyau, la zone de contact entre deux pièces."""
    from .curves import SurfaceProjector
    if other.n_faces == 0:
        return np.zeros(mesh.n_faces, bool)
    lo, hi = other.bounds()
    d = float(distance)
    pts = np.vstack([mesh.vertices, face_centroids(mesh)])
    box = ((pts >= lo - d) & (pts <= hi + d)).all(1)
    near = np.zeros(len(pts), bool)
    idx = np.nonzero(box)[0]
    if len(idx):
        q, _f, _n = SurfaceProjector(other).project(pts[idx])
        near[idx] = np.linalg.norm(pts[idx] - q, axis=1) <= d
    nv = mesh.n_vertices
    return near[:nv][mesh.faces].all(1) | near[nv:]
