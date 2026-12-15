"""Géométrie de placement : transformations rigides, ajustement de cylindres (trous), recalage ICP.

Toutes les fonctions renvoient des matrices 4×4 « monde -> monde » à appliquer à l'objet mobile.
"""
from __future__ import annotations

import itertools

import numpy as np
from scipy import sparse
from scipy.sparse.csgraph import connected_components

from .mesh import Mesh


# ================================================================= transformations rigides
def rigid(r: np.ndarray, t: np.ndarray) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = r
    m[:3, 3] = t
    return m


def rotation_between(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Plus petite rotation qui amène la direction a sur la direction b."""
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(a @ b)
    if np.linalg.norm(v) < 1e-12:
        if c > 0:
            return np.eye(3)
        # demi-tour autour d'un axe perpendiculaire quelconque
        p = np.cross(a, [1, 0, 0]) if abs(a[0]) < 0.9 else np.cross(a, [0, 1, 0])
        p /= np.linalg.norm(p)
        return 2 * np.outer(p, p) - np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k * (1 / (1 + c))


def kabsch(src: np.ndarray, dst: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    """Rotation + translation (sans miroir) minimisant Σ w |R·src + t − dst|²."""
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    w = np.ones(len(src)) if weights is None else np.asarray(weights, float)
    w = w / w.sum()
    cs, cd = w @ src, w @ dst
    h = ((src - cs) * w[:, None]).T @ (dst - cd)
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
    r = vt.T @ np.diag([1, 1, d]) @ u.T
    return rigid(r, cd - r @ cs)


def apply(m: np.ndarray, pts: np.ndarray) -> np.ndarray:
    return np.asarray(pts) @ m[:3, :3].T + m[:3, 3]


def align_points(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """Points caractéristiques appariés dans l'ordre. 1 paire : translation ; 2 : + direction ; 3+ : complet."""
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    n = min(len(src), len(dst))
    if n == 0:
        raise ValueError("Aucun point à apparier.")
    src, dst = src[:n], dst[:n]
    if n == 1:
        return rigid(np.eye(3), dst[0] - src[0])
    if n == 2:
        r = rotation_between(src[1] - src[0], dst[1] - dst[0])
        cs, cd = src.mean(0), dst.mean(0)
        return rigid(r, cd - r @ cs)
    return kabsch(src, dst)


# ================================================================= cylindres (trous, pions)
def _areas_normals(mesh: Mesh, mask: np.ndarray):
    v, f = mesh.vertices, mesh.faces[mask]
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    a = np.linalg.norm(n, axis=1)
    return a / 2, n / np.maximum(a, 1e-30)[:, None], v[f].mean(axis=1)


def fit_cylinder(mesh: Mesh, mask: np.ndarray) -> dict:
    """Cylindre ajusté sur des faces (paroi d'un trou ou d'un pion).

    Axe = direction la plus perpendiculaire à toutes les normales ; cercle = moindres carrés dans le
    plan perpendiculaire. Renvoie center (au milieu de la hauteur), axis, radius, height, rms, hole.
    """
    area, nrm, cen = _areas_normals(mesh, mask)
    if len(area) < 3:
        raise ValueError("Pas assez de faces pour ajuster un cylindre.")
    cov = (nrm * area[:, None]).T @ nrm
    w, vec = np.linalg.eigh(cov)
    axis = vec[:, 0]
    # repère du plan perpendiculaire
    u = np.cross(axis, [1, 0, 0]) if abs(axis[0]) < 0.9 else np.cross(axis, [0, 1, 0])
    u /= np.linalg.norm(u)
    v = np.cross(axis, u)
    # cercle algébrique (Kåsa) sur les sommets : ils sont sur la surface réelle (les centres de
    # facettes sont à l'intérieur d'un trou polygonal, d'où un diamètre sous-estimé)
    pv_ = np.unique(mesh.faces[mask].reshape(-1))
    pts = mesh.vertices[pv_]
    x, y = pts @ u, pts @ v
    A = np.column_stack([x, y, np.ones_like(x)])
    sol, *_ = np.linalg.lstsq(A, x * x + y * y, rcond=None)
    cx, cy = sol[0] / 2, sol[1] / 2
    radius = float(np.sqrt(max(sol[2] + cx * cx + cy * cy, 0)))
    h = pts @ axis
    center = cx * u + cy * v + axis * float((h.min() + h.max()) / 2)
    resid = np.hypot(x - cx, y - cy) - radius
    radial = (cen - center) - np.outer((cen - center) @ axis, axis)
    hole = float(((radial * nrm).sum(1) * area).sum()) < 0   # normales vers l'axe = trou
    # orientation canonique de l'axe : vers la sortie du trou côté « haut » (z+ en priorité)
    if axis[np.argmax(np.abs(axis))] < 0:
        axis = -axis
    return dict(center=center, axis=axis, radius=radius, height=float(h.max() - h.min()),
                rms=float(np.sqrt((resid ** 2).mean())),
                straightness=float(w[0] / max(w.sum(), 1e-30)), hole=hole)


def components(mesh: Mesh, mask: np.ndarray) -> list[np.ndarray]:
    """Parties connexes (par arête) d'une sélection de faces."""
    from .selection import face_adjacency
    adj = face_adjacency(mesh)
    keep = mask[adj[:, 0]] & mask[adj[:, 1]]
    a, b = adj[keep, 0], adj[keep, 1]
    m = mesh.n_faces
    g = sparse.csr_matrix((np.ones(len(a), np.int8), (a, b)), shape=(m, m))
    _, lab = connected_components(g, directed=False)
    out = [lab == k for k in np.unique(lab[mask])]
    return sorted(out, key=lambda c: -c.sum())


def cylinders_from_selection(mesh: Mesh, mask: np.ndarray, min_faces: int = 6) -> list[dict]:
    cyl = []
    for comp in components(mesh, mask):
        if comp.sum() >= min_faces:
            try:
                cyl.append(fit_cylinder(mesh, comp))
            except (ValueError, np.linalg.LinAlgError):
                pass
    return cyl


def align_cylinders(src: list[dict], dst: list[dict], flip: bool = False):
    """Aligne les axes de trous / pions. Renvoie (matrice, résidu mm, appariement).

    1 axe : coaxial (centres confondus) ; 2+ : meilleur appariement (permutations) au sens des
    moindres carrés sur les centres et les directions d'axe.
    """
    if not src or not dst:
        raise ValueError("Il faut au moins un trou / cylindre sélectionné sur chaque objet.")
    n = min(len(src), len(dst))
    if n == 1:
        s, d = src[0], dst[0]
        target_axis = -d["axis"] if flip else d["axis"]
        r = rotation_between(s["axis"], target_axis)
        return rigid(r, d["center"] - r @ s["center"]), 0.0, [(0, 0)]
    best = None
    perms = itertools.permutations(range(len(dst)), n) if len(dst) <= 6 else [tuple(range(n))]
    sc = np.array([c["center"] for c in src[:n]])
    sa = np.array([c["axis"] for c in src[:n]])
    scale = max(float(np.linalg.norm(sc.max(0) - sc.min(0))), 1.0)
    for p in perms:
        dc = np.array([dst[j]["center"] for j in p])
        da = np.array([dst[j]["axis"] for j in p]) * (-1 if flip else 1)
        # points + extrémités d'axe (poids des directions comparable à la taille du motif)
        m = kabsch(np.vstack([sc, sc + sa * scale]), np.vstack([dc, dc + da * scale]))
        err = float(np.sqrt(((apply(m, sc) - dc) ** 2).sum(1).mean()))
        rad = sum(abs(src[i]["radius"] - dst[j]["radius"]) for i, j in enumerate(p))
        # à égalité (motif symétrique : trous identiques), on garde la plus petite rotation
        angle = float(np.arccos(np.clip((np.trace(m[:3, :3]) - 1) / 2, -1, 1)))
        cost = err + 0.5 * rad + 1e-3 * scale * angle
        if best is None or cost < best[0]:
            best = (cost, m, err, list(enumerate(p)))
    return best[1], best[2], best[3]


# ================================================================= recalage de surfaces (ICP)
def _sample(mesh: Mesh, n: int, rng) -> tuple[np.ndarray, np.ndarray]:
    v, f = mesh.vertices, mesh.faces
    cr = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    a = np.linalg.norm(cr, axis=1)
    idx = rng.choice(len(f), size=n, p=a / a.sum())
    r1, r2 = rng.random(n), rng.random(n)
    s = np.sqrt(r1)
    w = np.column_stack([1 - s, s * (1 - r2), s * r2])
    pts = (v[f[idx]] * w[:, :, None]).sum(1)
    return pts, cr[idx] / np.maximum(a[idx], 1e-30)[:, None]


def icp(src: Mesh, dst: Mesh, iterations: int = 60, samples: int = 20_000, trim: float = 0.85,
        init: np.ndarray | None = None, tol: float = 1e-7):
    """ICP point-plan robuste (rejet des pires appariements). Renvoie (matrice, rms, recouvrement %)."""
    from .curves import SurfaceProjector
    rng = np.random.default_rng(1)
    pts, _ = _sample(src, min(samples, max(src.n_faces * 3, 500)), rng)
    pr = SurfaceProjector(dst)
    pr.k = min(pr.k, 12)
    m = np.eye(4) if init is None else init.copy()
    prev = np.inf
    rms = np.inf
    for _ in range(iterations):
        p = apply(m, pts)
        q, _, nq = pr.project(p)
        d = ((p - q) * nq).sum(1)
        dist = np.linalg.norm(p - q, axis=1)
        keep = dist <= np.quantile(dist, trim)
        p, q, nq, d = p[keep], q[keep], nq[keep], d[keep]
        # linéarisation : rotation petite (α, β, γ) + translation
        A = np.column_stack([np.cross(p, nq), nq])
        x, *_ = np.linalg.lstsq(A, -d, rcond=None)
        a, b, c = x[:3]
        rx = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
        ry = np.array([[np.cos(b), 0, np.sin(b)], [0, 1, 0], [-np.sin(b), 0, np.cos(b)]])
        rz = np.array([[np.cos(c), -np.sin(c), 0], [np.sin(c), np.cos(c), 0], [0, 0, 1]])
        step = rigid(rz @ ry @ rx, x[3:])
        m = step @ m
        rms = float(np.sqrt((d ** 2).mean()))
        if abs(prev - rms) < tol * max(1.0, rms) and np.abs(x).max() < 1e-7:
            break
        prev = rms
    p = apply(m, pts)
    q, _, _ = pr.project(p)
    dist = np.linalg.norm(p - q, axis=1)
    lo, hi = dst.bounds()
    near = float((dist <= max(1e-3 * np.linalg.norm(hi - lo), 0.05)).mean() * 100)
    return m, rms, near


def _pca_frame(mesh: Mesh):
    rng = np.random.default_rng(2)
    pts, _ = _sample(mesh, 20_000, rng)
    c = pts.mean(0)
    _, vec = np.linalg.eigh(np.cov((pts - c).T))
    return c, vec[:, ::-1]


def global_align(src: Mesh, dst: Mesh, iterations: int = 60):
    """Pré-alignement par centres + axes principaux (les 4 orientations sans miroir), puis ICP."""
    cs, fs = _pca_frame(src)
    cd, fd = _pca_frame(dst)
    best = None
    for sx, sy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        f2 = fs * np.array([sx, sy, 1])
        f2[:, 2] = np.cross(f2[:, 0], f2[:, 1])
        fd2 = fd.copy()
        fd2[:, 2] = np.cross(fd2[:, 0], fd2[:, 1])
        r = fd2 @ f2.T
        init = rigid(r, cd - r @ cs)
        m, rms, near = icp(src, dst, iterations=15, samples=5000, init=init)
        if best is None or rms < best[1]:
            best = (m, rms)
    return icp(src, dst, iterations=iterations, init=best[0])


# ================================================================= mesures
def circle_3pts(a, b, c):
    """Cercle passant par 3 points : (centre, rayon, normale du plan)."""
    a, b, c = (np.asarray(p, float) for p in (a, b, c))
    ab, ac = b - a, c - a
    n = np.cross(ab, ac)
    nn = n @ n
    if nn < 1e-18:
        raise ValueError("Les 3 points sont alignés.")
    center = a + (np.cross(n, ab) * (ac @ ac) + np.cross(ac, n) * (ab @ ab)) / (2 * nn)
    return center, float(np.linalg.norm(center - a)), n / np.sqrt(nn)


def angle_3pts(a, b, c) -> float:
    """Angle en b (degrés) entre ba et bc."""
    u, v = np.asarray(a, float) - b, np.asarray(c, float) - b
    cos = u @ v / max(np.linalg.norm(u) * np.linalg.norm(v), 1e-30)
    return float(np.degrees(np.arccos(np.clip(cos, -1, 1))))
