"""Zones de surface délimitées par des courbes, à la manière de Silicast (outil web) : chaque courbe devient un
tracé géodésique sur les arêtes du maillage (plus courts chemins entre ses points), ces tracés font barrière et
découpent les sommets en régions ; les petites régions coincées le long d'un tracé lui sont rattachées.
On clique ensuite la ou les régions voulues. Le maillage n'est pas modifié : robuste même sur un scan lourd,
une courbe un peu décollée de la surface, ou des courbes qui se touchent."""
from __future__ import annotations

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree


def build_graph(V, F, weld=None):
    """Graphe des arêtes ; les sommets confondus (STL non soudé, ancienne découpe) sont reliés."""
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    if weld is None:
        weld = 1e-5 * float(np.linalg.norm(np.ptp(V, axis=0))) + 1e-9
    pairs = cKDTree(V).query_pairs(weld, output_type="ndarray")
    if len(pairs):
        e = np.vstack([e, pairs])
    e = np.unique(np.sort(e, axis=1), axis=0)
    e = e[e[:, 0] != e[:, 1]]
    w = np.maximum(np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1), 1e-12)
    n = len(V)
    return coo_matrix((np.r_[w, w], (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(n, n)).tocsr()


def _resample(P, closed, step):
    """Points régulièrement espacés de `step` le long de la polyligne."""
    P = np.asarray(P, float)
    if closed:
        P = np.vstack([P, P[:1]])
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
    s = np.r_[0, np.cumsum(seg)]
    if s[-1] < 1e-12:
        return P[:1]
    n = max(int(np.ceil(s[-1] / step)), 2 if not closed else 3)
    t = np.linspace(0, s[-1], n + 1)
    if closed:
        t = t[:-1]
    return np.column_stack([np.interp(t, s, P[:, k]) for k in range(3)])


def curve_path(G, V, tree, P, closed, step, comp=None):
    """Sommets du tracé géodésique suivant la courbe P (points proches de la surface). Pièce en plusieurs
    morceaux : la courbe reste sur le morceau qui porte la plupart de ses points."""
    Q = _resample(P, closed, step)
    idx = tree.query(Q)[1]
    if comp is not None:
        main = np.bincount(comp[idx]).argmax()
        if (comp[idx] != main).any():
            sub = np.nonzero(comp == main)[0]
            idx = sub[cKDTree(V[sub]).query(Q)[1]]
    idx = [int(i) for k, i in enumerate(idx) if k == 0 or i != idx[k - 1]]
    if closed and len(idx) > 1 and idx[0] == idx[-1]:
        idx.pop()
    if len(idx) < 2:
        return np.asarray(idx, np.int64)
    pairs = list(zip(idx, idx[1:] + ([idx[0]] if closed else [])))
    out = []
    srcs = sorted({a for a, _ in pairs})
    lim = 6.0 * step + 1e-9
    D, pred = dijkstra(G, indices=srcs, return_predecessors=True, limit=lim)
    row = {a: k for k, a in enumerate(srcs)}
    for a, b in pairs:
        r = row[a]
        if not np.isfinite(D[r, b]):                       # trop loin dans la limite : chemin complet
            d2, p2 = dijkstra(G, indices=[a], return_predecessors=True)
            if not np.isfinite(d2[0, b]):
                continue                                   # (ne devrait plus arriver : même morceau)
            pr = p2[0]
        else:
            pr = pred[r]
        q = [b]
        while q[-1] != a:
            q.append(int(pr[q[-1]]))
        out.extend(q[::-1][:-1] if (closed or (a, b) != pairs[-1]) else q[::-1])
    return np.asarray(out, np.int64)


def vertex_regions(G, barrier):
    """Étiquette de région par sommet (-1 = tracé) ; les petites régions sont rattachées au tracé."""
    n = G.shape[0]
    barrier = barrier.copy()
    keep = ~barrier
    sub = G[keep][:, keep]
    nc, lab_sub = connected_components(sub, directed=False)
    lab = -np.ones(n, np.int64)
    lab[keep] = lab_sub
    sizes = np.bincount(lab_sub, minlength=nc)
    min_n = max(20, 0.002 * n)
    small = np.zeros(n, bool)
    small[keep] = sizes[lab_sub] < min_n
    barrier |= small
    lab[small] = -1
    # renumérote 0..k-1
    u = np.unique(lab[lab >= 0])
    remap = -np.ones(max(int(lab.max()) + 1, 1), np.int64)
    remap[u] = np.arange(len(u))
    lab[lab >= 0] = remap[lab[lab >= 0]]
    return lab, barrier


def face_labels(F, vlab):
    """Région de chaque face : celle de ses sommets hors tracé (face tout sur le tracé : -1)."""
    L = vlab[F]
    return L.max(axis=1)


def zones(mesh, curves, step=None):
    """curves : liste de (points N×3 dans le repère du maillage, fermée). Renvoie (étiquettes de faces,
    barrière par sommet, arêtes du tracé, nombre de régions)."""
    V, F = mesh.vertices, mesh.faces
    G = build_graph(V, F)
    tree = cKDTree(V)
    if step is None:
        e = np.linalg.norm(V[F[:, 0]] - V[F[:, 1]], axis=1)
        step = max(float(np.median(e)) * 1.5, 1e-6)
    barrier = np.zeros(len(V), bool)
    edges = []
    _nc, comp = connected_components(G, directed=False)
    for P, closed in curves:
        if len(P) < 2:
            continue
        path = curve_path(G, V, tree, P, closed, step, comp)
        barrier[path] = True
        if len(path) > 1:
            e = np.stack([path, np.roll(path, -1)], 1) if closed else np.stack([path[:-1], path[1:]], 1)
            edges.append(e[e[:, 0] != e[:, 1]])
    if not barrier.any():
        raise ValueError("Aucune courbe sur la pièce.")
    vlab, barrier = vertex_regions(G, barrier)
    flab = face_labels(F, vlab)
    n = int(vlab.max()) + 1
    return flab, vlab, barrier, (np.vstack(edges) if edges else np.zeros((0, 2), np.int64)), n


def selection_mask(F, vlab, barrier, chosen):
    """Faces de la zone choisie, bordure (tracé) comprise : pas de trou le long des courbes."""
    inside = np.isin(vlab, list(chosen))
    ok = inside | barrier
    return ok[F].all(axis=1) & inside[F].any(axis=1)
