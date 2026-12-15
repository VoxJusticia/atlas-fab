"""Diagnostic de maillage et épaisseur de paroi (comme l'assistant de réparation de Magics / Netfabb).

- `wall_thickness` : épaisseur locale de chaque triangle, deux méthodes (comme Magics) :
  rayon — distance à la paroi d'en face, mesurée vers l'intérieur selon la normale (épaisseur d'une paroi,
  exacte jusqu'aux bords) ; sphère — diamètre de la plus grosse boule intérieure qui touche le triangle
  (épaisseur « de matière » locale : plus faible près des arêtes, détecte aussi les pointes fines).
- `diagnose` : contrôles (coques, bords libres / trous, arêtes non-manifold, normales incohérentes ou
  inversées, triangles dégénérés, doublons, auto-intersections, parois trop fines), chacun avec les faces
  concernées pour les montrer sur la pièce.
- `repair_all` : réparation en un clic de tout ce qui peut l'être sans changer la forme.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .cancel import checkpoint
import numpy as np
from scipy import sparse
from scipy.sparse.csgraph import connected_components

from .mesh import Mesh
from ..fmt import nb

OK, WARN, ERROR, INFO = "ok", "warn", "error", "info"


# =================================================================== utilitaires
def face_normals_areas(mesh: Mesh):
    v, f = mesh.vertices, mesh.faces
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    a = np.linalg.norm(n, axis=1)
    return n / np.maximum(a, 1e-300)[:, None], a / 2


def _edges(mesh: Mesh):
    """Demi-arêtes orientées, clé d'arête non orientée, face propriétaire."""
    f = mesh.faces
    he = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    owner = np.tile(np.arange(len(f)), 3)
    lo, hi = he.min(1), he.max(1)
    key = lo.astype(np.int64) * (mesh.n_vertices + 1) + hi
    return he, key, owner


def shells(mesh: Mesh) -> np.ndarray:
    """Coque (composante connexe par arêtes) de chaque face."""
    he, key, owner = _edges(mesh)
    order = np.argsort(key, kind="stable")
    ks, fs = key[order], owner[order]
    same = ks[1:] == ks[:-1]
    m = mesh.n_faces
    g = sparse.csr_matrix((np.ones(same.sum(), np.int8), (fs[:-1][same], fs[1:][same])), shape=(m, m))
    return connected_components(g, directed=False)[1]


def _signed_volumes(mesh: Mesh, lab: np.ndarray) -> np.ndarray:
    v, f = mesh.vertices, mesh.faces
    c = v.mean(0)
    a, b, d = v[f[:, 0]] - c, v[f[:, 1]] - c, v[f[:, 2]] - c
    vol = np.einsum("ij,ij->i", a, np.cross(b, d)) / 6
    return np.bincount(lab, weights=vol, minlength=lab.max() + 1)


# =================================================================== épaisseur
THICKNESS_METHODS = ["Rayon (paroi d'en face)", "Sphère inscrite (matière locale)"]


def ray_thickness(mesh: Mesh, max_thickness: float | None = None) -> np.ndarray:
    """Distance du centre de chaque triangle à la paroi d'en face, vers l'intérieur (NaN = rien en face)."""
    import pyvista as pv
    import vtk
    v, f = mesh.vertices, mesh.faces
    n, area = face_normals_areas(mesh)
    c = v[f].mean(1)
    diag = float(np.linalg.norm(np.ptp(v, axis=0)))
    L = float(max_thickness or diag)
    poly = pv.PolyData(v, np.c_[np.full(len(f), 3), f].ravel())
    loc = vtk.vtkStaticCellLocator()
    loc.SetDataSet(poly)
    loc.BuildLocator()
    p1 = c - n * (1e-6 * diag)
    p2 = c - n * L
    tt, sid, cid = vtk.reference(0.0), vtk.reference(0), vtk.reference(0)
    x, pc = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    out = np.full(len(f), np.nan)
    for i in range(len(f)):
        if area[i] > 0 and loc.IntersectWithLine(p1[i], p2[i], 1e-12, tt, x, pc, sid, cid):
            out[i] = tt.get() * L
    return out


def thickness(mesh: Mesh, method: str = THICKNESS_METHODS[0], max_thickness: float | None = None, progress=None):
    if method == THICKNESS_METHODS[1]:
        return wall_thickness(mesh, max_thickness, progress)
    return ray_thickness(mesh, max_thickness)


def wall_thickness(mesh: Mesh, max_thickness: float | None = None, progress=None,
                   iterations: int = 16) -> np.ndarray:
    """Épaisseur (mm) au centre de chaque triangle : diamètre de la plus grosse boule intérieure tangente.

    Recherche par dichotomie du rayon r tel que la boule de centre c − n·r reste dans la pièce
    (distance à la surface ≥ r). Plafonnée à max_thickness (défaut : moitié de la diagonale)."""
    from .curves import SurfaceProjector
    if mesh.n_faces == 0:
        return np.zeros(0)
    v, f = mesh.vertices, mesh.faces
    n, area = face_normals_areas(mesh)
    c = v[f].mean(1)
    diag = float(np.linalg.norm(np.ptp(v, axis=0)))
    rmax = (max_thickness or diag) / 2
    eps = 1e-6 * diag
    pr = SurfaceProjector(mesh)

    def inside(r, ids):
        p = c[ids] - n[ids] * r[:, None]
        out = np.empty(len(ids), bool)
        for s in range(0, len(ids), 100_000):
            q, _, _ = pr.project(p[s:s + 100_000])
            d = np.linalg.norm(p[s:s + 100_000] - q, axis=1)
            out[s:s + 100_000] = d >= r[s:s + 100_000] * (1 - 2e-3) - eps
        return out

    ids = np.arange(len(f))
    lo = np.zeros(len(f))
    hi = np.full(len(f), rmax)
    full = inside(hi, ids)              # boule maximale déjà dedans : épaisseur plafonnée
    lo[full] = rmax
    todo = ids[~full]
    for it in range(iterations):
        checkpoint()
        if progress:
            progress(it, iterations)
        if not len(todo):
            break
        mid = (lo[todo] + hi[todo]) / 2
        ok = inside(mid, todo)
        lo[todo[ok]] = mid[ok]
        hi[todo[~ok]] = mid[~ok]
        # assez précis (0,5 %) : on arrête ces faces
        todo = todo[(hi[todo] - lo[todo]) > 5e-3 * np.maximum(hi[todo], 1e-9) + eps]
    t = lo + hi
    t[full] = 2 * rmax
    t[area <= 0] = np.nan
    return t


# =================================================================== diagnostic
@dataclass
class Check:
    key: str
    label: str
    status: str                       # ok / warn / error / info
    text: str
    faces: np.ndarray | None = None   # masque des faces concernées (pour « Montrer »)
    fix: str = ""                     # ce que fait « Tout réparer » ou que faire sinon


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    summary: str = ""
    thickness: np.ndarray | None = None

    def problems(self) -> int:
        return sum(c.status in (WARN, ERROR) for c in self.checks)

    def text(self) -> str:
        sym = {OK: "OK ", WARN: "/!\\", ERROR: "XX ", INFO: " i "}
        lines = [self.summary, ""]
        lines += [f"[{sym[c.status]}] {c.label} : {c.text}" + (f"  -> {c.fix}" if c.fix and c.status != OK else "")
                  for c in self.checks]
        return "\n".join(lines)


def self_intersections(mesh: Mesh) -> np.ndarray:
    """Masque des triangles qui en traversent un autre (MeshLab)."""
    import pymeshlab as ml
    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(vertex_matrix=mesh.vertices, face_matrix=mesh.faces.astype(np.int32)))
    try:
        ms.compute_selection_by_self_intersections_per_face()
    except Exception:  # noqa: BLE001  (filtre absent / maillage vide)
        return np.zeros(mesh.n_faces, bool)
    sel = ms.current_mesh().face_selection_array()
    return np.asarray(sel, bool) if len(sel) == mesh.n_faces else np.zeros(mesh.n_faces, bool)


def folded_faces(mesh: Mesh) -> np.ndarray:
    """Triangles « froissés » : retournés par rapport à la surface autour d'eux (on voit leur dos, en noir),
    ou qui traversent la pièce elle-même."""
    if mesh.n_faces == 0:
        return np.zeros(0, bool)
    V, F = mesh.vertices, mesh.faces
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])          # longueur = 2 × aire
    vn = np.zeros_like(V)
    for k in range(3):
        np.add.at(vn, F[:, k], fn)
    ring = vn[F].sum(1) - fn                                                # voisinage, sans la face elle-même
    unit = fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-30)
    ring /= np.maximum(np.linalg.norm(ring, axis=1, keepdims=True), 1e-30)
    flipped = np.einsum("ij,ij->i", unit, ring) < -0.2
    return flipped | self_intersections(mesh)


def remove_folds(mesh: Mesh, mask: np.ndarray | None = None, rings: int = 2, passes: int = 4,
                 smooth: int = 8) -> tuple[Mesh, list[str]]:
    """Enlève les plis : triangles froissés / retournés / auto-intersectés supprimés avec `rings` rangées
    autour, trou rebouché puis lissé (seulement la zone reprise, le reste de la pièce ne bouge pas).
    `mask` : se limiter à cette zone (sélection)."""
    import pymeshlab as ml
    from scipy.sparse import coo_matrix, diags
    log, total = [], 0
    out = mesh
    for _ in range(passes):
        checkpoint()
        bad = folded_faces(out)
        if mask is not None and len(mask) == out.n_faces and total == 0:
            bad &= mask
        if not bad.any():
            break
        total += int(bad.sum())
        F = out.faces
        nv = out.n_vertices
        zone = bad.copy()
        for _r in range(int(rings)):                                       # + rangées de voisins
            hit = np.zeros(nv, bool)
            hit[F[zone].ravel()] = True
            zone = hit[F].any(1)
        keep = ~zone
        used, loc = np.unique(F[keep], return_inverse=True)
        part = Mesh(out.vertices[used], loc.reshape(-1, 3))
        ms = part.to_meshlab()
        ms.meshing_repair_non_manifold_edges(method="Remove Faces")
        ms.meshing_repair_non_manifold_vertices()
        ms.meshing_remove_unreferenced_vertices()
        n_before = ms.current_mesh().face_number()
        old_nv = ms.current_mesh().vertex_number()
        for _k in range(3):
            try:
                ms.meshing_close_holes(maxholesize=1_000_000, selfintersection=False, refinehole=True)
            except Exception:  # noqa: BLE001
                break
            ms.meshing_repair_non_manifold_edges(method="Remove Faces")
            ms.meshing_remove_unreferenced_vertices()
            if Mesh.from_meshlab(ms).boundary_edge_count() == 0:
                break
        new = Mesh.from_meshlab(ms)
        if new.n_faces <= n_before:
            break
        # lissage de la seule zone rebouchée : sommets ajoutés + 1 rangée, le bord reste fixe
        patch = np.arange(new.n_faces) >= n_before
        movable = np.zeros(new.n_vertices, bool)
        movable[new.faces[patch].ravel()] = True
        movable[:old_nv] &= False
        if smooth and movable.any():
            f = new.faces
            r = np.concatenate([f[:, 0], f[:, 1], f[:, 2], f[:, 1], f[:, 2], f[:, 0]])
            c = np.concatenate([f[:, 1], f[:, 2], f[:, 0], f[:, 0], f[:, 1], f[:, 2]])
            A = coo_matrix((np.ones(len(r)), (r, c)), shape=(new.n_vertices,) * 2).tocsr()
            A.data[:] = 1.0
            W = diags(1.0 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
            v = new.vertices.copy()
            for _s in range(int(smooth)):
                v[movable] = (W @ v)[movable]
            new = Mesh(v, new.faces)
        out = new
    if total:
        log.append(f"{nb(total)} triangle(s) froissé(s) ou retourné(s) enlevé(s), zone rebouchée et lissée")
    left = int(folded_faces(out).sum()) if total else 0
    if left:
        log.append(f"{nb(left)} triangle(s) encore douteux : relancer, ou Décaler › Coque extérieure")
    return out, log


def diagnose(mesh: Mesh, min_thickness: float = 0.0, intersections: bool = True, progress=None,
             method: str = THICKNESS_METHODS[0]) -> Report:
    """Tous les contrôles. min_thickness > 0 : contrôle des parois trop fines (méthode des sphères)."""
    rep = Report()
    nf, nv = mesh.n_faces, mesh.n_vertices
    if nf == 0:
        rep.summary = "Maillage vide."
        return rep
    v, f = mesh.vertices, mesh.faces
    diag = float(np.linalg.norm(np.ptp(v, axis=0)))
    n, area = face_normals_areas(mesh)
    he, key, owner = _edges(mesh)
    uk, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    ecount = cnt[inv]                                     # nb de faces par arête, pour chaque demi-arête
    add = rep.checks.append

    # --- coques
    lab = shells(mesh)
    ns = int(lab.max()) + 1
    sarea = np.bincount(lab, weights=area, minlength=ns)
    small = sarea < 1e-3 * sarea.max()
    smask = small[lab]
    if ns == 1:
        add(Check("shells", "Coques", OK, "1 seule pièce"))
    else:
        txt = f"{ns} pièces séparées" + (f", dont {int(small.sum())} minuscules (débris)" if small.any() else "")
        add(Check("shells", "Coques", WARN if small.any() else INFO, txt, smask if small.any() else None,
                  "supprime les débris (< 0,1 % de la surface de la plus grande)" if small.any() else ""))

    # --- bords libres / trous
    border = ecount == 1
    if border.any():
        bmask = np.zeros(nf, bool)
        bmask[owner[border]] = True
        be = he[border]
        # nombre de boucles = composantes du graphe des arêtes de bord
        verts, local = np.unique(be, return_inverse=True)
        local = local.reshape(-1, 2)
        g = sparse.csr_matrix((np.ones(len(local)), (local[:, 0], local[:, 1])), shape=(len(verts),) * 2)
        nh = connected_components(g, directed=False)[0]
        add(Check("holes", "Trous (bords libres)", ERROR, f"{nh} trou(s), {int(border.sum())} arêtes de bord : "
                  "la pièce n'est pas fermée", bmask, "bouche les trous"))
    else:
        add(Check("holes", "Trous (bords libres)", OK, "aucun : pièce fermée (étanche)"))

    # --- arêtes non-manifold
    nm = ecount > 2
    if nm.any():
        mmask = np.zeros(nf, bool)
        mmask[owner[nm]] = True
        add(Check("nonmanifold", "Arêtes non-manifold", ERROR,
                  f"{int((cnt > 2).sum())} arête(s) partagée(s) par plus de 2 triangles", mmask,
                  "supprime les triangles en trop"))
    else:
        add(Check("nonmanifold", "Arêtes non-manifold", OK, "aucune"))

    # --- orientation : une arête intérieure doit être parcourue dans les 2 sens
    two = ecount == 2
    hk = he[:, 0].astype(np.int64) * (nv + 1) + he[:, 1]
    dup_dir = np.zeros(len(he), bool)
    if two.any():
        o = np.argsort(hk, kind="stable")
        s = hk[o]
        same = np.zeros(len(he), bool)
        same[o[1:]] = s[1:] == s[:-1]
        same[o[:-1]] |= s[1:] == s[:-1]
        dup_dir = same & two
    if dup_dir.any():
        omask = np.zeros(nf, bool)
        omask[owner[dup_dir]] = True
        add(Check("orient", "Normales incohérentes", ERROR,
                  f"{int(omask.sum())} triangle(s) retourné(s) par rapport à leurs voisins", omask,
                  "réoriente les triangles de façon cohérente"))
    else:
        add(Check("orient", "Normales incohérentes", OK, "orientation cohérente"))

    # --- coques retournées (volume négatif) : seulement pour les coques fermées
    closed_shell = np.ones(ns, bool)
    if border.any():
        closed_shell[np.unique(lab[owner[border]])] = False
    vols = _signed_volumes(mesh, lab)
    flipped = closed_shell & (vols < 0) & ~small
    if flipped.any():
        add(Check("inverted", "Pièce retournée", ERROR, f"{int(flipped.sum())} coque(s) avec les normales vers "
                  "l'intérieur (volume négatif)", flipped[lab], "retourne les normales"))
    else:
        add(Check("inverted", "Pièce retournée", OK, "normales vers l'extérieur"))

    # --- triangles dégénérés
    el = np.stack([np.linalg.norm(v[f[:, i]] - v[f[:, (i + 1) % 3]], axis=1) for i in range(3)], 1)
    hmin = 2 * area / np.maximum(el.max(1), 1e-300)          # plus petite hauteur
    degen = (hmin < 1e-6 * diag) | (area <= 0)
    if degen.any():
        add(Check("degenerate", "Triangles dégénérés", WARN, f"{int(degen.sum())} triangle(s) plat(s) ou "
                  "d'aire nulle", degen, "les supprime"))
    else:
        add(Check("degenerate", "Triangles dégénérés", OK, "aucun"))

    # --- doublons
    q = np.round(v / max(1e-6 * diag, 1e-12)).astype(np.int64)
    _, first, vinv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    ndup_v = nv - len(first)
    fs = np.sort(f, axis=1)
    _, fidx, fcnt = np.unique(fs, axis=0, return_index=True, return_counts=True)
    ndup_f = nf - len(fidx)
    if ndup_v or ndup_f:
        dmask = np.zeros(nf, bool)
        if ndup_f:
            keep = np.zeros(nf, bool)
            keep[fidx] = True
            dmask |= ~keep
        add(Check("duplicates", "Doublons", WARN, f"{ndup_v} sommet(s) en double (non soudés), "
                  f"{ndup_f} triangle(s) en double", dmask if dmask.any() else None, "soude et supprime"))
    else:
        add(Check("duplicates", "Doublons", OK, "aucun"))

    # --- auto-intersections
    if intersections:
        checkpoint()
        if progress:
            progress(1, 3)
        si = self_intersections(mesh)
        if si.any():
            multi = ns > 1 and len(np.unique(lab[si])) > 1
            add(Check("intersect", "Auto-intersections", ERROR, f"{int(si.sum())} triangle(s) qui en traversent "
                      "d'autres" + (" (pièces qui se chevauchent)" if multi else ""), si,
                      "fusionne les pièces qui se chevauchent (union)" if multi else
                      "si elles restent : Décaler › Coque extérieure (enveloppe propre)"))
        else:
            add(Check("intersect", "Auto-intersections", OK, "aucune"))

    # --- parois fines
    if min_thickness > 0:
        checkpoint()
        if progress:
            progress(2, 3)
        t = thickness(mesh, method, max_thickness=max(20 * min_thickness, 1e-3 * diag))
        rep.thickness = t
        thin = np.nan_to_num(t, nan=np.inf) < min_thickness
        pct = 100 * area[thin].sum() / max(area.sum(), 1e-300)
        tmin = float(np.nanmin(t))
        if thin.any():
            add(Check("thin", f"Parois < {min_thickness:g} mm", WARN, f"{pct:.1f} % de la surface "
                      f"({int(thin.sum())} triangles) · minimum {tmin:.3f} mm", thin,
                      "à épaissir (Modifier › Épaissir / Décaler) ou accepter"))
        else:
            add(Check("thin", f"Parois < {min_thickness:g} mm", OK, f"aucune · minimum {tmin:.3f} mm"))

    watertight = not border.any() and not nm.any() and not dup_dir.any()
    vol = float(vols[closed_shell].sum()) if watertight else float("nan")
    lo, hi = v.min(0), v.max(0)
    rep.summary = (f"{nb(nf)} triangles · {nb(nv)} sommets · {ns} coque(s) · surface {area.sum():.2f} mm²"
                   + (f" · volume {vol:.2f} mm³" if watertight else " · volume non défini (pas fermé)")
                   + f" · {hi[0]-lo[0]:.2f} × {hi[1]-lo[1]:.2f} × {hi[2]-lo[2]:.2f} mm").replace(",", " ")
    return rep


# =================================================================== réparation
def repair_all(mesh: Mesh, remove_debris: bool = True, close_holes: bool = True, union_shells: bool = True,
               max_hole: int = 100_000, remove_folds_too: bool = True) -> tuple[Mesh, list[str]]:
    """Répare tout ce qui peut l'être sans changer la forme. Renvoie (maillage, journal)."""
    import pymeshlab as ml
    log = []
    n0 = mesh.n_faces
    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(vertex_matrix=mesh.vertices, face_matrix=mesh.faces.astype(np.int32)))
    diag = ms.current_mesh().bounding_box().diagonal()
    ms.meshing_merge_close_vertices(threshold=ml.PureValue(diag * 1e-6))
    ms.meshing_remove_duplicate_faces()
    ms.meshing_remove_null_faces()
    ms.meshing_remove_unreferenced_vertices()
    ms.meshing_repair_non_manifold_edges(method="Remove Faces")
    ms.meshing_repair_non_manifold_vertices()
    ms.meshing_remove_unreferenced_vertices()
    out = Mesh.from_meshlab(ms)
    if out.n_faces != n0:
        log.append(f"nettoyage (doublons, triangles nuls, non-manifold) : {n0 - out.n_faces:+,} triangles"
                   .replace("+", "−").replace(",", " "))
    # débris
    if remove_debris and out.n_faces:
        lab = shells(out)
        _, area = face_normals_areas(out)
        sarea = np.bincount(lab, weights=area)
        keep = sarea[lab] >= 1e-3 * sarea.max()
        if not keep.all():
            log.append(f"{int((sarea < 1e-3 * sarea.max()).sum())} débris supprimé(s)")
            used, loc = np.unique(out.faces[keep], return_inverse=True)
            out = Mesh(out.vertices[used], loc.reshape(-1, 3))
    # orientation cohérente puis vers l'extérieur, coque par coque
    ms = out.to_meshlab()
    ms.meshing_re_orient_faces_coherently()
    if close_holes:
        before = ms.current_mesh().face_number()
        # un bord « pincé » (qui repasse par le même sommet) fait dupliquer ce sommet et ajouter des triangles
        # plats : on resoude, on retire les triangles nuls et on rebouche, jusqu'à stabilité
        for _ in range(3):
            try:
                ms.meshing_close_holes(maxholesize=int(max_hole), selfintersection=False, refinehole=False)
            except Exception:  # noqa: BLE001
                pass
            n_before = ms.current_mesh().face_number()
            ms.meshing_merge_close_vertices(threshold=ml.PureValue(diag * 1e-6))
            ms.meshing_remove_null_faces()
            ms.meshing_remove_duplicate_faces()
            ms.meshing_remove_unreferenced_vertices()
            ms.meshing_repair_non_manifold_edges(method="Remove Faces")
            ms.meshing_remove_unreferenced_vertices()
            if ms.current_mesh().face_number() == n_before and Mesh.from_meshlab(ms).boundary_edge_count() == 0:
                break
        if ms.current_mesh().face_number() > before:
            log.append(f"trous bouchés ({ms.current_mesh().face_number() - before} triangles ajoutés)")
    out = Mesh.from_meshlab(ms)
    lab = shells(out)
    vols = _signed_volumes(out, lab)
    neg = vols < 0
    if neg.any():
        f = out.faces.copy()
        flip = neg[lab]
        f[flip] = f[flip][:, [0, 2, 1]]
        out = Mesh(out.vertices, f)
        log.append(f"{int(neg.sum())} coque(s) retournée(s) (normales vers l'extérieur)")
    # pièces qui se chevauchent : union exacte (Manifold)
    if union_shells and lab.max() > 0:
        try:
            import manifold3d as m3d
            parts = []
            for k in range(int(lab.max()) + 1):
                used, loc = np.unique(out.faces[lab == k], return_inverse=True)
                parts.append(Mesh(out.vertices[used], loc.reshape(-1, 3)).to_manifold())
            u = m3d.Manifold.batch_boolean(parts, m3d.OpType.Add)
            merged = Mesh.from_manifold(u)
            if merged.n_faces:
                if int(shells(merged).max()) + 1 < len(parts):
                    log.append(f"{len(parts)} pièces qui se chevauchaient fusionnées (union exacte)")
                out = merged
        except Exception:  # noqa: BLE001  (coque encore ouverte : on garde tel quel)
            pass
    if remove_folds_too and out.n_faces:
        try:
            out, flog = remove_folds(out)
            log += flog
        except Exception:  # noqa: BLE001  (plis : facultatif, on garde la réparation faite)
            pass
    if not log:
        log.append("rien à réparer")
    return out, log
