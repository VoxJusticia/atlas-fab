"""Opérations à partir d'une courbe sur surface : découpe exacte, tube."""
from __future__ import annotations

import numpy as np
import pymeshlab as ml
from scipy import sparse
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from ..core.curves import CurveData
from ..core.mesh import Mesh
from .base import OpResult, Operation, Param, register


# =================================================================== utilitaires
def _segments(cd: CurveData):
    P, N = cd.points, cd.normals
    if cd.closed:
        return P, np.roll(P, -1, 0), N, np.roll(N, -1, 0)
    return P[:-1], P[1:], N[:-1], N[1:]


def _vertex_normals(mesh: Mesh) -> np.ndarray:
    v, f = mesh.vertices, mesh.faces
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    vn = np.zeros_like(v)
    for k in range(3):
        np.add.at(vn, f[:, k], fn)
    ln = np.linalg.norm(vn, axis=1, keepdims=True)
    ln[ln == 0] = 1
    return vn / ln


def refine_near_curve(mesh: Mesh, cd: CurveData, target: float, max_iter: int = 6) -> Mesh:
    """Subdivise les triangles proches de la courbe jusqu'à des arêtes <= target (forme inchangée)."""
    tree = cKDTree(cd.points)
    cur = mesh
    for _ in range(max_iter):
        v, f = cur.vertices, cur.faces
        e = np.stack([np.linalg.norm(v[f[:, i]] - v[f[:, (i + 1) % 3]], axis=1) for i in range(3)], 1).max(1)
        d, _ = tree.query(v[f].mean(axis=1))
        near = d < 3 * target + e
        if not (near & (e > target * 1.05)).any():
            break
        ms = ml.MeshSet()
        ms.add_mesh(ml.Mesh(vertex_matrix=v, face_matrix=f.astype(np.int32), f_scalar_array=near.astype(float)))
        ms.compute_selection_by_condition_per_face(condselect="(fq > 0.5)")
        ms.meshing_surface_subdivision_midpoint(iterations=1, threshold=ml.PureValue(float(target)), selected=True)
        cur = Mesh.from_meshlab(ms)
    return cur


def signed_field(mesh: Mesh, cd: CurveData, band: float) -> np.ndarray:
    """Distance signée à la « cloison » portée par la courbe (NaN loin de la courbe).

    Le signe indique de quel côté de la courbe se trouve le sommet, vu depuis l'extérieur de la surface.
    """
    A, B, NA, NB = _segments(cd)
    nseg = len(A)
    V = mesh.vertices
    vn = _vertex_normals(mesh)
    seg_len = np.linalg.norm(B - A, axis=1)
    tree = cKDTree((A + B) / 2)
    k = int(min(8, nseg))
    _, idx = tree.query(V, k=k, distance_upper_bound=band + seg_len.max())
    idx = idx.reshape(len(V), -1)
    ok = idx < nseg
    idx = np.where(ok, idx, 0)
    a, b = A[idx], B[idx]
    ab = b - a
    t = np.clip(((V[:, None] - a) * ab).sum(-1) / np.maximum((ab * ab).sum(-1), 1e-30), 0, 1)
    q = a + ab * t[..., None]
    d = np.linalg.norm(V[:, None] - q, axis=-1)
    d = np.where(ok, d, np.inf)
    best = d.argmin(1)
    rows = np.arange(len(V))
    s, tt, qq, dd = idx[rows, best], t[rows, best], q[rows, best], d[rows, best]
    T = (B[s] - A[s]) / np.maximum(seg_len[s], 1e-30)[:, None]
    n = NA[s] * (1 - tt)[:, None] + NB[s] * tt[:, None]
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    side = np.cross(n, T)
    f = ((V - qq) * side).sum(1)
    valid = (dd < band) & ((vn * n).sum(1) > 0.3)
    if not cd.closed:  # pas de découpe au-delà des extrémités d'une courbe ouverte
        valid &= ~(((s == 0) & (tt <= 0)) | ((s == nseg - 1) & (tt >= 1)))
    f[~valid] = np.nan
    return f


def split_along(mesh: Mesh, F: np.ndarray, tol: float):
    """Coupe les triangles traversés par F = 0. Renvoie (maillage, arêtes de coupe, côté de chaque face)."""
    F = F.copy()
    near0 = np.abs(F) < tol
    F[near0] = tol  # aucun sommet exactement sur la coupe : chaque triangle coupé a un sommet isolé
    v, faces = mesh.vertices, mesh.faces
    Ff = F[faces]
    valid = ~np.isnan(Ff).any(1)
    sg = np.sign(np.nan_to_num(Ff))
    crossing = valid & (sg.min(1) < 0) & (sg.max(1) > 0)
    keep = faces[~crossing]
    keep_side = np.where(valid[~crossing], sg[~crossing][:, 0], 0)

    tri = faces[crossing]
    s = sg[crossing]
    # sommet isolé : celui dont le signe diffère des deux autres
    lone = np.where(s[:, 0] == s[:, 1], 2, np.where(s[:, 0] == s[:, 2], 1, 0))
    r = np.arange(len(tri))
    a, b, c = tri[r, lone], tri[r, (lone + 1) % 3], tri[r, (lone + 2) % 3]

    # nouveaux sommets sur les arêtes coupées (partagés entre triangles voisins)
    ea = np.sort(np.stack([a, b], 1), 1)
    ec = np.sort(np.stack([a, c], 1), 1)
    edges = np.vstack([ea, ec])
    uniq, inv = np.unique(edges, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    fa, fb = F[uniq[:, 0]], F[uniq[:, 1]]
    tpar = fa / (fa - fb)
    newv = v[uniq[:, 0]] + (v[uniq[:, 1]] - v[uniq[:, 0]]) * tpar[:, None]
    base = len(v)
    pab = base + inv[: len(tri)]
    pac = base + inv[len(tri):]

    t1 = np.stack([a, pab, pac], 1)
    t2 = np.stack([pab, b, c], 1)
    t3 = np.stack([pab, c, pac], 1)
    side_lone = s[r, lone]
    out_v = np.vstack([v, newv])
    out_f = np.vstack([keep, t1, t2, t3])
    side = np.concatenate([keep_side, side_lone, -side_lone, -side_lone])
    cut_edges = np.sort(np.stack([pab, pac], 1), 1)
    return Mesh(out_v, out_f), cut_edges, side


def regions(mesh: Mesh, cut_edges: np.ndarray) -> np.ndarray:
    """Composantes de faces, les arêtes de coupe faisant barrière."""
    f = mesh.faces
    m = len(f)
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    fid = np.tile(np.arange(m), 3)
    nv = mesh.n_vertices + 1
    key = e[:, 0] * nv + e[:, 1]
    cut_key = cut_edges[:, 0] * nv + cut_edges[:, 1]
    keep = ~np.isin(key, cut_key)
    key, fid = key[keep], fid[keep]
    order = np.argsort(key, kind="stable")
    ks, fs = key[order], fid[order]
    same = ks[1:] == ks[:-1]
    g = sparse.csr_matrix((np.ones(same.sum(), dtype=np.int8), (fs[:-1][same], fs[1:][same])), shape=(m, m))
    _, labels = connected_components(g, directed=False)
    return labels


def _face_areas(mesh: Mesh) -> np.ndarray:
    v, f = mesh.vertices, mesh.faces
    return np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1) / 2


def _compact(mesh: Mesh, mask: np.ndarray) -> Mesh:
    faces = mesh.faces[mask]
    used, local = np.unique(faces, return_inverse=True)
    return Mesh(mesh.vertices[used], local.reshape(-1, 3))


def cut_with_curve(mesh: Mesh, curve: CurveData, refine: bool = True):
    """Insère la courbe dans le maillage. Renvoie (maillage coupé, masque de la zone intérieure)."""
    if not curve.closed:
        raise ValueError("La découpe demande une courbe fermée (cochez « Fermée »).")
    e = mesh.edge_lengths()
    spacing = float(np.median(np.linalg.norm(np.diff(curve.points, axis=0), axis=1)))
    target = max(min(float(np.median(e)), 2 * spacing), 1e-6)
    work = refine_near_curve(mesh, curve, target) if refine else mesh
    e2 = work.edge_lengths()
    v, f = work.vertices, work.faces
    tree = cKDTree(curve.points)
    d, _ = tree.query(v[f].mean(axis=1))
    near_edge = np.stack([np.linalg.norm(v[f[:, i]] - v[f[:, (i + 1) % 3]], axis=1) for i in range(3)], 1).max(1)
    local_max = near_edge[d < 4 * target + near_edge].max(initial=float(np.median(e2)))
    band = 2.5 * max(local_max, spacing)
    F = signed_field(work, curve, band)
    cut, cut_edges, side = split_along(work, F, tol=1e-5 * float(np.median(e2)))
    if len(cut_edges) == 0:
        raise ValueError("La courbe ne coupe aucun triangle.")
    labels = regions(cut, cut_edges)
    pos = set(np.unique(labels[side > 0]).tolist())
    neg = set(np.unique(labels[side < 0]).tolist())
    # composantes réellement bordées par la coupe d'un seul côté
    touching = np.zeros(labels.max() + 1, bool)
    touching[labels[len(cut.faces) - 3 * len(cut_edges):]] = True
    pos = {c for c in pos if touching[c]}
    neg = {c for c in neg if touching[c]}
    if pos & neg or not pos or not neg:
        raise ValueError("La courbe ne sépare pas la surface en deux zones (courbe qui se croise ? "
                         "trop proche d'un bord ?). Pour une bande, dessinez ses deux bords (deux courbes) : "
                         "« Choisir zone » propose alors de cliquer la zone entre elles.")
    areas = np.bincount(labels, weights=_face_areas(cut), minlength=labels.max() + 1)
    inside = pos if sum(areas[list(pos)]) <= sum(areas[list(neg)]) else neg
    mask = np.isin(labels, list(inside))
    return cut, mask


def _extended(cd: CurveData, ext: float) -> CurveData:
    """Courbe ouverte prolongée tout droit de « ext » à chaque bout (pour rejoindre une autre courbe)."""
    if cd.closed or len(cd.points) < 2 or ext <= 0:
        return cd
    P, N = cd.points, cd.normals
    t0 = P[0] - P[1]
    t1 = P[-1] - P[-2]
    t0 /= max(np.linalg.norm(t0), 1e-30)
    t1 /= max(np.linalg.norm(t1), 1e-30)
    F = cd.faces
    return CurveData(np.vstack([P[0] + t0 * ext, P, P[-1] + t1 * ext]), np.vstack([N[:1], N, N[-1:]]),
                     np.r_[F[:1], F, F[-1:]], False, cd.controls)


def cut_with_curves(mesh: Mesh, curves: list[CurveData], refine: bool = True):
    """Insère toutes les courbes (ouvertes ou fermées) dans le maillage.

    Renvoie (maillage coupé, étiquette de région de chaque face, arêtes de coupe) : les régions sont les
    morceaux de surface délimités par les courbes (et leurs croisements)."""
    curves = [c for c in curves if len(c.points) >= 2]
    if not curves:
        raise ValueError("Aucune courbe 3D sur la pièce.")
    e = mesh.edge_lengths()
    spacing = float(np.median(np.concatenate(
        [np.linalg.norm(np.diff(c.points, axis=0), axis=1) for c in curves])))
    target = max(min(float(np.median(e)), 2 * spacing), 1e-6)
    curves = [_extended(c, 3 * target) for c in curves]   # une courbe ouverte qui s'arrête juste avant une autre
    if refine:
        allp = np.vstack([c.points for c in curves])
        allc = CurveData(allp, np.vstack([c.normals for c in curves]), np.concatenate([c.faces for c in curves]),
                         False, allp)
        work = refine_near_curve(mesh, allc, target)
    else:
        work = mesh
    edges = np.zeros((0, 2), np.int64)
    for cd in curves:
        v, f = work.vertices, work.faces
        e2 = work.edge_lengths()
        d, _ = cKDTree(cd.points).query(v[f].mean(axis=1))
        near_edge = np.stack([np.linalg.norm(v[f[:, i]] - v[f[:, (i + 1) % 3]], axis=1) for i in range(3)], 1).max(1)
        local_max = near_edge[d < 4 * target + near_edge].max(initial=float(np.median(e2)))
        seg = np.linalg.norm(np.diff(cd.points, axis=0), axis=1)
        band = 2.5 * max(local_max, float(np.median(seg)))
        F = signed_field(work, cd, band)
        if not np.isfinite(F).any():
            continue
        tol = 1e-5 * float(np.median(e2))
        nv = work.n_vertices
        new, ce, _ = split_along(work, F, tol)
        if len(ce):
            # les anciennes arêtes de coupe traversées par la nouvelle courbe sont coupées en deux
            ff = F.copy()
            ff[np.abs(ff) < tol] = tol
            sg = np.sign(np.nan_to_num(ff))
            crossing = (np.isfinite(ff[edges]).all(1) & (sg[edges[:, 0]] * sg[edges[:, 1]] < 0)) if len(edges) \
                else np.zeros(0, bool)
            if crossing.any():
                # sommet inséré sur l'arête (a, b) : retrouvé par sa position
                a, b = edges[crossing, 0], edges[crossing, 1]
                fa, fb = ff[a], ff[b]
                p = work.vertices[a] + (work.vertices[b] - work.vertices[a]) * (fa / (fa - fb))[:, None]
                dd, mid = cKDTree(new.vertices[nv:]).query(p)
                mid = mid + nv
                edges = np.vstack([edges[~crossing], np.sort(np.stack([a, mid], 1), 1),
                                   np.sort(np.stack([mid, b], 1), 1)])
            edges = np.vstack([edges, ce])
            work = new
    if len(edges) == 0:
        raise ValueError("Les courbes ne coupent pas la surface.")
    labels = regions(work, edges)
    return work, labels, edges


def region_mask(labels: np.ndarray, chosen) -> np.ndarray:
    return np.isin(labels, list(chosen))


CUT_MODES = ["Sélectionner l'intérieur", "Séparer en 2 objets", "Garder l'intérieur", "Garder l'extérieur"]


def cut_op(mesh: Mesh, curve: CurveData | None = None, mode: str = CUT_MODES[0], refine: bool = True):
    if curve is None:
        raise ValueError("Dessinez d'abord une courbe sur l'objet (outil Courbe, touche C).")
    cut, inside = cut_with_curve(mesh, curve, refine)
    if mode == CUT_MODES[0]:
        return OpResult([cut], selection=inside)
    if mode == CUT_MODES[1]:
        return OpResult([_compact(cut, inside), _compact(cut, ~inside)], names=["intérieur", "extérieur"])
    if mode == CUT_MODES[2]:
        return _compact(cut, inside)
    return _compact(cut, ~inside)


register(Operation(
    "curve_cut", "Découper selon la courbe…", "découpé", cut_op,
    [Param("mode", "Résultat", CUT_MODES[0], choices=CUT_MODES,
           tip="Sélectionner : la zone intérieure devient la sélection (à épaissir, supprimer, extraire…).\n"
               "L'intérieur est la plus petite des deux zones ; « Inverser la sélection » donne l'autre."),
     Param("refine", "Raffiner le long de la courbe", True,
           tip="Découpe plus fidèle à la courbe : les triangles proches sont subdivisés avant la coupe.")],
    menu="Courbes", uses_curve=True,
    description="Coupe le maillage exactement le long de la courbe (pas en escalier sur les arêtes).",
))


# =================================================================== tube
def _rmf(P: np.ndarray, T: np.ndarray, r0: np.ndarray, closed: bool) -> np.ndarray:
    """Repères à rotation minimale (double réflexion, Wang et al. 2008)."""
    R = np.zeros_like(P)
    R[0] = r0
    for i in range(len(P) - 1):
        v1 = P[i + 1] - P[i]
        c1 = v1 @ v1
        if c1 < 1e-30:
            R[i + 1] = R[i]
            continue
        rl = R[i] - (2 / c1) * (v1 @ R[i]) * v1
        tl = T[i] - (2 / c1) * (v1 @ T[i]) * v1
        v2 = T[i + 1] - tl
        c2 = v2 @ v2
        R[i + 1] = rl if c2 < 1e-30 else rl - (2 / c2) * (v2 @ rl) * v2
    if closed:  # répartit la torsion résiduelle pour refermer proprement
        end = R[-1] - (R[-1] @ T[0]) * T[0]
        end /= np.linalg.norm(end)
        b0 = np.cross(T[0], R[0])
        ang = np.arctan2(end @ b0, end @ R[0])
        frac = np.arange(len(P)) / len(P)
        B = np.cross(T, R)
        th = -ang * frac
        R = R * np.cos(th)[:, None] + B * np.sin(th)[:, None]
    return R


def tube(mesh: Mesh, curve: CurveData | None = None, radius: float = 1.0, offset: float = 0.0,
         sides: int = 24) -> Mesh:
    if curve is None:
        raise ValueError("Dessinez d'abord une courbe sur l'objet (outil Courbe, touche C).")
    P = curve.points + curve.normals * float(offset)
    closed = curve.closed
    if closed:
        T = np.roll(P, -1, 0) - np.roll(P, 1, 0)
    else:
        T = np.gradient(P, axis=0)
    T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-30)
    n0 = curve.normals[0] - (curve.normals[0] @ T[0]) * T[0]
    if np.linalg.norm(n0) < 1e-9:
        n0 = np.cross(T[0], [1, 0, 0]) if abs(T[0][0]) < 0.9 else np.cross(T[0], [0, 1, 0])
    R = _rmf(P, T, n0 / np.linalg.norm(n0), closed)
    Bn = np.cross(T, R)
    k = int(sides)
    ang = np.linspace(0, 2 * np.pi, k, endpoint=False)
    ring = (np.cos(ang)[None, :, None] * R[:, None, :] + np.sin(ang)[None, :, None] * Bn[:, None, :]) * radius
    verts = (P[:, None, :] + ring).reshape(-1, 3)
    n = len(P)
    i = np.arange(n if closed else n - 1)[:, None]
    j = np.arange(k)[None, :]
    a = i * k + j
    b = i * k + (j + 1) % k
    c = ((i + 1) % n) * k + j
    d = ((i + 1) % n) * k + (j + 1) % k
    faces = np.vstack([np.stack([a, c, b], -1).reshape(-1, 3), np.stack([b, c, d], -1).reshape(-1, 3)])
    if not closed:  # bouchons
        c0, c1 = len(verts), len(verts) + 1
        verts = np.vstack([verts, P[0], P[-1]])
        jj = np.arange(k)
        cap0 = np.stack([np.full(k, c0), (jj + 1) % k, jj], 1)
        last = (n - 1) * k
        cap1 = np.stack([np.full(k, c1), last + jj, last + (jj + 1) % k], 1)
        faces = np.vstack([faces, cap0, cap1])
    out = Mesh(verts, faces)
    if out.volume() < 0:
        out = Mesh(out.vertices, out.faces[:, [0, 2, 1]])
    try:  # validation du solide par Manifold
        out = Mesh.from_manifold(out.to_manifold())
    except ValueError:
        pass
    return out


register(Operation(
    "curve_tube", "Tube autour de la courbe…", "tube", tube,
    [Param("radius", "Rayon", 1.0, 0.01, 1000, 0.25, suffix=" mm"),
     Param("offset", "Décalage depuis la surface", 0.0, -1000, 1000, 0.25, suffix=" mm",
           tip="0 = tube centré sur la surface ; = rayon pour qu'il soit posé dessus."),
     Param("sides", "Facettes", 24, 6, 128, 2, decimals=0)],
    menu="Courbes", uses_curve=True, always_new=True,
    description="Crée un nouvel objet : tube plein qui suit la courbe (repères sans torsion).",
))


# =================================================================== anneau (bande posée sur la surface)
RING_PROFILES = ["Rectangle", "Arrondi (demi-rond)", "Chanfreiné"]


def ring(mesh: Mesh, curve: CurveData | None = None, width: float = 4.0, height: float = 2.0,
         offset: float = 0.0, profile: str = RING_PROFILES[0], fuse: bool = False) -> Mesh:
    """Bande de section (largeur × hauteur) qui suit la courbe EN RESTANT ORIENTÉE SUR LA SURFACE :
    la largeur est tangente à la surface, la hauteur suit la normale locale (contrairement au tube)."""
    if curve is None:
        raise ValueError("Dessinez d'abord une courbe sur l'objet (outil Courbe, touche C).")
    P = curve.points
    N = curve.normals / np.maximum(np.linalg.norm(curve.normals, axis=1, keepdims=True), 1e-30)
    closed = curve.closed
    T = (np.roll(P, -1, 0) - np.roll(P, 1, 0)) if closed else np.gradient(P, axis=0)
    T /= np.maximum(np.linalg.norm(T, axis=1, keepdims=True), 1e-30)
    N = N - (N * T).sum(1, keepdims=True) * T                   # normale ⟂ tangente
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-30)
    B = np.cross(T, N)
    w, h, o = width / 2, float(height), float(offset)
    sink = -0.02 * h - 0.05 * max(w, h) if fuse else 0.0      # légère pénétration : fusion franche
    if profile == RING_PROFILES[1]:
        a = np.linspace(0, np.pi, 17)
        prof = np.column_stack([np.cos(a) * w, np.sin(a) * h])
        prof = np.vstack([prof, [[-w, sink], [w, sink]]])
    elif profile == RING_PROFILES[2]:
        c = min(w, h) * 0.35
        prof = np.array([[w, sink], [w, h - c], [w - c, h], [-w + c, h], [-w, h - c], [-w, sink]])
    else:
        prof = np.array([[w, sink], [w, h], [-w, h], [-w, sink]])
    prof[:, 1] += o
    k = len(prof)
    verts = (P[:, None, :] + prof[None, :, 0, None] * B[:, None, :] + prof[None, :, 1, None] * N[:, None, :])
    verts = verts.reshape(-1, 3)
    n = len(P)
    i = np.arange(n if closed else n - 1)[:, None]
    j = np.arange(k)[None, :]
    a_, b_ = i * k + j, i * k + (j + 1) % k
    c_, d_ = ((i + 1) % n) * k + j, ((i + 1) % n) * k + (j + 1) % k
    faces = np.vstack([np.stack([a_, c_, b_], -1).reshape(-1, 3), np.stack([b_, c_, d_], -1).reshape(-1, 3)])
    if not closed:                                                 # bouchons (polygone convexe en éventail)
        c0 = len(verts)
        verts = np.vstack([verts, verts[:k].mean(0), verts[(n - 1) * k:].mean(0)])
        jj = np.arange(k)
        last = (n - 1) * k
        faces = np.vstack([faces, np.stack([np.full(k, c0), (jj + 1) % k, jj], 1),
                           np.stack([np.full(k, c0 + 1), last + jj, last + (jj + 1) % k], 1)])
    out = Mesh(verts, faces)
    if out.volume() < 0:
        out = Mesh(out.vertices, out.faces[:, [0, 2, 1]])
    try:
        out = Mesh.from_manifold(out.to_manifold())
    except ValueError:
        pass
    if fuse:
        return Mesh.from_manifold(mesh.to_manifold() + out.to_manifold())
    return out


register(Operation(
    "curve_ring", "Anneau / bande le long de la courbe…", "anneau", ring,
    [Param("width", "Largeur (sur la surface)", 4.0, 0.01, 1000, 0.5, suffix=" mm"),
     Param("height", "Hauteur (selon la normale)", 2.0, 0.01, 1000, 0.25, suffix=" mm"),
     Param("offset", "Décalage depuis la surface", 0.0, -1000, 1000, 0.25, suffix=" mm",
           tip="0 = posé sur la surface ; négatif = enfoncé ; = −hauteur pour une gorge à soustraire."),
     Param("profile", "Profil", RING_PROFILES[0], choices=RING_PROFILES),
     Param("fuse", "Fusionner avec la pièce", False,
           tip="Coché : la bande est ajoutée à la pièce (union). Sinon : nouvel objet (bande seule).")],
    menu="Courbes", uses_curve=True,
    description="Bande de section rectangulaire / arrondie qui épouse la surface le long de la courbe "
                "(collerette, renfort, bourrelet, gorge…).",
))


# =================================================================== extrusion de la zone fermée
EXTRUDE_DIRS = ["Normales locales (épaisseur constante)", "Normale moyenne (droite)"]
EXTRUDE_RESULTS = ["Ajouter à la pièce (bossage)", "Creuser la pièce (poche)", "Zone extrudée seule (nouvel objet)"]


def extrude_zone(mesh: Mesh, curve: CurveData | None = None, distance: float = 3.0,
                 direction: str = EXTRUDE_DIRS[0], result: str = EXTRUDE_RESULTS[0], voxel: float = 0.0) -> Mesh:
    """La zone enfermée par la courbe fermée est extrudée selon la normale (vers l'extérieur, ou vers
    l'intérieur pour une poche)."""
    from ..core.editmesh import extrude_faces
    from .region_ops import shell

    if curve is None:
        raise ValueError("Dessinez d'abord une courbe FERMÉE sur l'objet (outil Courbe, touche C).")
    cut, inside = cut_with_curve(mesh, curve)
    d = float(distance)
    pocket = result == EXTRUDE_RESULTS[1]
    if direction == EXTRUDE_DIRS[0]:
        eps = min(0.05 * d, 0.05)
        pad = shell(cut, inside, -d, eps, voxel) if pocket else shell(cut, inside, -eps, d, voxel)
    else:
        zone = _compact(cut, inside)
        fm = np.ones(zone.n_faces, bool)
        top, _ = extrude_faces(zone, fm, -d if pocket else d, along="normal")
        # fond = zone d'origine retournée : solide fermé
        pad = Mesh(top.vertices, np.vstack([top.faces, zone.faces[:, [0, 2, 1]]]))
        if pad.volume() < 0:
            pad = Mesh(pad.vertices, pad.faces[:, [0, 2, 1]])
        try:
            pad = Mesh.from_manifold(pad.to_manifold())
        except ValueError as exc:
            raise ValueError("Extrusion non fermée : essayez « Normales locales ».") from exc
    if result == EXTRUDE_RESULTS[2]:
        return pad
    body = mesh.to_manifold()
    return Mesh.from_manifold(body - pad.to_manifold() if pocket else body + pad.to_manifold())


register(Operation(
    "curve_extrude_zone", "Extruder la zone fermée par la courbe…", "extrudé", extrude_zone,
    [Param("distance", "Hauteur / profondeur", 3.0, 0.01, 1000, 0.5, suffix=" mm"),
     Param("direction", "Direction", EXTRUDE_DIRS[0], choices=EXTRUDE_DIRS,
           tip="Normales locales : épaisseur constante partout, même sur une zone courbe.\n"
               "Normale moyenne : extrusion droite (parois parallèles)."),
     Param("result", "Résultat", EXTRUDE_RESULTS[0], choices=EXTRUDE_RESULTS),
     Param("voxel", "Résolution (0 = auto)", 0.0, 0.0, 10, 0.05, suffix=" mm")],
    menu="Courbes", uses_curve=True,
    description="Pousse (ou creuse) la zone enfermée par la courbe fermée, le long de la normale.",
))


def select_zone(mesh: Mesh, curve: CurveData | None = None):
    return cut_op(mesh, curve, CUT_MODES[0], True)


register(Operation(
    "curve_select_zone", "Sélectionner la zone fermée", "zone", select_zone, [],
    menu="Courbes", uses_curve=True, quick=True,
    description="La zone enfermée par la courbe fermée devient la sélection (le maillage est découpé "
                "exactement le long de la courbe). Avec plusieurs courbes sur la pièce : cliquez la zone voulue, "
                "par exemple la bande entre deux courbes.",
))
