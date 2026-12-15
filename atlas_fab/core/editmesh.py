"""Édition directe du maillage (type Blender) : sommets, arêtes, faces.

La sélection d'édition est un ensemble d'éléments d'un type donné (indices de sommets, paires de
sommets pour les arêtes, indices de faces). Toutes les fonctions sont pures : (vertices, faces) ->
nouveau maillage, en coordonnées monde.

Influence douce (« proportional editing ») : les sommets non sélectionnés à moins de `radius` de la
sélection suivent le mouvement avec un poids qui décroît en douceur (1 -> 0).
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

from .mesh import Mesh

MODES = ("vertex", "edge", "face")


# ================================================================= topologie
def unique_edges(faces: np.ndarray) -> np.ndarray:
    e = np.sort(np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    return np.unique(e, axis=0)


def vertex_mask(mesh: Mesh, mode: str, sel: np.ndarray) -> np.ndarray:
    """Sélection (du mode donné) -> masque des sommets concernés."""
    m = np.zeros(mesh.n_vertices, bool)
    if sel is None or len(sel) == 0:
        return m
    if mode == "vertex":
        m[sel] = True
    elif mode == "edge":
        m[np.asarray(sel).reshape(-1)] = True
    else:
        m[mesh.faces[sel].reshape(-1)] = True
    return m


def faces_of(mesh: Mesh, mode: str, sel: np.ndarray) -> np.ndarray:
    """Faces concernées par la sélection (pour supprimer, subdiviser, extruder)."""
    f = mesh.faces
    if sel is None or len(sel) == 0:
        return np.zeros(len(f), bool)
    if mode == "face":
        m = np.zeros(len(f), bool)
        m[sel] = True
        return m
    vm = vertex_mask(mesh, mode, sel)
    if mode == "vertex":
        return vm[f].all(1)
    # arêtes : faces dont au moins 2 arêtes sont sélectionnées, ou dont les 3 sommets le sont
    return vm[f].all(1)


def convert(mesh: Mesh, mode_from: str, sel, mode_to: str):
    """Change le type d'élément en gardant la même zone."""
    if mode_from == mode_to:
        return sel
    vm = vertex_mask(mesh, mode_from, sel)
    if mode_to == "vertex":
        return np.nonzero(vm)[0]
    if mode_to == "edge":
        e = unique_edges(mesh.faces)
        return e[vm[e].all(1)]
    if mode_from == "vertex":
        return np.nonzero(vm[mesh.faces].all(1))[0]
    return np.nonzero(vm[mesh.faces].all(1))[0]


def grow(mesh: Mesh, mode: str, sel):
    vm = vertex_mask(mesh, mode, sel)
    touch = vm[mesh.faces].any(1)
    vm2 = np.zeros_like(vm)
    vm2[mesh.faces[touch].reshape(-1)] = True
    if mode == "face":
        return np.nonzero(vm[mesh.faces].any(1))[0]
    return convert(mesh, "vertex", np.nonzero(vm2)[0], mode)


def linked(mesh: Mesh, mode: str, sel):
    """Toute la partie connexe touchée par la sélection."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    f = mesh.faces
    n = mesh.n_vertices
    rows = np.concatenate([f[:, 0], f[:, 1], f[:, 2]])
    cols = np.concatenate([f[:, 1], f[:, 2], f[:, 0]])
    _, lab = connected_components(coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n)), directed=False)
    vm = vertex_mask(mesh, mode, sel)
    keep = np.isin(lab, np.unique(lab[vm]))
    return convert(mesh, "vertex", np.nonzero(keep)[0], mode)


# ================================================================= influence douce
def weights(v: np.ndarray, vm: np.ndarray, radius: float) -> np.ndarray:
    w = vm.astype(float)
    if radius <= 0 or not vm.any() or vm.all():
        return w
    d, _ = cKDTree(v[vm]).query(v[~vm], distance_upper_bound=radius)
    t = np.clip(1 - d / radius, 0, 1)
    t[~np.isfinite(d)] = 0
    w[~vm] = t * t * (3 - 2 * t)       # décroissance douce (smoothstep)
    return w


def vertex_normals(v: np.ndarray, f: np.ndarray) -> np.ndarray:
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    vn = np.zeros_like(v)
    for k in range(3):
        np.add.at(vn, f[:, k], fn)
    return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-30)


# ================================================================= transformations
def transform(mesh: Mesh, vm: np.ndarray, matrix: np.ndarray, radius: float = 0.0) -> Mesh:
    """Applique une transformation affine 4×4 aux sommets sélectionnés (avec influence douce)."""
    v = mesh.vertices
    w = weights(v, vm, radius)
    tv = v @ matrix[:3, :3].T + matrix[:3, 3]
    return Mesh(v + w[:, None] * (tv - v), mesh.faces.copy())


def translate(mesh: Mesh, vm, delta, radius=0.0) -> Mesh:
    m = np.eye(4)
    m[:3, 3] = delta
    return transform(mesh, vm, m, radius)


def scale(mesh: Mesh, vm, factors, center=None, radius=0.0) -> Mesh:
    c = mesh.vertices[vm].mean(0) if center is None else np.asarray(center, float)
    s = np.diag(np.broadcast_to(np.asarray(factors, float), (3,)))
    m = np.eye(4)
    m[:3, :3] = s
    m[:3, 3] = c - s @ c
    return transform(mesh, vm, m, radius)


def rotate(mesh: Mesh, vm, axis, angle_deg, center=None, radius=0.0) -> Mesh:
    c = mesh.vertices[vm].mean(0) if center is None else np.asarray(center, float)
    a = np.asarray(axis, float)
    a /= np.linalg.norm(a)
    t = np.radians(angle_deg)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    R = np.eye(3) + np.sin(t) * K + (1 - np.cos(t)) * K @ K
    m = np.eye(4)
    m[:3, :3] = R
    m[:3, 3] = c - R @ c
    return transform(mesh, vm, m, radius)


def along_normal(mesh: Mesh, vm, distance: float, radius: float = 0.0) -> Mesh:
    v = mesh.vertices
    n = vertex_normals(v, mesh.faces)
    w = weights(v, vm, radius)
    return Mesh(v + (w * distance)[:, None] * n, mesh.faces.copy())


# ================================================================= topologie modifiée
def compact(v: np.ndarray, f: np.ndarray) -> Mesh:
    used = np.unique(f.reshape(-1))
    remap = -np.ones(len(v), np.int64)
    remap[used] = np.arange(len(used))
    return Mesh(v[used], remap[f])


def delete_faces(mesh: Mesh, fm: np.ndarray) -> Mesh:
    if fm.all():
        raise ValueError("Cela supprimerait tout l'objet.")
    return compact(mesh.vertices, mesh.faces[~fm])


def extrude_faces(mesh: Mesh, fm: np.ndarray, distance: float, along: str = "normal"):
    """Extrusion de la région de faces : les faces sont décollées et reliées par des parois.

    along = "normal" (normale moyenne de la région) ou "vertex" (chaque sommet suit sa normale :
    épaisseur constante sur une zone courbe). Renvoie (maillage, indices des nouvelles faces du dessus).
    La pièce reste fermée si elle l'était.
    """
    v, f = mesh.vertices, mesh.faces
    if not fm.any():
        raise ValueError("Aucune face à extruder.")
    region = f[fm]
    rv = np.unique(region.reshape(-1))
    new_index = -np.ones(len(v), np.int64)
    new_index[rv] = len(v) + np.arange(len(rv))
    # arêtes de bord de la région : arêtes orientées dont l'inverse n'est pas dans la région
    he = np.vstack([region[:, [0, 1]], region[:, [1, 2]], region[:, [2, 0]]])
    code = he[:, 0] * len(v) + he[:, 1]
    rev = he[:, 1] * len(v) + he[:, 0]
    border = he[~np.isin(code, rev)]
    top = new_index[region]
    a, b = border[:, 0], border[:, 1]
    a2, b2 = new_index[a], new_index[b]
    sides = np.vstack([np.column_stack([a, b, b2]), np.column_stack([a, b2, a2])])
    fn = np.cross(v[region[:, 1]] - v[region[:, 0]], v[region[:, 2]] - v[region[:, 0]])
    if along == "normal":
        n = fn.sum(0)
        n /= max(np.linalg.norm(n), 1e-30)
        offs = np.broadcast_to(n * distance, (len(rv), 3))
    else:
        vn = vertex_normals(v, region)
        offs = vn[rv] * distance
    nv = np.vstack([v, v[rv] + offs])
    keep = f[~fm]
    nf = np.vstack([keep, top, sides])
    out = Mesh(nv, nf)
    top_ids = np.arange(len(keep), len(keep) + len(top))
    return out, top_ids


def merge(mesh: Mesh, vm: np.ndarray, at=None) -> Mesh:
    """Fusionne les sommets sélectionnés en un seul (au centre, ou au point donné)."""
    if vm.sum() < 2:
        raise ValueError("Sélectionnez au moins 2 sommets à fusionner.")
    v = mesh.vertices.copy()
    idx = np.nonzero(vm)[0]
    keep = idx[0]
    v[keep] = v[idx].mean(0) if at is None else at
    remap = np.arange(len(v))
    remap[idx] = keep
    f = remap[mesh.faces]
    ok = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])
    return compact(v, f[ok])


def subdivide(mesh: Mesh, fm: np.ndarray):
    """Coupe chaque face sélectionnée en 4 (milieux des arêtes) ; les voisines sont recoupées pour rester
    conformes (pas de sommet en T). Renvoie (maillage, masque des faces issues de la sélection)."""
    v, f = mesh.vertices, mesh.faces
    sel_f = f[fm]
    e_sel = np.sort(np.vstack([sel_f[:, [0, 1]], sel_f[:, [1, 2]], sel_f[:, [2, 0]]]), axis=1)
    e_sel = np.unique(e_sel, axis=0)
    key = e_sel[:, 0] * len(v) + e_sel[:, 1]
    mids = (v[e_sel[:, 0]] + v[e_sel[:, 1]]) / 2
    mid_id = dict(zip(key.tolist(), range(len(v), len(v) + len(e_sel))))
    nv = np.vstack([v, mids])

    def m(a, b):
        k = min(a, b) * len(v) + max(a, b)
        return mid_id.get(k, -1)

    out, flag = [], []
    for i, (a, b, c) in enumerate(f):
        ab, bc, ca = m(a, b), m(b, c), m(c, a)
        cut = [x >= 0 for x in (ab, bc, ca)]
        n = sum(cut)
        s = bool(fm[i])
        if n == 0:
            out.append((a, b, c))
        elif n == 3:
            out += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        elif n == 1:
            if ab >= 0:
                out += [(a, ab, c), (ab, b, c)]
            elif bc >= 0:
                out += [(b, bc, a), (bc, c, a)]
            else:
                out += [(c, ca, b), (ca, a, b)]
        else:   # 2 arêtes coupées
            if ab < 0:
                out += [(c, ca, bc), (ca, a, bc), (a, b, bc)]
            elif bc < 0:
                out += [(a, ab, ca), (ab, b, ca), (b, c, ca)]
            else:
                out += [(b, bc, ab), (bc, c, ab), (c, a, ab)]
        flag += [s] * {0: 1, 1: 2, 2: 3, 3: 4}[n]
    return Mesh(nv, np.array(out, np.int64)), np.array(flag, bool)


# ================================================================= créer : face, pont, sommet
def _orient_like_neighbours(mesh: Mesh, new_faces: np.ndarray) -> np.ndarray:
    """Retourne les nouvelles faces si elles regardent à l'opposé des faces voisines existantes (ou, à défaut,
    si leurs arêtes partagées ne sont pas parcourues en sens inverse des voisines)."""
    if len(new_faces) == 0 or mesh.n_faces == 0:
        return new_faces
    v, f = mesh.vertices, mesh.faces
    # 1) arêtes partagées : une face cohérente parcourt l'arête commune en sens inverse de sa voisine
    he_old = {(int(a), int(b)) for a, b in np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])}
    agree = disagree = 0
    for a, b, c in new_faces:
        for x, y in ((a, b), (b, c), (c, a)):
            if (int(y), int(x)) in he_old:
                agree += 1
            elif (int(x), int(y)) in he_old:
                disagree += 1
    if agree or disagree:
        return new_faces if agree >= disagree else new_faces[:, ::-1]
    # 2) sinon : normale moyenne des faces qui touchent ces sommets
    used = np.unique(new_faces)
    touch = np.isin(f, used).any(1)
    if not touch.any():
        return new_faces
    n_old = np.cross(v[f[touch, 1]] - v[f[touch, 0]], v[f[touch, 2]] - v[f[touch, 0]]).sum(0)
    n_new = np.cross(v[new_faces[:, 1]] - v[new_faces[:, 0]], v[new_faces[:, 2]] - v[new_faces[:, 0]]).sum(0)
    return new_faces if float(n_old @ n_new) >= 0 else new_faces[:, ::-1]


def _order_around(pts: np.ndarray) -> np.ndarray:
    """Ordre angulaire de points autour de leur centre, dans leur plan moyen."""
    c = pts.mean(0)
    _, _, vt = np.linalg.svd(pts - c)
    u, w = vt[0], vt[1]
    return np.argsort(np.arctan2((pts - c) @ w, (pts - c) @ u))


def make_face(mesh: Mesh, vm: np.ndarray):
    """« Créer une face » sur les sommets choisis (3 ou plus) : polygone rempli en éventail, orienté comme ses
    voisins. Renvoie (maillage, indices des nouvelles faces)."""
    idx = np.nonzero(vm)[0]
    if len(idx) < 3:
        raise ValueError("Sélectionnez au moins 3 sommets pour créer une face.")
    if len(idx) > 64:
        raise ValueError("Trop de sommets choisis (64 au plus) : pour boucher un grand trou, utilisez "
                         "Maillage › Remplir les trous.")
    v = mesh.vertices
    ring = idx[_order_around(v[idx])]
    if len(ring) == 3:
        new = ring[None, :]
    else:
        c = v[ring].mean(0)
        nv = np.vstack([v, c])
        k = len(v)
        new = np.c_[ring, np.roll(ring, -1), np.full(len(ring), k)]
        mesh = Mesh(nv, mesh.faces)
        v = nv
    new = _orient_like_neighbours(mesh, np.asarray(new, np.int64))
    out = Mesh(mesh.vertices, np.vstack([mesh.faces, new]))
    return out, np.arange(mesh.n_faces, out.n_faces)


def _chains(edges: np.ndarray) -> list[list[int]]:
    """Découpe un ensemble d'arêtes en chaînes ordonnées (ouvertes ou fermées)."""
    from collections import defaultdict
    adj = defaultdict(list)
    for a, b in edges:
        adj[int(a)].append(int(b))
        adj[int(b)].append(int(a))
    seen, out = set(), []
    starts = [v for v in adj if len(adj[v]) == 1] + list(adj)
    for s in starts:
        if s in seen:
            continue
        chain, prev, cur = [s], None, s
        seen.add(s)
        while True:
            nxt = [x for x in adj[cur] if x != prev and x not in seen]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            chain.append(cur)
            seen.add(cur)
        out.append(chain)
    return out


def bridge(mesh: Mesh, mode: str, sel):
    """« Pont » entre deux suites d'arêtes (ou de sommets) choisies : bande de triangles qui les relie.
    Boucles fermées (ex. deux bords de trou) ou chaînes ouvertes. Renvoie (maillage, indices des nouvelles faces)."""
    v = mesh.vertices
    if mode == "edge":
        edges = np.asarray(sel, np.int64).reshape(-1, 2)
    else:
        vm = vertex_mask(mesh, mode, sel)
        e = unique_edges(mesh.faces)
        edges = e[vm[e].all(1)]
    if len(edges) < 2:
        raise ValueError("Choisissez deux suites d'arêtes (ou de sommets) à relier.")
    chains = sorted(_chains(edges), key=len, reverse=True)
    chains = [c for c in chains if len(c) >= 2]
    if len(chains) != 2:
        raise ValueError(f"Il faut exactement deux suites séparées d'arêtes ({len(chains)} trouvée(s)) : "
                         "choisissez les deux bords à relier.")
    A, B = chains
    e_set = {tuple(sorted(x)) for x in edges.tolist()}
    closed_a = len(A) > 2 and tuple(sorted((A[0], A[-1]))) in e_set
    closed_b = len(B) > 2 and tuple(sorted((B[0], B[-1]))) in e_set
    if closed_a != closed_b:
        raise ValueError("Relier une boucle fermée à une chaîne ouverte n'est pas possible : choisissez deux boucles "
                         "ou deux chaînes.")
    A, B = np.array(A), np.array(B)
    if closed_a:
        # même sens de parcours, puis départ de B le plus proche du départ de A
        ca, cb = v[A].mean(0), v[B].mean(0)
        na = np.cross(v[A] - ca, v[np.roll(A, -1)] - ca).sum(0)
        nb = np.cross(v[B] - cb, v[np.roll(B, -1)] - cb).sum(0)
        if float(na @ nb) < 0:
            B = B[::-1]
        B = np.roll(B, -int(np.argmin(np.linalg.norm(v[B] - v[A[0]], axis=1))))
        A = np.r_[A, A[0]]
        B = np.r_[B, B[0]]
    elif np.linalg.norm(v[A[0]] - v[B[0]]) + np.linalg.norm(v[A[-1]] - v[B[-1]]) > \
            np.linalg.norm(v[A[0]] - v[B[-1]]) + np.linalg.norm(v[A[-1]] - v[B[0]]):
        B = B[::-1]

    def param(C):
        d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(v[C], axis=0), axis=1))]
        return d / max(d[-1], 1e-12)
    ta, tb = param(A), param(B)
    i = j = 0
    new = []
    while i < len(A) - 1 or j < len(B) - 1:                  # avance sur la chaîne « en retard »
        if j >= len(B) - 1 or (i < len(A) - 1 and ta[i + 1] <= tb[j + 1]):
            new.append((A[i], A[i + 1], B[j]))
            i += 1
        else:
            new.append((A[i], B[j + 1], B[j]))
            j += 1
    new = np.array([t for t in new if len(set(t)) == 3], np.int64)
    new = _orient_like_neighbours(mesh, new)
    out = Mesh(v, np.vstack([mesh.faces, new]))
    return out, np.arange(mesh.n_faces, out.n_faces)


def add_vertex(mesh: Mesh, face: int, point) -> tuple[Mesh, int]:
    """Nouveau sommet au point cliqué : sur une arête si le clic en est tout près (les deux faces voisines sont
    coupées), sinon au milieu de la face (coupée en trois). Renvoie (maillage, indice du nouveau sommet)."""
    v, f = mesh.vertices, mesh.faces
    p = np.asarray(point, float)
    a, b, c = f[face]
    tri = v[[a, b, c]]
    pairs = [(a, b), (b, c), (c, a)]
    dist = []
    for x, y in pairs:
        ab = v[y] - v[x]
        t = np.clip((p - v[x]) @ ab / max(ab @ ab, 1e-30), 0, 1)
        dist.append((np.linalg.norm(v[x] + t * ab - p), t))
    k = int(np.argmin([d for d, _ in dist]))
    size = float(np.min(np.linalg.norm(tri - np.roll(tri, 1, 0), axis=1)))
    nv = np.vstack([v, p])
    n = len(v)
    if dist[k][0] < 0.15 * size and 0.02 < dist[k][1] < 0.98:    # sur l'arête : on coupe l'arête
        x, y = pairs[k]
        x, y = int(x), int(y)
        out, keep = [], np.ones(len(f), bool)
        for i in np.nonzero(np.isin(f, [x, y]).sum(1) == 2)[0]:
            fa = [int(q) for q in f[i]]
            for s in range(3):
                if {fa[s], fa[(s + 1) % 3]} == {x, y}:
                    u, w, o = fa[s], fa[(s + 1) % 3], fa[(s + 2) % 3]
                    out += [(u, n, o), (n, w, o)]
                    keep[i] = False
        nf = np.vstack([f[keep], np.array(out, np.int64)]) if out else f
        return Mesh(nv, nf), n
    keep = np.ones(len(f), bool)
    keep[face] = False
    nf = np.vstack([f[keep], [[a, b, n], [b, c, n], [c, a, n]]])
    return Mesh(nv, nf), n
