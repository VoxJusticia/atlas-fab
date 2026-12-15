"""Opérations de maillage : fonctions pures Mesh -> Mesh, calcul dans MeshLab / Manifold (C++)."""
from __future__ import annotations

import numpy as np
import pymeshlab as ml

from ..core import cancel
from ..core.mesh import Mesh
from .base import Operation, Param, register


def _clean(ms):
    ms.meshing_remove_duplicate_vertices()
    ms.meshing_remove_duplicate_faces()
    ms.meshing_remove_null_faces()
    ms.meshing_remove_unreferenced_vertices()


# ================================================================= réparer
def _weld(ms, rel: float):
    """Soude les sommets quasi confondus (fentes laissées par une simplification, un export STL…)."""
    bbox = ms.current_mesh().bounding_box().diagonal()
    ms.meshing_merge_close_vertices(threshold=ml.PureValue(bbox * rel))


def repair(mesh: Mesh, method: str = "Rapide", close_holes: bool = True, max_hole: int = 200) -> Mesh:
    if method == "Rapide":
        out = _repair(mesh, "Rapide", close_holes, max_hole)
        if out.boundary_edge_count() == 0 or not close_holes:
            return out
        # bords encore ouverts (fentes de sommets presque confondus) : passe complète automatiquement
        full = _repair(mesh, "Complète", close_holes, max_hole)
        return full if full.boundary_edge_count() <= out.boundary_edge_count() else out
    return _repair(mesh, method, close_holes, max_hole)


def _repair(mesh: Mesh, method: str, close_holes: bool, max_hole: int) -> Mesh:
    ms = mesh.to_meshlab()
    _clean(ms)
    _weld(ms, 1e-7)
    ms.meshing_repair_non_manifold_edges(method="Remove Faces")
    ms.meshing_repair_non_manifold_vertices()
    ms.meshing_remove_unreferenced_vertices()
    if method == "Complète":
        _weld(ms, 1e-5)
        ms.meshing_repair_non_manifold_edges(method="Remove Faces")
        ms.meshing_repair_non_manifold_vertices()
    ms.meshing_re_orient_faces_coherently()
    if close_holes and Mesh.from_meshlab(ms).boundary_edge_count() > 0:
        ms.meshing_close_holes(maxholesize=int(max_hole), selfintersection=False)
    out = Mesh.from_meshlab(ms)
    if out.volume() < 0:  # normales vers l'intérieur
        out = Mesh(out.vertices, out.faces[:, [0, 2, 1]])
    if method == "Complète":  # passe Manifold : garantit un solide utilisable pour les booléens
        try:
            out = Mesh.from_manifold(out.to_manifold())
        except ValueError:
            pass
    return out


register(Operation(
    "repair", "Réparer…", "réparé", repair,
    [Param("method", "Méthode", "Rapide", choices=["Rapide", "Complète"],
           tip="Rapide : nettoyage + orientation (passe complète d'office s'il reste des bords ouverts). "
               "Complète : soude les sommets proches et valide le solide."),
     Param("close_holes", "Boucher les trous", True),
     Param("max_hole", "Taille max des trous (arêtes)", 200, 3, 100000, 10, decimals=0)],
    description="Supprime doublons, faces nulles, arêtes non-manifold ; réoriente les normales.",
))


# ============================================================ remplir trous
def fill_holes(mesh: Mesh, max_hole: int = 1000, refine: bool = True) -> Mesh:
    ms = mesh.to_meshlab()
    _clean(ms)
    _weld(ms, 1e-6)                   # une fente (sommets presque confondus) n'est pas un trou : on la soude
    ms.meshing_repair_non_manifold_edges(method="Remove Faces")
    ms.meshing_repair_non_manifold_vertices()
    before = Mesh.from_meshlab(ms)
    nb = before.boundary_edge_count()
    if nb == 0:
        return before                 # déjà fermé : le rebouchage « raffiné » de pymeshlab rouvrait la pièce
    ms.meshing_close_holes(maxholesize=int(max_hole), selfintersection=False, refinehole=bool(refine))
    out = Mesh.from_meshlab(ms)
    if refine and out.boundary_edge_count() > 0:
        ms2 = before.to_meshlab()      # le patch raffiné laisse des bords : rebouchage simple
        ms2.meshing_close_holes(maxholesize=int(max_hole), selfintersection=False, refinehole=False)
        simple = Mesh.from_meshlab(ms2)
        if simple.boundary_edge_count() < out.boundary_edge_count():
            out = simple
    return out


register(Operation(
    "fill_holes", "Remplir les trous…", "trous bouchés", fill_holes,
    [Param("max_hole", "Taille max (arêtes du bord)", 1000, 3, 1_000_000, 50, decimals=0),
     Param("refine", "Raffiner le patch", True)],
))


def remove_folds(mesh: Mesh, selection=None, rings: int = 2) -> Mesh:
    from ..core.diagnostics import folded_faces, remove_folds as _rf
    if not folded_faces(mesh)[selection if selection is not None else slice(None)].any():
        raise ValueError("aucun pli ni triangle retourné trouvé" + (" dans la sélection" if selection is not None else ""))
    out, _log = _rf(mesh, selection, int(rings))
    return out


register(Operation(
    "fold_clean", "Enlever les plis (faces noires)…", "sans plis", remove_folds,
    [Param("rings", "Marge autour des plis (rangées de triangles)", 2, 0, 10, 1, decimals=0,
           tip="Triangles voisins enlevés avec les plis, puis rebouchés : plus de marge = raccord plus doux")],
    uses_selection=True,
    description="Les plis sont de petits bouts de surface froissés ou retournés (on voit leur dos, en noir), "
                "souvent laissés par un lissage ou une réparation sur une zone très serrée. Ils sont enlevés, "
                "le trou est rebouché puis lissé ; le reste de la pièce ne bouge pas. Avec une sélection : "
                "seulement dans cette zone.",
))


# ================================================================== lissage
def smooth(mesh: Mesh, method: str = "Taubin", iterations: int = 10, intensity: float = 0.5) -> Mesh:
    ms = mesh.to_meshlab()
    if method == "Taubin":  # ne rétrécit pas l'objet
        ms.apply_coord_taubin_smoothing(lambda_=float(intensity), mu=-float(intensity) - 0.03,
                                        stepsmoothnum=int(iterations))
    elif method == "Laplacien":
        ms.apply_coord_laplacian_smoothing(stepsmoothnum=int(iterations), cotangentweight=True)
    else:
        for _ in range(int(iterations)):
            ms.apply_coord_hc_laplacian_smoothing()
    return Mesh.from_meshlab(ms)


register(Operation(
    "smooth", "Lissage…", "lissé", smooth,
    [Param("method", "Méthode", "Taubin", choices=["Taubin", "Laplacien", "HC Laplacien"],
           tip="Taubin conserve le volume ; Laplacien lisse plus fort mais rétrécit."),
     Param("iterations", "Itérations", 10, 1, 500, 1, decimals=0),
     Param("intensity", "Intensité (λ)", 0.5, 0.01, 0.99, 0.05, decimals=2)],
    description="Conseil : raffiner (0,5–1 mm) avant de lisser, puis simplifier.",
))


# ================================================================ remaillage
MAX_RESULT_FACES = 15_000_000


def check_density(mesh: Mesh, length: float, what: str = "Longueur d'arête"):
    """Refuse une longueur d'arête qui donnerait un maillage énorme (l'appli se figerait ou manquerait de mémoire)."""
    if length <= 0:
        raise ValueError(f"{what} : la valeur doit être positive.")
    v, f = mesh.vertices, mesh.faces
    area = 0.5 * float(np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1).sum())
    est = area / (0.433 * length * length)
    if est > MAX_RESULT_FACES:
        lmin = float(np.sqrt(area / (0.433 * MAX_RESULT_FACES)))
        raise ValueError(f"{what} de {length:g} mm trop petite pour cette pièce : environ {est / 1e6:.0f} millions de "
                         f"triangles. Prenez au moins {lmin:.2g} mm.")


def remesh_uniform(mesh: Mesh, length: float = 1.0, iterations: int = 5, keep_features: float = 30.0) -> Mesh:
    check_density(mesh, length)
    ms = mesh.to_meshlab()
    _clean(ms)
    ms.meshing_isotropic_explicit_remeshing(
        targetlen=ml.PureValue(float(length)), iterations=int(iterations), featuredeg=float(keep_features),
        checksurfdist=True, maxsurfdist=ml.PureValue(float(length) / 2))
    return Mesh.from_meshlab(ms)


register(Operation(
    "remesh_uniform", "Uniformiser…", "uniformisé", remesh_uniform,
    [Param("length", "Longueur d'arête cible", 1.0, 0.01, 100, 0.1, suffix=" mm"),
     Param("iterations", "Itérations", 5, 1, 50, 1, decimals=0),
     Param("keep_features", "Angle des arêtes vives", 30.0, 0, 180, 5, decimals=0, suffix=" °")],
    menu="Remaillage",
))


def refine(mesh: Mesh, max_length: float = 0.5) -> Mesh:
    """Subdivise jusqu'à ce qu'aucune arête ne dépasse max_length (forme inchangée)."""
    check_density(mesh, max_length, "Longueur d'arête max")
    ms = mesh.to_meshlab()
    cur = mesh
    for _ in range(12):
        if cur.n_faces == 0 or cur.edge_lengths().max() <= max_length * 1.0001:
            break
        ms.meshing_surface_subdivision_midpoint(iterations=1, threshold=ml.PureValue(float(max_length)))
        cur = Mesh.from_meshlab(ms)
    return cur


register(Operation(
    "refine", "Raffiner…", "raffiné", refine,
    [Param("max_length", "Longueur d'arête max (l_max)", 0.5, 0.01, 100, 0.1, suffix=" mm")],
    menu="Remaillage",
))


def simplify(mesh: Mesh, max_mb: float = 5.0, preserve_boundary: bool = True) -> Mesh:
    """Décimation quadrique jusqu'à une taille de STL binaire cible."""
    target = max(int((max_mb * 1e6 - 84) / 50), 4)
    if mesh.n_faces <= target:
        return mesh.copy()
    closed = mesh.boundary_edge_count() == 0
    ms = mesh.to_meshlab()
    # autoclean=False : le nettoyage automatique de pymeshlab retire des faces après la décimation et OUVRAIT une
    # pièce fermée (35 arêtes ouvertes sur un moignon de 590 000 faces) : plus de section, plus de booléens
    ms.meshing_decimation_quadric_edge_collapse(
        targetfacenum=target, qualitythr=0.5, preservenormal=True, preservetopology=True,
        preserveboundary=bool(preserve_boundary), optimalplacement=True, planarquadric=True, autoclean=False)
    out = Mesh.from_meshlab(ms)
    if closed and out.boundary_edge_count() > 0:
        ms.meshing_repair_non_manifold_edges()
        ms.meshing_close_holes(maxholesize=60)
        out = Mesh.from_meshlab(ms)
        if out.boundary_edge_count() > 0:
            raise ValueError("La simplification ouvrirait la pièce : visez une taille un peu plus grande, ou lancez "
                             "d'abord « Réparer ».")
    return out


register(Operation(
    "simplify", "Simplifier…", "simplifié", simplify,
    [Param("max_mb", "Taille max du fichier STL", 5.0, 0.01, 2000, 0.5, decimals=2, suffix=" Mo"),
     Param("preserve_boundary", "Préserver les bords", True)],
    menu="Remaillage",
))


# ================================================================= booléens
def _face_areas(mesh: Mesh) -> np.ndarray:
    v, f = mesh.vertices, mesh.faces
    return np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1) / 2


def _cut_faces(mm, sources: dict, out: Mesh) -> np.ndarray:
    """Triangles du résultat qui touchent un sommet NOUVEAU (point d'intersection, absent des deux pièces
    d'origine) : c'est la zone de coupe, et seulement elle.

    (L'ancien critère — triangle plus petit que son triangle d'origine — marquait aussi les grandes faces
    planes que Manifold re-triangule sans les couper : la moitié d'un moule pour un simple perçage, d'où
    80 s de remaillage pour rien.)"""
    orig = np.vstack([m.vertices for m in sources.values()])
    q = 1e-7 * max(1.0, float(np.abs(orig).max()))

    def keys(x):
        k = np.round(x / q).astype(np.int64)
        return np.ascontiguousarray(k).view(np.dtype((np.void, k.dtype.itemsize * 3))).ravel()
    known = np.isin(keys(out.vertices), keys(orig))
    return (~known[out.faces]).any(1)


def _border_edges(faces: np.ndarray) -> np.ndarray:
    """Arêtes de bord orientées comme dans leur triangle : tableau (n, 3) = (a, b, troisième sommet)."""
    e = np.concatenate([faces[:, [0, 1, 2]], faces[:, [1, 2, 0]], faces[:, [2, 0, 1]]])
    k = np.sort(e[:, :2], 1)
    _, inv, cnt = np.unique(k, axis=0, return_inverse=True, return_counts=True)
    return e[cnt[inv.reshape(-1)] == 1]


def _stitch_zone(result: Mesh, mask: np.ndarray, R: Mesh) -> Mesh | None:
    """Recoud la zone remaillée R (même bord, à des sommets près) à la place des triangles `mask`.

    Le remaillage garde le tracé du bord mais peut y ajouter des sommets (sur les arêtes d'origine) et en
    retirer : les sommets retirés sont réinsérés dans R, puis les triangles voisins hors zone sont découpés
    aux sommets ajoutés. Renvoie None si le bord ne correspond pas (on garde alors le maillage non remaillé)."""
    from scipy.spatial import cKDTree
    V, F = result.vertices, result.faces
    zone = F[mask]
    bz = _border_edges(zone)                          # (a, b, c) global, orientation de la zone
    if not len(bz):
        return None
    scale = float(np.ptp(V, axis=0).max()) or 1.0
    eps = 1e-7 * scale
    a_, b_ = bz[:, 0], bz[:, 1]
    start_edge = {int(a): i for i, a in enumerate(a_.tolist())}
    nxt = np.array([start_edge.get(int(b), -1) for b in b_.tolist()])
    if (nxt < 0).any():
        return None
    A, B = V[a_], V[b_]
    # sommets de bord de R : sommet d'origine (exactement) ou point sur une arête d'origine
    rb = _border_edges(R.faces)
    rbv = np.unique(rb[:, :2])
    orig_ids = np.unique(a_)
    d, j = cKDTree(V[orig_ids]).query(R.vertices[rbv])
    r2g = {}
    loc = {}                                          # sommet de R → (arête d'origine, t)
    is_orig = d <= eps
    for rv, ok, jj in zip(rbv.tolist(), is_orig.tolist(), j.tolist()):
        if ok:
            g = int(orig_ids[jj])
            r2g[rv] = g
            loc[rv] = (start_edge[g], 0.0)
    new_b = rbv[~is_orig]
    if len(new_b):
        # arête d'origine portant chaque nouveau sommet : distance point-segment exacte à toutes les arêtes
        # (par paquets ; un KD-tree sur les milieux se trompe sur les longues arêtes effilées d'une coupe)
        AB = B - A
        L2 = np.maximum((AB * AB).sum(1), 1e-300)
        P = R.vertices[new_b]
        for s0 in range(0, len(P), 256):
            Q = P[s0:s0 + 256]
            t = np.clip(((Q[:, None, :] - A[None]) * AB[None]).sum(2) / L2[None], 0, 1)
            dd = np.linalg.norm(A[None] + t[..., None] * AB[None] - Q[:, None, :], axis=2)
            ii = dd.argmin(1)
            if (dd[np.arange(len(Q)), ii] > 1e-5 * scale).any():
                return None                           # le bord a bougé : on n'insiste pas
            for k, rv in enumerate(new_b[s0:s0 + 256].tolist()):
                loc[rv] = (int(ii[k]), float(t[k, ii[k]]))
    # 1) sommets d'origine perdus par le remaillage : réinsérés dans les triangles de bord de R
    Rv = [R.vertices]
    nR = len(R.vertices)
    g2r = {g: r for r, g in r2g.items()}
    faces_R = [f_ for f_ in R.faces.tolist()]
    rb_set = {(int(p), int(q)): idx for idx, (p, q, _) in enumerate(rb.tolist())}
    tri_of = {}
    for ti, (x, y, z) in enumerate(faces_R):
        for p_, q_, r_ in ((x, y, z), (y, z, x), (z, x, y)):
            if (p_, q_) in rb_set:
                tri_of[(p_, q_)] = (ti, r_)
    extra = []
    for p_, q_, _ in rb.tolist():
        (i, tp), (jq, tq) = loc[p_], loc[q_]
        if i == jq and tq > tp:
            continue
        ins, cur, guard = [], i, 0
        q_orig = r2g.get(q_)
        while cur != jq and guard < len(a_):
            v = int(b_[cur])
            if v == q_orig:
                break
            ins.append(v)
            cur = int(nxt[cur])
            guard += 1
        if guard >= len(a_):
            return None
        if not ins:
            continue
        ti, r_ = tri_of[(p_, q_)]
        chain = [p_]
        for g in ins:
            if g not in g2r:
                g2r[g] = nR + len(extra)
                r2g[g2r[g]] = g
                extra.append(V[g])
                loc[g2r[g]] = (start_edge[g], 0.0)
            chain.append(g2r[g])
        chain.append(q_)
        faces_R[ti] = None
        for u, w in zip(chain[:-1], chain[1:]):
            faces_R.append([u, w, r_])
    if extra:
        Rv.append(np.array(extra))
    RV = np.vstack(Rv)
    RF = np.array([f_ for f_ in faces_R if f_ is not None], np.int64)
    # 2) numérotation globale : sommets d'origine du bord → leur index, les autres → ajoutés à la fin
    m = np.full(len(RV), -1, np.int64)
    for r, g in r2g.items():
        m[r] = g
    newv = np.flatnonzero(m < 0)
    m[newv] = len(V) + np.arange(len(newv))
    allV = np.vstack([V, RV[newv]])
    # 3) triangles voisins hors zone : découpés aux sommets ajoutés sur leur arête commune
    on_edge = {}
    for r, (i, t) in loc.items():
        if r not in r2g:
            on_edge.setdefault(i, []).append((t, int(m[r])))
    outF0 = F[~mask]
    near = np.isin(outF0, np.unique(bz[:, :2])).any(1)     # seuls les triangles qui touchent le bord comptent
    outer = outF0[near].tolist()
    pos = {}
    for ti, (x, y, z) in enumerate(outer):
        for p_, q_, r_ in ((x, y, z), (y, z, x), (z, x, y)):
            pos[(p_, q_)] = (ti, r_)
    keep = [True] * len(outer)
    add = []
    splits = {}                                       # triangle extérieur → {arête (u, w) : points sur l'arête}
    for i, pts in on_edge.items():
        a, b = int(a_[i]), int(b_[i])
        if (b, a) not in pos:
            return None
        ti, c = pos[(b, a)]
        pts.sort()
        splits.setdefault(ti, {})[(b, a)] = [g for _, g in reversed(pts)]     # de b vers a
    extra_v = []
    for ti, edges in splits.items():
        keep[ti] = False
        x, y, z = outer[ti]
        if len(edges) == 1:                           # une arête découpée : éventail depuis le sommet opposé
            (u, w), mids = next(iter(edges.items()))
            c = ({x, y, z} - {u, w}).pop()
            chain = [u] + mids + [w]
            for p_, q_ in zip(chain[:-1], chain[1:]):
                add.append([p_, q_, c])
            continue
        # plusieurs arêtes découpées : polygone (sommets + points sur les arêtes) en éventail depuis le centre
        poly = []
        for u, w in ((x, y), (y, z), (z, x)):
            poly.append(u)
            poly.extend(edges.get((u, w), []))
        cid = len(allV) + len(extra_v)
        extra_v.append(allV[[x, y, z]].mean(0))
        for p_, q_ in zip(poly, poly[1:] + poly[:1]):
            add.append([p_, q_, cid])
    if extra_v:
        allV = np.vstack([allV, np.array(extra_v)])
    outF = np.vstack([outF0[~near], np.array([f_ for f_, k in zip(outer, keep) if k] + add, np.int64).reshape(-1, 3)])
    allF = np.vstack([outF, m[RF]])
    used = np.unique(allF)
    remap = np.full(len(allV), -1, np.int64)
    remap[used] = np.arange(len(used))
    return Mesh(allV[used], remap[allF])


def remesh_cut_zone(result: Mesh, mask: np.ndarray, target: float) -> Mesh:
    """Remaille uniquement les triangles de `mask` (+ 1 anneau) à la longueur `target`.

    La zone est extraite, remaillée seule (rapide : le reste de la pièce n'est pas parcouru), puis recousue
    exactement sur son bord. Le reste de la pièce garde ses triangles d'origine. En cas de doute (bord
    déplacé, pièce plus fermée, solide invalide), le résultat du booléen est rendu tel quel."""
    from ..core.selection import grow

    if not mask.any():
        return result
    mask = grow(result, mask, 1)
    # bord de zone sans point de pincement (sommet où le bord passe deux fois) : triangles autour ajoutés
    for _ in range(6):
        bz = _border_edges(result.faces[mask])
        if not len(bz):
            break
        cnt = np.bincount(bz[:, 0], minlength=result.n_vertices)
        pinch = cnt > 1
        if not pinch.any():
            break
        mask = mask | pinch[result.faces].any(1)
    if mask.all():
        return result
    fz = np.flatnonzero(mask)
    vid, inv = np.unique(result.faces[fz].reshape(-1), return_inverse=True)
    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(vertex_matrix=result.vertices[vid], face_matrix=inv.reshape(-1, 3).astype(np.int32)))
    # tous les réglages explicites : pymeshlab garde sinon ceux de l'appel précédent dans le même processus
    ms.meshing_isotropic_explicit_remeshing(
        selectedonly=False, adaptive=False, targetlen=ml.PureValue(float(target)), iterations=6, featuredeg=30.0,
        checksurfdist=True, maxsurfdist=ml.PureValue(float(target) / 4), splitflag=True, collapseflag=True,
        swapflag=True, smoothflag=True, reprojectflag=True)
    R = Mesh.from_meshlab(ms)
    try:
        out = _stitch_zone(result, mask, R)
    except (KeyError, IndexError, ValueError):
        out = None
    if out is None or out.boundary_edge_count() > result.boundary_edge_count():
        return result
    if result.boundary_edge_count() == 0:
        try:
            out.to_manifold()                     # solide valide, sinon on garde le booléen brut
        except ValueError:
            return result
    return out


def _boolean(kind):
    def run(a: Mesh, b: Mesh, cleanup: bool = True, margin: float = 0.0) -> Mesh:
        if margin and margin > 0:  # trou avec jeu : l'objet retiré est d'abord grossi de la marge
            from .offset_ops import offset_mesh
            b = offset_mesh(b, float(margin), tolerance=float(margin) / 20)
        ma, mb = a.to_manifold().as_original(), b.to_manifold().as_original()
        r = {"union": ma + mb, "difference": ma - mb, "intersection": ma ^ mb}[kind]
        mm = r.to_mesh64() if hasattr(r, "to_mesh64") else r.to_mesh()
        out = Mesh(np.asarray(mm.vert_properties)[:, :3], np.asarray(mm.tri_verts))
        if out.n_faces == 0:
            raise ValueError("Le résultat est vide (les objets ne se touchent pas ?).")
        if cleanup:
            cut = _cut_faces(mm, {ma.original_id(): a, mb.original_id(): b}, out)
            # taille cible : celle des triangles d'origine autour de la coupe
            target = float(np.median(np.concatenate([a.edge_lengths(), b.edge_lengths()])))
            # borne basse : la zone remaillée ne dépasse pas ~20 000 triangles (rapide, fichier léger)
            zone_area = float(_face_areas(out)[cut].sum())
            target = max(target, float(np.sqrt(zone_area / (0.433 * 20_000))))
            out = remesh_cut_zone(out, cut, target)
        return out
    return run


_BOOL_PARAMS = [Param("cleanup", "Remailler la zone de coupe", True,
                      tip="Remplace les longs triangles effilés de l'intersection par des triangles "
                          "de la taille de ceux d'origine. Le reste de la pièce n'est pas modifié.")]
for _k, _label, _short in [("union", "Union…", "union"),
                           ("difference", "Différence…", "différence"),
                           ("intersection", "Intersection…", "intersection")]:
    _params = list(_BOOL_PARAMS)
    if _k == "difference":
        _params.append(Param("margin", "Marge (jeu) autour de l'objet retiré", 0.2, 0.0, 100, 0.05, suffix=" mm",
                             tip="Trou avec marge : l'objet retiré est grossi de cette distance avant la "
                                 "soustraction (décalage exact par champ de distance, GPU). "
                                 "0 = différence exacte."))
    register(Operation(f"bool_{_k}", _label, _short, _boolean(_k), _params, menu="Booléens",
                       needs_second=True,
                       description="Calcul exact des intersections (Manifold) : résultat fermé, sans "
                                   "auto-intersection, zone de coupe maillée."))


# ================================================================ utilitaires
def suggest_lengths(mesh: Mesh) -> dict:
    e = mesh.edge_lengths()
    if len(e) == 0:
        return {}
    return {"mean": float(e.mean()), "max": float(e.max()), "median": float(np.median(e))}



# ====================================================== quads + subdivision
def catmull_clark(V: np.ndarray, polys: list, levels: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Subdivision de Catmull-Clark (polygones quelconques, bords et morceaux séparés acceptés), en numpy.
    Remplace le filtre de MeshLab, qui pouvait échouer (« bad allocation ») ou faire planter l'application.
    Renvoie (sommets, quadrangles)."""
    V = np.asarray(V, float)
    k = np.array([len(f) for f in polys], np.int64)
    flat = np.concatenate([np.asarray(f, np.int64) for f in polys]) if len(polys) else np.zeros(0, np.int64)
    for _ in range(int(levels)):
        nv, nf = len(V), len(k)
        start = np.concatenate([[0], np.cumsum(k)[:-1]])
        fid = np.repeat(np.arange(nf), k)
        pos = np.arange(len(flat)) - np.repeat(start, k)
        nxt = flat[np.repeat(start, k) + (pos + 1) % np.repeat(k, k)]
        prv_idx = np.repeat(start, k) + (pos - 1) % np.repeat(k, k)
        # points de face
        FP = np.zeros((nf, 3))
        np.add.at(FP, fid, V[flat])
        FP /= k[:, None]
        # arêtes non orientées
        a, b = np.minimum(flat, nxt), np.maximum(flat, nxt)
        key = a * nv + b
        uk, corner_edge = np.unique(key, return_inverse=True)
        ne = len(uk)
        ea, eb = uk // nv, uk % nv
        nfe = np.bincount(corner_edge, minlength=ne)                     # faces par arête (1 = bord)
        fsum = np.zeros((ne, 3))
        np.add.at(fsum, corner_edge, FP[fid])
        mid = (V[ea] + V[eb]) / 2
        inner = nfe >= 2
        EP = mid.copy()
        EP[inner] = (V[ea[inner]] + V[eb[inner]] + fsum[inner] / nfe[inner, None] * 2) / 4
        # nouveaux sommets d'origine
        val = np.bincount(np.r_[ea, eb], minlength=nv).astype(float)        # arêtes incidentes
        nfv = np.bincount(flat, minlength=nv).astype(float)                 # faces incidentes
        Fv = np.zeros((nv, 3))
        np.add.at(Fv, flat, FP[fid])
        Rv = np.zeros((nv, 3))
        np.add.at(Rv, ea, mid)
        np.add.at(Rv, eb, mid)
        safe = np.maximum(val, 1)
        NV = V.copy()
        interior = (val > 0) & (nfv > 0)
        n = safe[interior, None]
        NV[interior] = (Fv[interior] / nfv[interior, None] + 2 * Rv[interior] / n + (n - 3) * V[interior]) / n
        bd = ~inner
        if bd.any():                                                        # sommets de bord : règle de courbe
            bv = np.r_[ea[bd], eb[bd]]
            other = np.r_[eb[bd], ea[bd]]
            cnt = np.bincount(bv, minlength=nv)
            S = np.zeros((nv, 3))
            np.add.at(S, bv, V[other])
            m = cnt == 2
            NV[m] = 0.75 * V[m] + S[m] / 8
            NV[cnt > 2] = V[cnt > 2]                                      # coin non manifold : fixe
        # nouveaux quadrangles : sommet, point d'arête suivant, point de face, point d'arête précédent
        e_next = corner_edge
        e_prev = corner_edge[prv_idx]
        quads = np.stack([flat, nv + e_next, nv + ne + fid, nv + e_prev], 1)
        V = np.vstack([NV, EP, FP])
        k = np.full(len(quads), 4, np.int64)
        flat = quads.ravel()
    return V, flat.reshape(-1, 4) if len(flat) == 4 * len(k) else flat


def pair_triangles(V: np.ndarray, F: np.ndarray, max_cos: float = 0.6, min_dot: float = 0.85) -> list:
    """Triangles réunis deux à deux en quadrangles (les plus carrés d'abord) ; les triangles sans bon voisin
    restent des triangles. Toujours un maillage polygonal cohérent (le filtre de MeshLab pouvait produire des
    polygones aux sommets répétés)."""
    V = np.asarray(V, float)
    F = np.asarray(F, np.int64)
    nf, nv = len(F), len(V)
    a = F.ravel()
    b = F[:, [1, 2, 0]].ravel()
    c = F[:, [2, 0, 1]].ravel()
    fid = np.repeat(np.arange(nf), 3)
    key, rkey = a * nv + b, b * nv + a
    order = np.argsort(key)
    pos = np.searchsorted(key[order], rkey)
    pos = np.minimum(pos, len(order) - 1)
    hit = key[order][pos] == rkey
    h1 = np.nonzero(hit & (a < b))[0]                 # chaque arête intérieure une fois
    h2 = order[pos[h1]]
    f1, f2 = fid[h1], fid[h2]
    A, B, C, D = a[h1], b[h1], c[h1], c[h2]
    quad = np.stack([A, D, B, C], 1)                  # a → d → b → c : même sens que les deux triangles
    P = V[quad]
    e1 = P - np.roll(P, 1, axis=1)
    e2 = np.roll(P, -1, axis=1) - P
    n1 = np.linalg.norm(e1, axis=2)
    n2 = np.linalg.norm(e2, axis=2)
    cos = np.abs(np.einsum("qij,qij->qi", -e1, e2)) / np.maximum(n1 * n2, 1e-30)
    worst = cos.max(1)
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-30)
    flat = np.einsum("ij,ij->i", fn[f1], fn[f2])
    ok = (worst < max_cos) & (flat > min_dot) & (f1 != f2)
    idx = np.nonzero(ok)[0]
    idx = idx[np.argsort(worst[idx], kind="stable")]
    used = np.zeros(nf, bool)
    polys = []
    for i in idx:                                     # glouton : les meilleurs quadrangles d'abord
        if used[f1[i]] or used[f2[i]]:
            continue
        used[f1[i]] = used[f2[i]] = True
        polys.append(quad[i])
    polys.extend(F[~used])
    return polys


def quad_subd(mesh: Mesh, length: float = 2.0, levels: int = 1, iterations: int = 6) -> Mesh:
    """Formes organiques : maillage régulier → quadrangles → subdivision de Catmull-Clark (surface lisse),
    retriangulé pour la suite (STL). Chaque niveau multiplie le nombre de faces par 4."""
    ms = mesh.to_meshlab()
    import pymeshlab
    n_est = mesh.area() / max(float(length), 1e-6) ** 2 * 1.15 * 4 ** int(levels)
    n_base = n_est / 4 ** int(levels)            # quadrangles appariés un à un (boucle Python) : borne à part
    if n_est > 12_000_000 or n_base > 1_000_000:
        lmin = float(np.sqrt(mesh.area() * 1.15 / 1_000_000))
        raise ValueError(f"résultat trop lourd (≈ {max(n_est, n_base) / 1e6:.1f} millions de faces) : prenez des "
                         f"quadrangles d'au moins {lmin:.2g} mm ou moins de niveaux de subdivision")
    ms.meshing_isotropic_explicit_remeshing(targetlen=pymeshlab.PureValue(float(length)), iterations=int(iterations))
    cancel.checkpoint()
    cur = ms.current_mesh()
    V = cur.vertex_matrix()
    polys = pair_triangles(V, cur.face_matrix())
    if not polys:
        raise ValueError("le remaillage en quadrangles a échoué (maillage trop abîmé ? réparez-le d'abord)")
    cancel.checkpoint()
    V, Q = catmull_clark(V, polys, int(levels)) if int(levels) > 0 else (V, None)
    if Q is None:                       # pas de subdivision : polygones triangulés en éventail
        F = np.array([(f[0], f[i], f[i + 1]) for f in polys for i in range(1, len(f) - 1)], np.int64)
    else:
        F = np.vstack([Q[:, [0, 1, 2]], Q[:, [0, 2, 3]]])
    out = Mesh(V, F)
    if out.n_faces == 0:
        raise ValueError("le remaillage en quadrangles a échoué (maillage trop abîmé ? réparez-le d'abord)")
    return out


register(Operation(
    "quad_subd", "Quadrangles + SubD…", "SubD", quad_subd,
    [Param("length", "Taille des quadrangles", 2.0, 0.05, 200, 0.5, suffix=" mm",
           tip="Maillage de départ régulier, avant subdivision"),
     Param("levels", "Niveaux de subdivision", 1, 0, 4, 1, decimals=0,
           tip="Catmull-Clark : chaque niveau lisse la surface et multiplie les faces par 4"),
     Param("iterations", "Itérations du remaillage", 6, 1, 30, 1, decimals=0)],
    menu="Remaillage",
    description="Pour les formes organiques : remaille en quadrangles réguliers puis lisse par subdivision "
                "Catmull-Clark. La forme s'arrondit légèrement (arêtes vives adoucies).",
))
