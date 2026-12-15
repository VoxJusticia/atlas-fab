"""Opérations sur une zone (sélection de faces) : épaissir, supprimer, extraire."""
from __future__ import annotations

import numpy as np

from ..core.mesh import Mesh
from .base import Operation, Param, register


def _patch(mesh: Mesh, mask: np.ndarray | None):
    """Sous-maillage des faces sélectionnées, réindexé."""
    faces = mesh.faces if mask is None else mesh.faces[mask]
    used, local = np.unique(faces, return_inverse=True)
    return mesh.vertices[used], local.reshape(-1, 3)


def _offset_normals(v: np.ndarray, f: np.ndarray) -> np.ndarray:
    """Normales de sommet corrigées pour que chaque face adjacente soit décalée d'au moins 1.

    Sur un coin de cube, la normale moyenne vaut (1,1,1)/√3 : sans correction, les faces
    ne bougeraient que de t/√3. On multiplie par 1 / min(n_sommet · n_face) (borné à 3).
    """
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    area2 = np.linalg.norm(fn, axis=1, keepdims=True)
    area2[area2 == 0] = 1
    unit = fn / area2
    # pondération par angle au sommet : robuste aux triangulations irrégulières
    vn = np.zeros_like(v)
    for k in range(3):
        a, b, c = f[:, k], f[:, (k + 1) % 3], f[:, (k + 2) % 3]
        e1, e2 = v[b] - v[a], v[c] - v[a]
        cosang = (e1 * e2).sum(1) / (np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1) + 1e-30)
        ang = np.arccos(np.clip(cosang, -1, 1))
        np.add.at(vn, a, unit * ang[:, None])
    ln = np.linalg.norm(vn, axis=1, keepdims=True)
    ln[ln == 0] = 1
    vn /= ln
    mindot = np.full(len(v), 1.0)
    for k in range(3):
        np.minimum.at(mindot, f[:, k], (vn[f[:, k]] * unit).sum(1))
    scale = 1.0 / np.clip(mindot, 1 / 3, 1.0)
    return vn * scale[:, None]


def make_slab(mesh: Mesh, mask: np.ndarray | None, lo: float, hi: float) -> Mesh:
    """Solide fermé entre la zone décalée de `lo` et de `hi` le long des normales (lo < hi)."""
    v, f = _patch(mesh, mask)
    if len(f) == 0:
        raise ValueError("La zone sélectionnée est vide.")
    vn = _offset_normals(v, f)
    n = len(v)
    verts = np.vstack([v + vn * lo, v + vn * hi])
    top = f + n
    bottom = f[:, [0, 2, 1]]
    # arêtes de bord de la zone : arête orientée dont l'inverse n'existe pas
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    key = e[:, 0] * n + e[:, 1]
    rkey = e[:, 1] * n + e[:, 0]
    bnd = e[~np.isin(key, rkey)]
    a, b = bnd[:, 0], bnd[:, 1]
    side1 = np.stack([a, b, b + n], axis=1)
    side2 = np.stack([a, b + n, a + n], axis=1)
    return Mesh(verts, np.vstack([top, bottom, side1, side2]))


def taubin(mesh: Mesh, steps: int = 3, lam: float = 0.5, mu: float = -0.53) -> Mesh:
    """Lissage de Taubin (sans rétrécissement), en numpy pur."""
    from scipy.sparse import coo_matrix, diags
    v, f = mesh.vertices.astype(float), mesh.faces
    if len(f) == 0:
        return mesh
    nv = len(v)
    r = np.concatenate([f[:, 0], f[:, 1], f[:, 2], f[:, 1], f[:, 2], f[:, 0]])
    c = np.concatenate([f[:, 1], f[:, 2], f[:, 0], f[:, 0], f[:, 1], f[:, 2]])
    A = coo_matrix((np.ones(len(r)), (r, c)), shape=(nv, nv)).tocsr()
    A.data[:] = 1.0
    deg = np.asarray(A.sum(1)).ravel()
    W = diags(1.0 / np.maximum(deg, 1)) @ A
    for _ in range(steps):
        for k in (lam, mu):
            v = v + k * (W @ v - v)
    return Mesh(v, f.copy())


def shell(mesh: Mesh, mask: np.ndarray | None, lo: float, hi: float, voxel: float = 0.0,
          lo_v: np.ndarray | None = None, hi_v: np.ndarray | None = None,
          rim_v: np.ndarray | None = None, keep_fn=None) -> Mesh:
    """Solide d'épaisseur EXACTEMENT constante entre lo et hi (mm, le long de la normale, lo < hi) d'une zone
    de surface. Champ de distance exacte à la zone (pas de décalage de sommets : aucune pointe, aucune
    variation d'épaisseur sur une surface bruitée) ; parois de bord perpendiculaires à la surface."""
    from scipy import ndimage

    from scipy.spatial import cKDTree

    from ..core.curves import SurfaceProjector, closest_on_triangles
    from .offset_ops import MAX_VOXELS, iso_surface

    faces0 = mesh.faces if mask is None else mesh.faces[mask]
    used, local = np.unique(faces0, return_inverse=True)
    v, f = mesh.vertices[used], local.reshape(-1, 3)
    if len(f) == 0:
        raise ValueError("La zone sélectionnée est vide.")
    patch = Mesh(v, f)
    # épaisseur variable : bornes par sommet (lo_v / hi_v, indexées comme mesh.vertices), interpolées au pied
    lo_p = None if lo_v is None else np.asarray(lo_v, float)[used]
    hi_p = None if hi_v is None else np.asarray(hi_v, float)[used]
    if lo_p is not None:
        lo = float(lo_p.min())
    if hi_p is not None:
        hi = float(hi_p.max())
    t = hi - lo
    if lo_p is not None or hi_p is not None:
        t = float(np.min((hi_p if hi_p is not None else hi) - (lo_p if lo_p is not None else lo)))
        if t <= 0:
            raise ValueError("Épaisseur nulle ou négative quelque part.")
    reach = max(abs(lo), abs(hi))
    size = float(np.max(v.max(0) - v.min(0)))
    h = float(voxel) if voxel > 0 else min(t / 4, max(size / 250, t / 8))
    pad = reach + 3 * h
    org = v.min(0) - pad
    n = np.ceil((v.max(0) + pad - org) / h).astype(int) + 1
    while int(np.prod(n)) > MAX_VOXELS:
        h *= 1.25
        pad = reach + 3 * h
        org = v.min(0) - pad
        n = np.ceil((v.max(0) + pad - org) / h).astype(int) + 1
    # voxels candidats : proches de la surface (échantillons denses de la zone, dilatés)
    near = np.zeros(n, bool)
    pr = SurfaceProjector(patch)
    a, b, c = pr.a, pr.b, pr.c
    el = np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)], 1).max(1)
    for k in np.unique(np.ceil(el / h).astype(int).clip(1, 400)):
        ids = np.nonzero(np.ceil(el / h).astype(int).clip(1, 400) == k)[0]
        i, j = np.meshgrid(np.arange(k + 1), np.arange(k + 1), indexing="ij")
        keep = i + j <= k
        wb, wc = i[keep] / k, j[keep] / k
        pts = (1 - wb - wc)[None, :, None] * a[ids, None] + wb[None, :, None] * b[ids, None] + wc[None, :, None] * c[ids, None]
        ijk = np.floor((pts.reshape(-1, 3) - org) / h + 0.5).astype(int)
        near[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = True
    r = int(np.ceil(reach / h)) + 2
    near = near.view(np.uint8)                              # dilatation cubique séparable (rapide)
    for ax in range(3):
        near = ndimage.maximum_filter1d(near, 2 * r + 1, axis=ax)
    near = near.astype(bool)
    idx = np.nonzero(near)
    P = org + np.stack(idx, 1) * h
    # arêtes de bord de la zone, par face
    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    key, rkey = e[:, 0] * len(v) + e[:, 1], e[:, 1] * len(v) + e[:, 0]
    is_b = (~np.isin(key, rkey)).reshape(3, -1).T          # (faces, 3) : arête k (k -> k+1) de bord ?
    if rim_v is not None:                                   # seuls ces sommets font de vrais bords (parois droites)
        rp = np.asarray(rim_v, bool)[used]
        for kk in range(3):
            is_b[:, kk] &= rp[f[:, kk]] & rp[f[:, (kk + 1) % 3]]
    field = np.full(n, 3 * h + reach, np.float32)
    import os
    from concurrent.futures import ThreadPoolExecutor
    kq = min(pr.k, 8)
    var = lo_p is not None or hi_p is not None
    if var:
        # épaisseur variable : bornes lissées DANS L'ESPACE (moyenne à noyau compact des sommets voisins du point),
        # continues partout. Interpolées au pied le plus proche, elles sauteraient au-dessus d'un pli (le pied passe
        # d'un flanc à l'autre) : falaise et pics dans la surface.
        vtree = cKDTree(v)
        R = reach + 2.0 * float(np.median(el)) + 2 * h
        lo_all = lo_p if lo_p is not None else np.full(len(v), lo)
        hi_all = hi_p if hi_p is not None else np.full(len(v), hi)

        def smooth_bounds(p, lo_foot, hi_foot):
            dd, ii = vtree.query(p, k=min(64, len(v)), distance_upper_bound=R)
            ok = np.isfinite(dd)
            r = np.where(ok, dd / R, 1.0)
            w = np.where(ok, (1 - r) ** 4 * (4 * r + 1), 0.0)            # Wendland C2
            ii = np.where(ok, ii, 0)
            ws = w.sum(1)
            has = ws > 1e-12
            lo_s = np.where(has, (w * lo_all[ii]).sum(1) / np.maximum(ws, 1e-30), lo_foot)
            hi_s = np.where(has, (w * hi_all[ii]).sum(1) / np.maximum(ws, 1e-30), hi_foot)
            return lo_s, hi_s
    tol = 1e-7 * (1 + size)

    def job(s0):
        p = P[s0:s0 + 20000]
        _, ix = pr.tree.query(p, k=kq)
        ix = pr.owner[ix.reshape(len(p), -1)]
        q = closest_on_triangles(p[:, None, :], a[ix], b[ix], c[ix])
        d2 = ((q - p[:, None, :]) ** 2).sum(-1)
        best = d2.argmin(1)
        rows = np.arange(len(p))
        fid = ix[rows, best]
        qq = q[rows, best]
        d = np.sqrt(d2[rows, best])
        side = ((p - qq) * pr.fn[fid]).sum(1)              # distance signée (> 0 : côté normale)
        sd = np.where(side >= 0, d, -d)
        rim = np.zeros(len(p), bool)                        # point le plus proche sur un bord de la zone
        corners = [a[fid], b[fid], c[fid]]
        for kk in range(3):
            m = is_b[fid, kk]
            if m.any():
                A, B = corners[kk][m], corners[(kk + 1) % 3][m]
                AB = B - A
                tt = np.clip(((qq[m] - A) * AB).sum(1) / np.maximum((AB * AB).sum(1), 1e-30), 0, 1)
                rim[m] |= np.linalg.norm(A + tt[:, None] * AB - qq[m], axis=1) < tol
        if lo_p is not None or hi_p is not None:            # bornes au pied : coordonnées barycentriques
            A0, B0, C0 = a[fid], b[fid], c[fid]
            v0, v1, v2 = B0 - A0, C0 - A0, qq - A0
            d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
            d20, d21 = (v2 * v0).sum(1), (v2 * v1).sum(1)
            den = np.where(np.abs(d00 * d11 - d01 * d01) < 1e-30, 1e-30, d00 * d11 - d01 * d01)
            wb = (d11 * d20 - d01 * d21) / den
            wc = (d00 * d21 - d01 * d20) / den
            W = np.clip(np.stack([1 - wb - wc, wb, wc], 1), 0, 1)
            W /= np.maximum(W.sum(1, keepdims=True), 1e-30)
            tri = f[fid]
            hi_q = (W * hi_p[tri]).sum(1) if hi_p is not None else hi
            lo_q = (W * lo_p[tri]).sum(1) if lo_p is not None else lo
            lo_q, hi_q = smooth_bounds(p, lo_q, hi_q)
            g = np.maximum(sd - hi_q, lo_q - sd)
        else:
            g = np.maximum(sd - hi, lo - sd)                # < 0 entre lo et hi
        g = np.where(rim & (np.abs(sd) > 1e-9), np.maximum(g, d), g)
        if keep_fn is not None:                             # zone interdite (ex. le creux d'une coque)
            g = np.where(keep_fn(p), g, np.maximum(g, h))
        return g.astype(np.float32)

    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
        vals = np.concatenate(list(ex.map(job, range(0, len(P), 20000))))
    field[idx] = vals
    out = iso_surface(field, org, h, 0.0)
    out = taubin(out, 3)
    try:
        out = Mesh.from_manifold(out.to_manifold().simplify(h / 20))
    except ValueError:
        pass
    return out


def thicken(mesh: Mesh, selection: np.ndarray | None = None, thickness: float = 2.0,
            direction: str = "Extérieur", voxel: float = 0.0) -> Mesh:
    t = float(thickness)
    if t <= 0:
        raise ValueError("L'épaisseur doit être positive.")
    if selection is not None and not selection.any():
        selection = None
    closed = mesh.boundary_edge_count() == 0
    if not closed:
        lo, hi = {"Extérieur": (0, t), "Intérieur": (-t, 0), "Centré": (-t / 2, t / 2)}[direction]
        slab = shell(mesh, selection, lo, hi, voxel)
        if selection is None or selection.all():
            return slab                                     # surface ouverte -> solide
        rest = Mesh(mesh.vertices, mesh.faces[~selection])  # le reste de la surface ouverte est gardé tel quel
        return _concat(rest, slab)
    if selection is None:                                   # tout l'objet fermé : décalage exact
        from .offset_ops import offset_mesh
        if direction == "Extérieur":
            return offset_mesh(mesh, t, voxel)
        if direction == "Intérieur":
            return offset_mesh(mesh, -t, voxel)
        return offset_mesh(mesh, t / 2, voxel)          # centré sur une pièce pleine : +t/2 vers l extérieur
    # zone d'une pièce fermée : léger recouvrement avec la pièce pour un booléen propre
    eps = min(0.05 * t, 0.05)
    body = mesh.to_manifold()
    if direction in ("Extérieur", "Centré"):
        out_t = t if direction == "Extérieur" else t / 2
        body = body + shell(mesh, selection, -eps, out_t, voxel).to_manifold()
    if direction in ("Intérieur", "Centré"):
        in_t = t if direction == "Intérieur" else t / 2
        body = body - shell(mesh, selection, -in_t, eps, voxel).to_manifold()
    out = Mesh.from_manifold(body)
    if out.n_faces == 0:
        raise ValueError("Résultat vide : l'épaisseur est sans doute plus grande que la pièce.")
    return out


def _concat(a: Mesh, b: Mesh) -> Mesh:
    return Mesh(np.vstack([a.vertices, b.vertices]), np.vstack([a.faces, b.faces + a.n_vertices]))


register(Operation(
    "thicken", "Épaissir…", "épaissi", thicken,
    [Param("thickness", "Épaisseur", 2.0, 0.001, 1000, 0.5, suffix=" mm"),
     Param("direction", "Direction", "Extérieur", choices=["Extérieur", "Intérieur", "Centré"],
           tip="Pièce fermée : Extérieur ajoute de la matière, Intérieur en retire, Centré les deux.\n"
               "Surface ouverte : la surface devient un solide d'épaisseur donnée."),
     Param("voxel", "Précision : voxel (0 = auto)", 0.0, 0.0, 50, 0.05, suffix=" mm",
           tip="Auto = épaisseur / 5 au plus. Plus petit = parois plus nettes, calcul plus long.")],
    menu="Modifier", uses_selection=True,
    description="Agit sur la sélection, ou sur tout l'objet s'il n'y a pas de sélection. "
                "Épaisseur exactement constante (champ de distance), même sur une surface scannée bruitée.",
))


def delete_faces(mesh: Mesh, selection: np.ndarray | None = None) -> Mesh:
    if selection is None or not selection.any():
        raise ValueError("Sélectionnez d'abord des faces.")
    if selection.all():
        raise ValueError("Toutes les faces sont sélectionnées : cela supprimerait tout l'objet (pour l'effacer, "
                         "utilisez Supprimer l'objet).")
    v, f = _patch(mesh, ~selection)
    if len(f) == 0:
        raise ValueError("Cela supprimerait tout l'objet.")
    return Mesh(v, f)


register(Operation(
    "delete_faces", "Supprimer la sélection", "sans sélection", delete_faces, [],
    menu="Modifier", uses_selection=True, requires_selection=True, quick=True,
    description="Supprime les faces sélectionnées (la pièce devient ouverte).",
))


def extract_faces(mesh: Mesh, selection: np.ndarray | None = None) -> Mesh:
    if selection is None or not selection.any():
        raise ValueError("Sélectionnez d'abord des faces.")
    v, f = _patch(mesh, selection)
    return Mesh(v, f)


register(Operation(
    "extract_faces", "Extraire la sélection", "extrait", extract_faces, [],
    menu="Modifier", uses_selection=True, requires_selection=True, always_new=True, quick=True,
    description="Copie les faces sélectionnées dans un nouvel objet (surface).",
))



# ================================================================ épaisseur variable avec raccord
BLEND_PROFILES = ["Droite (chanfrein)", "Douce (en S)", "Creuse (concave)", "Bombée (convexe)"]
BLEND_MODES = ["Longueur", "Angle"]


def blend_profile(u: np.ndarray, kind: str) -> np.ndarray:
    """Part de la surépaisseur gardée (1 au bord de la zone → 0 au bout du raccord), u = distance / longueur."""
    u = np.clip(u, 0.0, 1.0)
    if kind == BLEND_PROFILES[1]:
        return 1 - u * u * (3 - 2 * u)
    if kind == BLEND_PROFILES[2]:
        return (1 - u) ** 2
    if kind == BLEND_PROFILES[3]:
        return np.sqrt(np.maximum(1 - u * u, 0.0))
    return 1 - u


def surface_distance(mesh: Mesh, sources: np.ndarray, limit: float) -> np.ndarray:
    """Distance le long de la surface (plus court chemin sur les arêtes) depuis les sommets `sources`."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    V, F = mesh.vertices, mesh.faces
    e = np.unique(np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1), axis=0)
    w = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
    n = len(V)
    G = coo_matrix((np.r_[w, w], (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(n, n)).tocsr()
    src = np.nonzero(sources)[0]
    d = dijkstra(G, directed=False, indices=src, min_only=True, limit=float(limit))
    return np.asarray(d, float)


def _close_step(mesh: Mesh, w: dict, zone: np.ndarray, H: float, L: float, voxel: float) -> Mesh:
    """Raccord d'une marche sur une coque existante par FERMETURE (Décaler +r puis −r) : seul l'angle rentrant au
    pied de la marche est rempli, en arrondi de rayon r (r tel que le raccord s'étale sur L pour une marche H).
    Calcul local (boîte autour de la marche) ; jamais de bosse ni de matière dans le creux : une fermeture ne
    remplit que les creux plus étroits que la boule de rayon r, et seuls les remplissages au pied de la marche
    sont gardés."""
    import manifold3d as m3d
    from scipy.spatial import cKDTree

    from .offset_ops import offset_mesh
    inner, c = w["inner"], w["centers"]
    rest = inner & ~zone
    if not zone.any() or not rest.any():
        raise ValueError("La zone épaisse doit couvrir une partie de la peau seulement.")
    e = np.linalg.norm(mesh.vertices[mesh.faces[:, 1]] - mesh.vertices[mesh.faces[:, 0]], axis=1)
    edge = float(np.median(e))
    d, _ = cKDTree(c[rest]).query(c[zone], distance_upper_bound=3 * edge + 1.0)
    edge_pts = c[zone][np.isfinite(d)]                       # bord de la zone sur la peau = pied de la marche
    if len(edge_pts) < 3:
        raise ValueError("Bord de la zone épaisse introuvable.")
    r = (L * L + H * H) / (2 * H)
    reach = L + 2 * H + 2.0
    lo = edge_pts.min(0) - (reach + 2 * edge)
    hi = edge_pts.max(0) + (reach + 2 * edge)
    box = m3d.Manifold.cube(hi - lo).translate(lo)
    piece = Mesh.from_manifold(mesh.to_manifold() ^ box)
    if piece.n_faces == 0:
        raise ValueError("Marche introuvable dans la pièce.")
    h = float(voxel) if voxel > 0 else float(np.clip(H / 4, 0.2, 0.6))
    closed = offset_mesh(offset_mesh(piece, r, h, smooth=False), -r, h)
    margin = 2 * h + 2 * edge
    inner_box = m3d.Manifold.cube(hi - lo - 2 * margin).translate(lo + margin)
    add = Mesh.from_manifold((closed.to_manifold() - piece.to_manifold()) ^ inner_box)
    if add.n_faces == 0:
        raise ValueError("Rien à remplir au pied de la marche.")
    # morceaux gardés : ceux qui touchent le pied de la marche
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    F = add.faces
    ee = np.concatenate([F[:, [0, 1]], F[:, [1, 2]]])
    _, lab = connected_components(coo_matrix((np.ones(len(ee)), (ee[:, 0], ee[:, 1])),
                                             shape=(add.n_vertices,) * 2), directed=False)
    V = add.vertices
    dv, _ = cKDTree(edge_pts).query(V)
    keep_lab = np.bincount(lab, weights=(dv < 2 * H + 2 * edge).astype(float), minlength=lab.max() + 1) > 0
    fk = keep_lab[lab[F[:, 0]]]
    if not fk.any():
        raise ValueError("Rien à remplir au pied de la marche.")
    used, loc = np.unique(F[fk], return_inverse=True)
    fill = Mesh(V[used], loc.reshape(-1, 3))
    out = Mesh.from_manifold(mesh.to_manifold() + fill.to_manifold())
    return _drop_specks(out)


def _drop_specks(m: Mesh, frac: float = 0.002) -> Mesh:
    """Retire les petits éclats détachés (morceaux de moins de `frac` des triangles du plus gros)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    F = m.faces
    if len(F) == 0:
        return m
    n = m.n_vertices
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]]])
    _, lab = connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n)), directed=False)
    fl = lab[F[:, 0]]
    cnt = np.bincount(fl)
    keep = cnt[fl] >= max(cnt.max() * frac, 20)
    if keep.all():
        return m
    used, loc = np.unique(F[keep], return_inverse=True)
    return Mesh(m.vertices[used], loc.reshape(-1, 3))


SOURCES = ["Auto", "Peau (surface à épaissir)", "Coque existante (lisser la marche)"]
_WALL_CACHE: dict = {}


def _face_adjacency(F: np.ndarray):
    from scipy.sparse import coo_matrix
    he = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    owner = np.tile(np.arange(len(F)), 3)
    _, inv = np.unique(he, axis=0, return_inverse=True)
    inv = inv.ravel()
    o = np.argsort(inv, kind="stable")
    sv = inv[o]
    same = sv[1:] == sv[:-1]
    a, b = owner[o[:-1][same]], owner[o[1:][same]]
    return coo_matrix((np.ones(2 * len(a)), (np.r_[a, b], np.r_[b, a])), shape=(len(F), len(F))).tocsr()


def _majority(G, mask: np.ndarray, within: np.ndarray | None = None, rounds: int = 3) -> np.ndarray:
    """Lissage d'un masque de faces par vote des voisins (retire les taches isolées)."""
    m = mask.copy()
    deg = np.asarray(G.sum(1)).ravel()
    for _ in range(rounds):
        votes = np.asarray(G @ m.astype(float)).ravel()
        m = np.where(deg > 0, votes * 2 > deg, m)
        if within is not None:
            m &= within
    return m


def wall_info(mesh: Mesh) -> dict:
    """Paroi d'une coque fermée : face par face, épaisseur (rayon vers l'intérieur de la matière) et côté
    « peau » (face tournée vers le creux : un rayon vers l'extérieur de la matière retombe sur la pièce)."""
    key = (id(mesh.vertices), mesh.n_vertices, mesh.n_faces, float(mesh.vertices[:1].sum()) if len(mesh.vertices) else 0)
    if key in _WALL_CACHE:
        return _WALL_CACHE[key]
    import pyvista as pv
    import vtk

    from ..core.cancel import checkpoint
    v, f = mesh.vertices, mesh.faces
    nrm = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    area = np.linalg.norm(nrm, axis=1)
    n = nrm / np.maximum(area, 1e-30)[:, None]
    c = v[f].mean(1)
    diag = float(np.linalg.norm(np.ptp(v, axis=0)))
    poly = pv.PolyData(v, np.c_[np.full(len(f), 3), f].ravel())
    loc = vtk.vtkStaticCellLocator()
    loc.SetDataSet(poly)
    loc.BuildLocator()
    tt, sid, cid = vtk.reference(0.0), vtk.reference(0), vtk.reference(0)
    x, pc = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    eps = 1e-6 * diag
    T = np.full(len(f), np.nan)
    D_out = np.full(len(f), np.inf)
    for i in range(len(f)):
        if area[i] <= 0:
            continue
        if loc.IntersectWithLine(c[i] - n[i] * eps, c[i] - n[i] * diag, 1e-12, tt, x, pc, sid, cid):
            T[i] = tt.get() * diag
        if loc.IntersectWithLine(c[i] + n[i] * eps, c[i] + n[i] * 0.9 * diag, 1e-12, tt, x, pc, sid, cid):
            D_out[i] = tt.get() * 0.9 * diag
        if i % 20000 == 0:
            checkpoint()
    G = _face_adjacency(f)
    # peau : le rayon vers l'extérieur de la matière traverse tout le creux (et pas un simple coin ou pli proche)
    tmed = float(np.nanmedian(T)) if np.isfinite(T).any() else 0.0
    hit_out = np.isfinite(D_out) & (D_out > max(3 * tmed, 0.05 * diag))
    inner = _majority(G, hit_out)
    # petites bandes « dessus » enfermées dans la peau (rebord à la jonction de deux morceaux) : rattachées à la
    # peau, sinon elle serait coupée en deux et le raccord se déformerait au bord du trou
    from scipy.sparse.csgraph import connected_components
    out_idx = np.nonzero(~inner)[0]
    if len(out_idx):
        _, lab = connected_components(G[out_idx][:, out_idx], directed=False)
        a_lab = np.bincount(lab, weights=area[out_idx])
        small = a_lab < 0.1 * a_lab.sum()
        inner[out_idx[small[lab]]] = True
    info = dict(T=T, inner=inner, G=G, centers=c, area=area / 2)
    if len(_WALL_CACHE) > 4:
        _WALL_CACHE.clear()
    _WALL_CACHE[key] = info
    return info


def detect_step(mesh: Mesh) -> dict | None:
    """Marche d'épaisseur sur une coque fermée : la paroi mesurée sur la peau passe brusquement d'une épaisseur
    à une autre. Renvoie dict(zone=masque des faces épaisses (peau), t_zone, t_rest) ou None."""
    if mesh.n_faces == 0 or mesh.boundary_edge_count() > 0:
        return None
    w = wall_info(mesh)
    ok = w["inner"] & np.isfinite(w["T"])
    if ok.sum() < max(30, 0.05 * mesh.n_faces):
        return None
    T, A = w["T"][ok], w["area"][ok]
    o = np.argsort(T)
    cum = np.cumsum(A[o]) / A.sum()
    p20, p80 = float(T[o][np.searchsorted(cum, 0.2)]), float(T[o][min(np.searchsorted(cum, 0.8), len(o) - 1)])
    if p80 - p20 < max(0.5, 0.2 * p20):
        return None
    thr = (p20 + p80) / 2
    zone = _majority(w["G"], ok & (np.nan_to_num(w["T"]) > thr), within=w["inner"])
    rest = ok & ~zone
    if zone.sum() < 10 or rest.sum() < 10:
        return None
    t_zone, t_rest = float(np.median(w["T"][zone])), float(np.median(w["T"][rest]))
    # le palier épais déborde d'une épaisseur au-delà de la marche : la pente démarre sur une paroi saine, pas sur
    # la jonction (souvent abîmée : fente, petite marche intérieure)
    from scipy.spatial import cKDTree
    c = w["centers"]
    d, _ = cKDTree(c[zone]).query(c, distance_upper_bound=max(t_zone, t_rest))
    zone = zone | (np.isfinite(d) & w["inner"])
    return dict(zone=zone, t_zone=t_zone, t_rest=t_rest)


def _resolve_source(mesh: Mesh, selection, source: str) -> str:
    if source != SOURCES[0]:
        return source
    if mesh.boundary_edge_count() > 0:
        return SOURCES[1]
    if selection is None or not selection.any():
        return SOURCES[2]
    return SOURCES[2] if detect_step(mesh) is not None else SOURCES[1]


def _vertex_laplacian(mesh: Mesh):
    from scipy.sparse import coo_matrix, diags
    F = mesh.faces
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    n = mesh.n_vertices
    e = np.unique(np.sort(e, axis=1), axis=0)
    L2 = ((mesh.vertices[e[:, 0]] - mesh.vertices[e[:, 1]]) ** 2).sum(1)
    w = 1.0 / np.maximum(L2, 1e-12)                          # longues arêtes = faible lien : diffusion à vitesse
    w /= w.max()                                             # géométrique, même sur des triangles très allongés
    A = coo_matrix((np.r_[w, w], (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(n, n)).tocsr()
    deg = np.asarray(A.sum(1)).ravel()
    iso = deg <= 0                                           # sommet isolé : garde sa valeur
    return diags(np.where(iso, 0.0, 1.0 / np.where(iso, 1.0, deg))) @ A + diags(iso.astype(float))


def _profile_thickness(mesh: Mesh, zone_faces: np.ndarray, tz: float, tr: float, mode, length, angle, profile,
                       smooth_edge: float = 3.0):
    """Épaisseur par sommet. Le bord de la zone est d'abord lissé sur `smooth_edge` mm (distance signée au bord,
    diffusée sur la surface) : une sélection au pinceau approximative (dents, trous, îlots) donne un raccord net."""
    dt = tz - tr
    L = float(length) if mode == BLEND_MODES[0] else abs(dt) / np.tan(np.radians(np.clip(angle, 1.0, 89.0)))
    L = max(L, 1e-3)
    zone_v = np.zeros(mesh.n_vertices, bool)
    zone_v[mesh.faces[zone_faces].ravel()] = True
    R = max(float(smooth_edge), 0.0)
    lim_out, lim_in = 1.05 * L + 2 * R + 1e-6, 2 * R + 1e-6
    d_out = surface_distance(mesh, zone_v, lim_out)           # hors zone : distance à la zone
    d_out = np.where(np.isfinite(d_out), d_out, lim_out)
    if R > 0 and (~zone_v).any():
        d_in = surface_distance(mesh, ~zone_v, lim_in)        # dans la zone : distance au bord
        d_in = np.where(np.isfinite(d_in), d_in, lim_in)
        sd = np.where(zone_v, -d_in, d_out)
        e = np.linalg.norm(mesh.vertices[mesh.faces[:, 1]] - mesh.vertices[mesh.faces[:, 0]], axis=1)
        k = int(np.clip((R / max(float(np.percentile(e, 10)), 1e-6)) ** 2, 1, 400))
        W = _vertex_laplacian(mesh)
        for _ in range(k):
            sd = W @ sd
    else:
        sd = np.where(zone_v, 0.0, d_out)
    t_v = tr + dt * blend_profile(np.maximum(sd, 0.0) / L, profile)
    return t_v


def variable_thickness(mesh: Mesh, selection: np.ndarray | None = None, source: str = SOURCES[0],
                       t_zone: float = 6.0, t_rest: float = 2.0,
                       mode: str = BLEND_MODES[0], length: float = 15.0, angle: float = 20.0,
                       profile: str = BLEND_PROFILES[1], smooth_edge: float = 3.0, direction: str = "Extérieur",
                       voxel: float = 0.0) -> Mesh:
    tz, tr = float(t_zone), float(t_rest)
    if tz <= 0 or tr <= 0:
        raise ValueError("Les épaisseurs doivent être positives.")
    if not voxel:                                             # auto : 4 voxels dans la paroi la plus fine (pas plus fin :
        voxel = min(tz, tr) / 4                               # une grille trop fine recopie le bruit du scan)
    if selection is not None and not selection.any():
        selection = None
    src = _resolve_source(mesh, selection, source)

    if src == SOURCES[2]:                                     # coque existante : on la refait sur sa peau
        if mesh.boundary_edge_count() > 0:
            raise ValueError("« Coque existante » demande une pièce fermée (sinon choisissez « Peau »).")
        w = wall_info(mesh)
        inner = w["inner"]
        if inner.sum() < 10:
            raise ValueError("Peau introuvable : cette pièce n'a pas de creux (ce n'est pas une coque).")
        if selection is None:
            st = detect_step(mesh)
            if st is None:
                raise ValueError("Aucune marche d'épaisseur détectée : peignez la zone épaisse au pinceau.")
            zone = st["zone"]
        else:                                                 # zone peinte : sur la peau, ou en face sur le dessus
            zone = selection & inner
            out_sel = selection & ~inner
            if out_sel.any():
                from scipy.spatial import cKDTree
                tmax = float(np.nanpercentile(w["T"][inner], 95)) if np.isfinite(w["T"][inner]).any() else tz
                d, _ = cKDTree(w["centers"][out_sel]).query(w["centers"][inner], distance_upper_bound=1.3 * tmax + 1)
                zi = np.nonzero(inner)[0]
                zone[zi[np.isfinite(d)]] = True
        if not zone.any() or (zone == inner).all():
            raise ValueError("La zone épaisse doit couvrir une partie de la peau seulement.")
        dt = abs(tz - tr)
        if dt < 0.1:
            raise ValueError("Les deux épaisseurs sont égales : il n'y a pas de marche à raccorder.")
        L = float(length) if mode == BLEND_MODES[0] else dt / np.tan(np.radians(np.clip(angle, 1.0, 89.0)))
        return _close_step(mesh, w, zone, dt, max(L, dt), voxel)

    if selection is None:
        raise ValueError("Peignez la zone épaisse au pinceau (le dialogue peut rester ouvert).")
    if selection.all():
        raise ValueError("Toute la pièce est sélectionnée : il n'y a pas de zone fine à raccorder.")
    t_v = _profile_thickness(mesh, selection, tz, tr, mode, length, angle, profile, smooth_edge)
    lo_v = {"Extérieur": np.zeros_like(t_v), "Intérieur": -t_v, "Centré": -t_v / 2}[direction]
    hi_v = {"Extérieur": t_v, "Intérieur": np.zeros_like(t_v), "Centré": t_v / 2}[direction]
    if mesh.boundary_edge_count() > 0:                        # surface ouverte -> solide d'épaisseur variable
        return _drop_specks(shell(mesh, None, 0.0, 0.0, voxel, lo_v=lo_v, hi_v=hi_v))
    # pièce fermée : comme Épaissir (ajout de matière dehors, retrait dedans), avec un léger recouvrement
    eps = min(0.05 * min(tz, tr), 0.05)
    body = mesh.to_manifold()
    if direction in ("Extérieur", "Centré"):
        body = body + shell(mesh, None, 0, 0, voxel, lo_v=np.full_like(t_v, -eps), hi_v=hi_v).to_manifold()
    if direction in ("Intérieur", "Centré"):
        body = body - shell(mesh, None, 0, 0, voxel, lo_v=lo_v, hi_v=np.full_like(t_v, eps)).to_manifold()
    out = _drop_specks(Mesh.from_manifold(body))
    if out.n_faces == 0:
        raise ValueError("Résultat vide : l'épaisseur est sans doute plus grande que la pièce.")
    return out


register(Operation(
    "thickness_blend", "Épaisseur variable (raccord)…", "épaisseur variable", variable_thickness,
    [Param("source", "Pièce de départ", SOURCES[0], choices=SOURCES,
           tip="Auto : une coque fermée avec une marche d'épaisseur est refaite (marche détectée toute seule) ;\n"
               "une surface ouverte, ou une pièce fermée avec une zone peinte, est épaissie.\n"
               "Peau : la surface est épaissie (zone peinte = zone épaisse).\n"
               "Coque existante : la paroi est mesurée, la marche repérée, et l'angle au pied de la marche est\n"
               "rempli par un arrondi qui s'étale sur la longueur (ou l'angle) choisie ; le reste de la pièce\n"
               "n'est pas touché (profil non utilisé dans ce cas)."),
     Param("t_zone", "Épaisseur de la zone épaisse", 6.0, 0.001, 1000, 0.5, suffix=" mm",
           tip="Coque existante : remplie avec l'épaisseur mesurée (modifiable)."),
     Param("t_rest", "Épaisseur ailleurs", 2.0, 0.001, 1000, 0.5, suffix=" mm"),
     Param("mode", "Raccord défini par", BLEND_MODES[0], choices=BLEND_MODES,
           tip="Longueur : la différence d'épaisseur disparaît sur cette distance (mesurée sur la surface).\n"
               "Angle : pente constante, la longueur suit la différence (longueur = écart / tan angle)."),
     Param("length", "Longueur du raccord", 15.0, 0.1, 1000, 1.0, decimals=1, suffix=" mm"),
     Param("angle", "Angle de la pente", 20.0, 1.0, 89.0, 1.0, decimals=1, suffix=" °",
           tip="Petit angle = raccord long et doux"),
     Param("profile", "Profil", BLEND_PROFILES[1], choices=BLEND_PROFILES,
           tip="Droite : chanfrein. Douce : départ et arrivée tangents (le plus discret).\n"
               "Creuse : descend vite puis s'étale. Bombée : reste épais puis tombe."),
     Param("smooth_edge", "Lisser le bord de la zone", 3.0, 0.0, 50.0, 0.5, decimals=1, suffix=" mm",
           tip="Arrondit le bord de la zone peinte avant le raccord : pas besoin de peindre précisément\n"
               "(dents, petits trous et îlots du pinceau disparaissent). 0 = bord exact."),
     Param("direction", "Direction (peau)", "Extérieur", choices=["Extérieur", "Intérieur", "Centré"]),
     Param("voxel", "Précision : voxel (0 = auto)", 0.0, 0.0, 50, 0.05, suffix=" mm",
           tip="Auto = un quart de la paroi la plus fine. Plus petit = plus de détails du scan (et de son bruit).")],
    menu="Modifier", uses_selection=True, live_selection=True,
    description="Zone épaisse et reste à une autre épaisseur, avec un raccord progressif, sans marche. Sur une coque "
                "qui a déjà une marche (deux pièces épaissies puis réunies), la marche est trouvée toute seule et "
                "adoucie. Le pinceau reste actif pendant le réglage : peignez (Ctrl : retirer) pour corriger la "
                "zone, l'aperçu suit. Inutile de peindre précisément : le bord de la zone est lissé.",
))
