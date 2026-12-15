"""Congés : arrondi des arêtes vives par « boule roulante » (ouverture / fermeture morphologique).

- Arêtes extérieures (convexes) : décaler de −r puis de +r. Une boule de rayon r qui roule à
  l'intérieur ne peut pas entrer dans un coin vif : il devient un arc de rayon r.
- Angles rentrants (concaves) : +r puis −r (la boule roule à l'extérieur).
Les faces planes et les grands rayons ne bougent pas (au voxel près, distance exacte en bande).

Avec une sélection, seule la zone autour des faces sélectionnées est modifiée : le reste de la pièce
garde sa géométrie exacte (le résultat arrondi est recollé par booléen dans la zone).
"""
from __future__ import annotations

import numpy as np

from ..core.mesh import Mesh
from .base import Operation, Param, register
from .offset_ops import MAX_VOXELS, offset_mesh

METHODS = ["Par arête (exact, type CAO)", "Boule roulante : exacte (Minkowski)",
           "Boule roulante : champ de distance (grandes pièces)"]

FILLET_MODES = ["Arêtes extérieures (convexes)", "Angles rentrants (concaves)", "Les deux"]

_DIRS = np.vstack([np.eye(3), -np.eye(3), np.array(np.meshgrid([-1, 1], [-1, 1], [-1, 1])).reshape(3, -1).T
                   / np.sqrt(3)])


def sharp_edges(mesh: Mesh, selection: np.ndarray | None, angle_deg: float = 20.0, details: bool = False):
    """Arêtes vives (angle entre faces > angle_deg) à arrondir : celles dont les 2 faces sont sélectionnées,
    sinon celles qui touchent la sélection. Renvoie (K, 2, 3) segments, et avec details=True aussi
    les normales des 2 faces (K, 2, 3) et la convexité (K,)."""
    v, f = mesh.vertices, mesh.faces
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-30)
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    fid = np.tile(np.arange(len(f)), 3)
    key = np.sort(e, axis=1)
    order = np.lexsort((key[:, 1], key[:, 0]))
    key, fid = key[order], fid[order]
    same = np.all(key[1:] == key[:-1], axis=1)
    i = np.nonzero(same)[0]                       # paires (i, i+1) = même arête, 2 faces
    fa, fb = fid[i], fid[i + 1]
    sharp = (fn[fa] * fn[fb]).sum(1) < np.cos(np.radians(angle_deg))
    if selection is None:
        pick = sharp
    else:
        pick = sharp & selection[fa] & selection[fb]
        if not pick.any():
            pick = sharp & (selection[fa] | selection[fb])
    segs = v[key[i[pick]]]
    if not details:
        return segs
    fa, fb = fa[pick], fb[pick]
    cb = v[f[fb]].mean(1)
    convex = ((cb - segs[:, 0]) * fn[fa]).sum(1) < 0     # la face b passe sous le plan de la face a
    return segs, np.stack([fn[fa], fn[fb]], 1), convex


def edge_tools(segs, normals, convex, r: float, extend: float):
    """Outils exacts « type CAO » : pour chaque arête, la matière entre l'arête et l'arc tangent aux
    deux faces (à retirer si l'arête est convexe, à ajouter si elle est rentrante)."""
    import manifold3d as m3
    eps = max(r * 1e-3, 1e-5)
    nseg = int(np.clip(np.ceil(np.pi / np.arccos(max(1 - 0.005 / r, -1))), 32, 256))
    disc = m3.CrossSection.circle(r, nseg)
    out = []
    for (a, b), (n1, n2), cvx in zip(segs, normals, convex):
        d = b - a
        L = float(np.linalg.norm(d))
        if L < 1e-9:
            continue
        d /= L
        p1 = n1 - (n1 @ d) * d
        p2 = n2 - (n2 @ d) * d
        p1 /= np.linalg.norm(p1)
        p2 /= np.linalg.norm(p2)
        s = 1.0 if cvx else -1.0                       # côté du centre : dans la matière ou à l'extérieur
        k = 1.0 + float(p1 @ p2)
        if k < 1e-6:
            continue
        c = -s * r * (p1 + p2) / k                     # centre (relatif au point de l'arête)
        t1, t2 = c + s * r * p1, c + s * r * p2        # points de tangence
        o = s * eps * (p1 + p2)                        # triangle légèrement débordant (pas de faces confondues)
        t1e, t2e = t1 + s * eps * p1, t2 + s * eps * p2
        e1 = p1
        e2 = np.cross(d, e1)
        to2 = lambda q: (float(q @ e1), float(q @ e2))  # noqa: E731
        tri = m3.CrossSection([np.array([to2(o), to2(t1e), to2(t2e)])], m3.FillRule.NonZero)
        if tri.is_empty():
            tri = m3.CrossSection([np.array([to2(o), to2(t2e), to2(t1e)])], m3.FillRule.NonZero)
        prof = tri - disc.translate(to2(c))
        ext = extend if cvx else eps
        solid = m3.Manifold.extrude(prof, L + 2 * ext).translate((0, 0, -ext))
        frame = np.column_stack([e1, e2, d, a])
        out.append((solid.transform(frame), bool(cvx)))
    return out


def _zone(segments: np.ndarray, reach: float):
    """Volume autour des arêtes à arrondir (enveloppes convexes des segments gonflés de reach)."""
    import manifold3d as m3
    mid = segments.mean(1)
    cell = reach
    while True:
        _, inv = np.unique(np.floor(mid / cell).astype(np.int64), axis=0, return_inverse=True)
        inv = inv.ravel()
        if inv.max() < 3000:
            break
        cell *= 1.6
    hulls = []
    for k in range(int(inv.max()) + 1):
        segs = segments[inv == k]
        if len(segs) <= 8:      # un tube par segment : la zone colle à l'arête
            for sgm in segs:   # gonflé seulement perpendiculairement : la zone s'arrête au bout de l'arête
                d = sgm[1] - sgm[0]
                d /= max(np.linalg.norm(d), 1e-30)
                perp = _DIRS - (_DIRS @ d)[:, None] * d
                perp = perp[np.linalg.norm(perp, axis=1) > 0.3]
                perp /= np.linalg.norm(perp, axis=1, keepdims=True)
                hulls.append(m3.Manifold.hull_points((sgm[:, None, :] + reach * perp[None]).reshape(-1, 3)))
        else:
            pts = np.unique(segs.reshape(-1, 3), axis=0)
            hulls.append(m3.Manifold.hull_points((pts[:, None, :] + reach * _DIRS[None]).reshape(-1, 3)))
    return m3.Manifold.batch_boolean(hulls, m3.OpType.Add)


def fillet(mesh: Mesh, radius: float = 1.0, mode: str = FILLET_MODES[0], method: str = METHODS[0],
           voxel: float = 0.0, simplify: float = 0.01, selection: np.ndarray | None = None) -> Mesh:
    r = float(radius)
    out, floor = _fillet(mesh, r, mode, method, voxel, selection)
    if (out.is_empty() if hasattr(out, "is_empty") else out.n_faces == 0):
        raise ValueError(f"Rayon trop grand pour cette pièce ({r:g} mm) : l'arrondi la fait disparaître. "
                         "Réduisez le rayon (au plus la moitié de l'épaisseur la plus fine).")
    if float(simplify) <= 0:
        return simplify_result(out, 0.0)
    # champ de distance : la surface vient d'un marching cubes à voxel / 20 près -> simplifier en dessous
    # de cette précision ne retire que du bruit de grille ; plafonné à rayon / 10 pour garder l'arrondi
    return simplify_result(out, min(max(float(simplify), floor), r / 10))


def simplify_result(m, tol: float) -> Mesh:
    """Allège le maillage (Manifold : la surface ne s'écarte jamais de plus de `tol`, la pièce reste fermée)."""
    if tol <= 0:
        return m if isinstance(m, Mesh) else Mesh.from_manifold(m)
    # as_original : oublie les faces d'origine des booléens, sinon Manifold ne fusionne pas les triangles
    # issus de faces différentes (la simplification perdrait plus de la moitié de son effet)
    mf = m.to_manifold() if isinstance(m, Mesh) else m
    return Mesh.from_manifold(mf.as_original().simplify(tol))


def _fillet(mesh: Mesh, r: float, mode: str, method: str, voxel: float, selection):
    import manifold3d as m3
    if r <= 0:
        raise ValueError("Le rayon doit être positif.")
    if mesh.boundary_edge_count() > 0:
        raise ValueError("Les congés demandent une pièce fermée : lancez d'abord Réparer / Remplir les trous.")
    base = mesh.to_manifold()
    if method == METHODS[0]:
        segs, normals, convex = sharp_edges(mesh, selection, details=True)
        keep = convex if mode == FILLET_MODES[0] else ~convex if mode == FILLET_MODES[1] else np.ones_like(convex)
        if not keep.any():
            raise ValueError("Aucune arête vive de ce type " + ("dans la sélection" if selection is not None else
                             "sur la pièce") + " (angle entre faces > 20°).")
        tools = edge_tools(segs[keep], normals[keep], convex[keep], r, extend=0.15 * r)
        cut = [t for t, cvx in tools if cvx]
        add = [t for t, cvx in tools if not cvx]
        out = base
        if cut:
            out = out - m3.Manifold.batch_boolean(cut, m3.OpType.Add)
        if add:
            out = out + m3.Manifold.batch_boolean(add, m3.OpType.Add)
        return out, 0.0
    zone = None
    work = mesh
    if selection is not None and selection.any():
        segs = sharp_edges(mesh, selection)
        if len(segs) == 0:
            raise ValueError("Aucune arête vive dans la sélection (angle entre faces > 20°). Sélectionnez les faces "
                             "de part et d'autre de l'arête à arrondir.")
        zone = _zone(segs, 1.5 * r)
        # calcul sur un morceau autour de la zone seulement (ses bords artificiels sont à plus de 1,5 r)
        bb = np.asarray(zone.bounding_box())
        lo, hi = bb[:3] - 3 * r, bb[3:] + 3 * r
        piece = base ^ m3.Manifold.cube(tuple(hi - lo)).translate(tuple(lo))
        work = Mesh.from_manifold(piece)
        if work.n_faces == 0:
            raise ValueError("La sélection ne touche pas la pièce.")
    floor = 0.0
    exact = method == METHODS[1]
    if exact:   # ouverture / fermeture exactes : sommes de Minkowski avec une boule (Manifold, C++)
        segs_ball = int(np.clip(np.ceil(np.pi / np.arccos(max(1 - 0.01 / r, -1))), 24, 96))
        ball = m3.Manifold.sphere(r, segs_ball)
        W = work.to_manifold()
        if mode in (FILLET_MODES[0], FILLET_MODES[2]):
            W = W.minkowski_difference(ball)
            if W.is_empty():
                raise ValueError("La pièce est plus fine que 2 × rayon : elle disparaît. Réduisez le rayon.")
            W = W.minkowski_sum(ball)
        if mode in (FILLET_MODES[1], FILLET_MODES[2]):
            W = W.minkowski_sum(ball).minkowski_difference(ball)
        R = Mesh.from_manifold(W)
    else:       # grandes pièces : champ de distance sur grille (GPU), précision ≈ voxel
        lo, hi = work.bounds()
        size = hi - lo + 2 * r
        h = float(voxel) if voxel > 0 else max(min(float(size.max()) / 400, r / 10),
                                               float(np.cbrt(np.prod(size + 2 * r) / MAX_VOXELS)) * 1.05)
        if h > r / 2.5:
            raise ValueError(f"Rayon trop petit pour la taille de la zone (voxel {h:.3f} mm). Sélectionnez "
                             "seulement les arêtes à arrondir, ou augmentez le rayon.")
        tol = h / 20
        floor = tol
        R = work
        try:
            if mode in (FILLET_MODES[0], FILLET_MODES[2]):
                R = offset_mesh(offset_mesh(R, -r, h, smooth=False, tolerance=tol), r, h, smooth=False,
                                tolerance=tol)
            if mode in (FILLET_MODES[1], FILLET_MODES[2]):
                R = offset_mesh(offset_mesh(R, r, h, smooth=False, tolerance=tol), -r, h, smooth=False,
                                tolerance=tol)
        except ValueError as exc:
            raise ValueError(f"{exc} (une paroi plus fine que 2 × rayon disparaît : réduisez le rayon)") from exc
    if R.n_faces == 0:
        raise ValueError("La pièce est plus fine que 2 × rayon : elle disparaît. Réduisez le rayon.")
    if zone is None:
        return R, floor
    rm = R.to_manifold()
    out = base
    if mode in (FILLET_MODES[0], FILLET_MODES[2]):
        out = out - ((base - rm) ^ zone)
    if mode in (FILLET_MODES[1], FILLET_MODES[2]):
        out = out + ((rm - base) ^ zone)
    return out, floor


register(Operation(
    "fillet", "Congés (arrondir les arêtes)…", "congés", fillet,
    [Param("radius", "Rayon", 1.0, 0.01, 1000, 0.25, suffix=" mm"),
     Param("mode", "Arêtes", FILLET_MODES[0], choices=FILLET_MODES),
     Param("method", "Calcul", METHODS[0], choices=METHODS,
           tip="Par arête : arrondi exact de chaque arête vive (sélectionnée ou toutes), comme en CAO.\n"
               "Boule roulante : arrondit aussi les coins en sphère ; Minkowski = exact mais lent sur les "
               "grosses pièces, champ de distance = rapide, précision ≈ voxel."),
     Param("voxel", "Voxel du champ de distance (0 = auto)", 0.0, 0.0, 100, 0.01, suffix=" mm",
           tip="Auto = rayon / 10 au plus. Plus petit = arrondi plus fidèle, calcul plus long."),
     Param("simplify", "Simplifier ensuite (écart max, 0 = non)", 0.01, 0.0, 1.0, 0.005, decimals=3, suffix=" mm",
           tip="Retire les triangles inutiles après le congé, sans que la surface s'écarte de plus de cette "
               "valeur ; la pièce reste fermée. Champ de distance : au moins voxel / 20 (sa propre précision), "
               "plafonné à rayon / 10. Divise souvent le poids par 3 à 5.")],
    menu="Modifier", uses_selection=True,
    description="Arrondit les arêtes vives au rayon donné (boule roulante). Avec une sélection (pinceau B sur "
                "les arêtes), seule cette zone change ; le reste garde sa géométrie exacte.",
))
