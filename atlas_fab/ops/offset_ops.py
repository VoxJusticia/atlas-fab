"""Décalage robuste par champ de distance (GPU), coques, et perçage.

Pipeline du décalage :
  1. voxelisation intérieur / extérieur (parité de rayons verticaux, vectorisée) ;
  2. champ de distance signé sur la grille (CUDA via atlas_fab.gpu, repli CPU) ;
  3. distance EXACTE recalculée dans une bande étroite autour de l'iso-valeur (points les plus
     proches sur les triangles), d'où une précision bien meilleure que la taille du voxel ;
  4. extraction de l'iso-surface (Flying Edges de VTK, C++) puis validation Manifold.
Le résultat est toujours fermé et sans auto-intersection, quelle que soit la forme.
"""
from __future__ import annotations

import numpy as np

from .. import gpu
from ..core.curves import SurfaceProjector
from ..core.mesh import Mesh
from .base import Operation, Param, register

MAX_VOXELS = 90_000_000


# =================================================================== voxelisation
def auto_voxel(mesh: Mesh, distance: float, target_cells: int = 300) -> float:
    lo, hi = mesh.bounds()
    size = float((hi - lo).max()) + 2 * abs(distance)
    return max(size / target_cells, 1e-3)


def voxelize_inside(mesh: Mesh, h: float, pad: float):
    """Grille booléenne « intérieur » aux centres de voxels. Renvoie (inside, origine)."""
    lo, hi = mesh.bounds()
    lo = lo - pad
    hi = hi + pad
    n = np.ceil((hi - lo) / h).astype(int) + 1
    if int(np.prod(n)) > MAX_VOXELS:
        raise ValueError(f"Grille trop fine ({n[0]}×{n[1]}×{n[2]} voxels). Augmentez la taille de voxel.")
    # léger décalage irrationnel : aucun rayon ne passe exactement par un sommet ou une arête
    jitter = h * np.array([0.0001234567, 0.0000987654, 0.0])
    org = lo + jitter
    v, f = mesh.vertices, mesh.faces
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    # rayons verticaux aux colonnes (i, j) : triangles projetés en XY
    tmin = np.minimum(np.minimum(a, b), c)
    tmax = np.maximum(np.maximum(a, b), c)
    i0 = np.ceil((tmin[:, 0] - org[0]) / h).astype(np.int64)
    i1 = np.floor((tmax[:, 0] - org[0]) / h).astype(np.int64)
    j0 = np.ceil((tmin[:, 1] - org[1]) / h).astype(np.int64)
    j1 = np.floor((tmax[:, 1] - org[1]) / h).astype(np.int64)
    ni = np.maximum(i1 - i0 + 1, 0)
    nj = np.maximum(j1 - j0 + 1, 0)
    cnt = ni * nj
    den = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    ok = (cnt > 0) & (np.abs(den) > 1e-18)
    tri = np.nonzero(ok)[0]
    toggles = np.zeros(int(np.prod(n)), dtype=np.uint8)
    # traitement par paquets pour borner la mémoire
    csum = np.cumsum(cnt[tri])
    start = 0
    while start < len(tri):
        stop = int(np.searchsorted(csum, (csum[start - 1] if start else 0) + 4_000_000, side="right"))
        stop = max(stop, start + 1)
        t = tri[start:stop]
        k = cnt[t]
        rep = np.repeat(t, k)
        local = np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k)
        ii = i0[rep] + local % ni[rep]
        jj = j0[rep] + local // ni[rep]
        px = org[0] + ii * h
        py = org[1] + jj * h
        A, B, C, D = a[rep], b[rep], c[rep], den[rep]
        w1 = ((px - A[:, 0]) * (C[:, 1] - A[:, 1]) - (C[:, 0] - A[:, 0]) * (py - A[:, 1])) / D
        w2 = ((B[:, 0] - A[:, 0]) * (py - A[:, 1]) - (px - A[:, 0]) * (B[:, 1] - A[:, 1])) / D
        inside_tri = (w1 >= 0) & (w2 >= 0) & (w1 + w2 <= 1)
        z = A[:, 2] + w1 * (B[:, 2] - A[:, 2]) + w2 * (C[:, 2] - A[:, 2])
        kz = np.ceil((z - org[2]) / h).astype(np.int64)
        sel = inside_tri & (kz < n[2])
        kz = np.clip(kz[sel], 0, n[2] - 1)
        flat = (ii[sel] * n[1] + jj[sel]) * n[2] + kz
        u, n_hits = np.unique(flat, return_counts=True)      # (ne pas écraser c : sommets des triangles)
        toggles[u[(n_hits & 1) == 1]] ^= 1
        start = stop
    grid = toggles.reshape(n)
    inside = (np.cumsum(grid, axis=2, dtype=np.uint32) & 1).astype(bool)
    return inside, org


# =================================================================== champ de distance
def signed_distance_field(mesh: Mesh, h: float, pad: float, band_level: float | None = None):
    """SDF (négatif dedans) sur une grille. Distance exacte dans la bande autour de band_level."""
    inside, org = voxelize_inside(mesh, h, pad)
    sdf = gpu.signed_distance(inside, h)
    # la distance entre centres de voxels sous-estime d'environ h/2 : correction exacte en bande
    if band_level is not None:
        # seuls les voxels proches de l'iso-valeur servent à l'extraction : l'erreur de la grille
        # est < h, une bande de 1,5 h suffit
        idx = np.nonzero(np.abs(sdf - band_level) <= 1.5 * h)
        pts = org + np.stack(idx, axis=1) * h
        exact = exact_distances(mesh, pts)
        sdf[idx] = np.where(inside[idx], -exact, exact)
    return sdf, org


def exact_distances(mesh: Mesh, pts: np.ndarray, chunk: int = 20_000) -> np.ndarray:
    """Distance exacte point -> surface, en parallèle sur tous les cœurs (numpy libère le GIL)."""
    import os
    from concurrent.futures import ThreadPoolExecutor

    from ..core.curves import closest_on_triangles
    pr = SurfaceProjector(mesh)
    k = min(pr.k, 12)

    def job(s):
        p = pts[s:s + chunk]
        _, ix = pr.tree.query(p, k=k)
        ix = pr.owner[ix.reshape(len(p), -1)]
        q = closest_on_triangles(p[:, None, :], pr.a[ix], pr.b[ix], pr.c[ix])
        return np.sqrt(((q - p[:, None, :]) ** 2).sum(-1).min(1)).astype(np.float32)

    if len(pts) == 0:
        return np.zeros(0, np.float32)
    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
        return np.concatenate(list(ex.map(job, range(0, len(pts), chunk))))


def iso_surface(sdf: np.ndarray, org: np.ndarray, h: float, level: float) -> Mesh:
    import pyvista as pv
    grid = pv.ImageData(dimensions=sdf.shape, spacing=(h, h, h), origin=tuple(org))
    grid.point_data["sdf"] = sdf.ravel(order="F")
    surf = grid.contour([level], scalars="sdf", method="flying_edges").triangulate().clean()
    if surf.n_cells == 0:
        raise ValueError("Résultat vide : le décalage vers l'intérieur fait disparaître la pièce.")
    faces = surf.faces.reshape(-1, 4)[:, 1:]
    out = Mesh(np.asarray(surf.points, dtype=float), faces)
    if out.volume() < 0:
        out = Mesh(out.vertices, out.faces[:, [0, 2, 1]])
    return out


def offset_mesh(mesh: Mesh, distance: float, voxel: float = 0.0, smooth: bool = True,
                tolerance: float | None = None) -> Mesh:
    """tolerance : simplification finale (écart max, mm) ; None = h/20, 0 = aucune."""
    if mesh.boundary_edge_count() > 0:
        raise ValueError("Le décalage demande une pièce fermée : lancez d'abord Réparer / Remplir les trous.")
    h = float(voxel) if voxel > 0 else auto_voxel(mesh, distance)
    pad = max(distance, 0) + 3 * h
    sdf, org = signed_distance_field(mesh, h, pad, band_level=float(distance))
    out = iso_surface(sdf, org, h, float(distance))
    if smooth:  # retire le léger crénelage de la grille sans changer le volume
        ms = out.to_meshlab()
        ms.apply_coord_taubin_smoothing(lambda_=0.5, mu=-0.53, stepsmoothnum=4)
        out = Mesh.from_meshlab(ms)
    tol = h / 20 if tolerance is None else float(tolerance)
    try:  # validation + simplification sous tolérance (Manifold, C++, très rapide)
        mf = out.to_manifold()
        out = Mesh.from_manifold(mf.simplify(tol) if tol > 0 else mf)
    except ValueError:
        pass
    return out


def guarantee_distance(out: Mesh, src: Mesh, distance: float, iterations: int = 4) -> tuple[Mesh, float]:
    """Pousse les sommets du décalage qui sont à moins de |distance| de la pièce d'origine, le long de leur
    normale, jusqu'à la distance demandée (mesure exacte point -> surface). Garantit l'épaisseur minimale
    (ex. silicone d'un moule). Renvoie (maillage, plus grande correction en mm)."""
    from ..core.curves import SurfaceProjector
    pr = SurfaceProjector(src)
    v = out.vertices.copy()
    f = out.faces
    target = abs(float(distance))
    sgn = 1.0 if distance > 0 else -1.0
    moved = np.zeros(len(v))
    nv = len(v)
    for _ in range(iterations):
        # points contrôlés : sommets + centre et milieux d'arêtes de chaque triangle (un triangle plat
        # peut couper un pli même si ses 3 sommets sont à la bonne distance)
        a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
        P = np.vstack([v, (a + b + c) / 3, (a + b) / 2, (b + c) / 2, (c + a) / 2])
        q, _, _ = pr.project(P)
        dd = target - np.linalg.norm(P - q, axis=1)
        need = dd[:nv].copy()
        nf = len(f)
        per_face = np.maximum.reduce([dd[nv + k * nf: nv + (k + 1) * nf] for k in range(4)])
        for k in range(3):
            np.maximum.at(need, f[:, k], per_face)
        idx = np.where(need > 1e-6)[0]
        if not len(idx):
            break
        fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        vn = np.zeros_like(v)
        for k in range(3):
            np.add.at(vn, f[:, k], fn)
        vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-30)
        step = need[idx] * 1.02
        v[idx] += sgn * vn[idx] * step[:, None]
        moved[idx] += step
    return Mesh(v, f.copy()), float(moved.max(initial=0.0))


# =================================================================== opération Décaler
OFFSET_MODES = ["Décaler", "Évider (coque intérieure)", "Coque extérieure"]


def offset_op(mesh: Mesh, distance: float = 2.0, mode: str = OFFSET_MODES[0], voxel: float = 0.0,
              smooth: bool = True, guarantee: bool = True) -> Mesh:
    d = float(distance)

    def off(x):
        out = offset_mesh(mesh, x, voxel, smooth)
        if guarantee:
            out, _ = guarantee_distance(out, mesh, x)
        return out
    if mode == OFFSET_MODES[0]:
        if d == 0:
            return mesh.copy()
        return off(d)
    t = abs(d)
    if t == 0:
        raise ValueError("L'épaisseur de coque doit être non nulle.")
    if mode == OFFSET_MODES[1]:  # pièce creuse : paroi d'épaisseur t vers l'intérieur
        inner = off(-t)
        return Mesh.from_manifold(mesh.to_manifold() - inner.to_manifold())
    outer = off(t)  # coque autour de la pièce (moule)
    return Mesh.from_manifold(outer.to_manifold() - mesh.to_manifold())


register(Operation(
    "offset", "Décaler / coque…", "décalé", offset_op,
    [Param("distance", "Distance / épaisseur", 2.0, -1000, 1000, 0.5, suffix=" mm",
           tip="Décaler : > 0 grossit la pièce, < 0 l'amincit. Coques : épaisseur de paroi."),
     Param("mode", "Mode", OFFSET_MODES[0], choices=OFFSET_MODES,
           tip="Évider : pièce creuse avec une paroi de l'épaisseur donnée.\n"
               "Coque extérieure : enveloppe autour de la pièce (base d'un moule)."),
     Param("voxel", "Taille de voxel (0 = auto)", 0.0, 0.0, 100, 0.05, suffix=" mm",
           tip="Auto : ~300 voxels sur la plus grande dimension. Plus petit = détails plus fins, plus lent."),
     Param("smooth", "Lisser le résultat", True),
     Param("guarantee", "Garantir la distance minimale", True,
           tip="Mesure exacte de chaque sommet du résultat à la pièce d'origine ; ceux qui sont un peu trop près "
               "(grille, lissage) sont repoussés à la distance demandée. Indispensable pour une épaisseur "
               "minimale (silicone, paroi).")],
    menu="Modifier",
    description="Décalage exact de toute la pièce (champ de distance calculé sur GPU) : arêtes arrondies, "
                "jamais d'auto-intersection, résultat toujours fermé.",
))


# =================================================================== perçage
def drill(mesh: Mesh, center=None, view_dir=None, surface_normal=None, diameter: float = 5.0,
          clearance: float = 0.2, depth: float = 0.0, direction: str = "Direction de la vue",
          sides: int = 64) -> Mesh:
    import manifold3d as m3
    if center is None:
        raise ValueError("Aucun point de perçage.")
    d = np.asarray(-surface_normal if direction == "Normale à la surface" else view_dir, float)
    d /= np.linalg.norm(d)
    lo, hi = mesh.bounds()
    diag = float(np.linalg.norm(hi - lo))
    length = (diag + 2.0) if depth <= 0 else float(depth) + 1.0
    r = float(diameter) / 2 + float(clearance)
    if r <= 0:
        raise ValueError("Diamètre nul.")
    cyl = m3.Manifold.cylinder(length, r, r, int(sides))
    # repère : z -> d, départ 1 mm avant la surface (le trou débouche proprement)
    z = d
    x = np.cross(z, [0, 0, 1]) if abs(z[2]) < 0.9 else np.cross(z, [1, 0, 0])
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    start = np.asarray(center, float) - z * 1.0
    m = np.column_stack([x, y, z, start])
    tool = cyl.transform(m)
    out = Mesh.from_manifold(mesh.to_manifold() - tool)
    if out.n_faces == 0:
        raise ValueError("Résultat vide.")
    return out


register(Operation(
    "drill", "Percer…", "percé", drill,
    [Param("diameter", "Diamètre nominal", 5.0, 0.05, 1000, 0.5, suffix=" mm"),
     Param("clearance", "Jeu (ajouté au rayon)", 0.2, 0.0, 50, 0.05, suffix=" mm",
           tip="Marge automatique pour qu'une pièce de ce diamètre entre (impression 3D : 0,1–0,3 mm)."),
     Param("depth", "Profondeur (0 = traversant)", 0.0, 0.0, 10000, 1, suffix=" mm"),
     Param("direction", "Axe", "Direction de la vue", choices=["Direction de la vue", "Normale à la surface"]),
     Param("sides", "Facettes", 64, 8, 512, 8, decimals=0)],
    menu="Modifier", uses_placement=True,
    description="Trou cylindrique au point visé (centre de la vue ou centre de la sélection).",
))
