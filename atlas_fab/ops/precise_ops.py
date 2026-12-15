"""Opérations chiffrées (sans viser à l'écran) : couper par un plan, transformer précisément."""
from __future__ import annotations

import numpy as np

from ..core.mesh import Mesh
from .base import Operation, OpResult, Param, register

PLANES = ["X", "Y", "Z", "Normale personnalisée"]
KEEP = ["Côté + (au-dessus / devant)", "Côté −", "Les deux (2 objets)"]


def _normal(plane, nx, ny, nz):
    if plane in ("X", "Y", "Z"):
        n = np.zeros(3)
        n["XYZ".index(plane)] = 1.0
        return n
    n = np.array([nx, ny, nz], float)
    if np.linalg.norm(n) < 1e-12:
        raise ValueError("Normale nulle.")
    return n / np.linalg.norm(n)


def plane_cut(mesh: Mesh, plane: str = "Z", value: float = 0.0, nx: float = 0.0, ny: float = 0.0, nz: float = 1.0,
              keep: str = KEEP[0]):
    """Coupe exacte par le plan n·x = value ; les faces de coupe sont bouchées (solide fermé)."""
    n = _normal(plane, nx, ny, nz)
    mf = mesh.to_manifold()
    out, names = [], []
    if keep in (KEEP[0], KEEP[2]):
        a = mf.trim_by_plane(list(n), float(value))
        if not a.is_empty():
            out.append(Mesh.from_manifold(a))
            names.append("côté +")
    if keep in (KEEP[1], KEEP[2]):
        b = mf.trim_by_plane(list(-n), -float(value))
        if not b.is_empty():
            out.append(Mesh.from_manifold(b))
            names.append("côté −")
    if not out:
        raise ValueError("Le plan ne coupe pas la pièce de ce côté (rien à garder).")
    if len(out) == 1:
        return out[0]
    return OpResult(out, names)


def plane_guide(mesh: Mesh, params: dict):
    """Le plan n·x = position, carré translucide centré sur la pièce (avec son contour et sa normale)."""
    import pyvista as pv
    try:
        n = _normal(params.get("plane", "Z"), params.get("nx", 0.0), params.get("ny", 0.0), params.get("nz", 1.0))
    except ValueError:
        return []
    lo, hi = mesh.bounds()
    c = (lo + hi) / 2
    size = float(np.linalg.norm(hi - lo)) * 1.15 + 1.0
    v = float(params.get("value", 0.0))
    center = c + (v - c @ n) * n
    pl = pv.Plane(center=center, direction=n, i_size=size, j_size=size)
    edge = pl.extract_feature_edges(boundary_edges=True, feature_edges=False, manifold_edges=False)
    arrow = pv.Arrow(start=center, direction=n, scale=size * 0.12)
    return [(pl, dict(color="#ff9a3c", opacity=0.28, lighting=False)),
            (edge, dict(color="#ff9a3c", line_width=3)), (arrow, dict(color="#ff9a3c", opacity=0.9))]


register(Operation(
    "plane_cut", "Couper par un plan…", "coupe", plane_cut,
    [Param("plane", "Plan perpendiculaire à", "Z", choices=PLANES),
     Param("value", "Position du plan", 0.0, -100000, 100000, 0.1, decimals=4, suffix=" mm",
           tip="Plan d'équation n·x = position (ex. plan Z : z = position)."),
     Param("nx", "Normale X (personnalisée)", 0.0, -1, 1, 0.01, decimals=6),
     Param("ny", "Normale Y (personnalisée)", 0.0, -1, 1, 0.01, decimals=6),
     Param("nz", "Normale Z (personnalisée)", 1.0, -1, 1, 0.01, decimals=6),
     Param("keep", "Garder", KEEP[0], choices=KEEP)],
    menu="Modifier",
    description="Coupe exacte (Manifold) à une position tapée : la face de coupe est bouchée, la pièce reste "
                "fermée. « Les deux » sépare la pièce en deux objets (ex. deux demi-moules). Le plan est montré en "
                "orange dans la vue, la flèche indique le côté +.",
    guide=plane_guide,
))


# ================================================================ transformer précisément
REF = ["Aucun recentrage", "Centre de la boîte englobante → origine",
       "Centre de la section à la hauteur Z → origine (X, Y)", "Bas de la pièce → Z = 0"]
PIVOT = ["Origine (0, 0, 0)", "Centre de la boîte englobante", "Point (px, py, pz)"]


def section_centroid(mesh: Mesh, z: float) -> np.ndarray:
    """Centre de surface (x, y) de la section de la pièce par le plan z = cte."""
    cs = mesh.to_manifold().slice(float(z))
    A = cx = cy = 0.0
    for p in cs.to_polygons():
        p = np.asarray(p, float)
        q = np.roll(p, -1, axis=0)
        c = p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]
        A += c.sum() / 2
        cx += ((p[:, 0] + q[:, 0]) * c).sum() / 6
        cy += ((p[:, 1] + q[:, 1]) * c).sum() / 6
    if abs(A) < 1e-12:
        raise ValueError(f"Pas de section à z = {z:g}.")
    return np.array([cx / A, cy / A])


def transform_precise(mesh: Mesh, ref: str = REF[0], ref_z: float = 0.0,
                      rx: float = 0.0, ry: float = 0.0, rz: float = 0.0, pivot: str = PIVOT[0],
                      px: float = 0.0, py: float = 0.0, pz: float = 0.0,
                      dx: float = 0.0, dy: float = 0.0, dz: float = 0.0) -> Mesh:
    """Ordre : 1) recentrage, 2) rotations X puis Y puis Z autour du pivot, 3) translation."""
    v = mesh.vertices.copy()
    if ref == REF[1]:
        v -= (v.min(0) + v.max(0)) / 2
    elif ref == REF[2]:
        c = section_centroid(Mesh(v, mesh.faces), ref_z)
        v[:, :2] -= c
    elif ref == REF[3]:
        v[:, 2] -= v[:, 2].min()
    if pivot == PIVOT[1]:
        o = (v.min(0) + v.max(0)) / 2
    elif pivot == PIVOT[2]:
        o = np.array([px, py, pz], float)
    else:
        o = np.zeros(3)
    R = np.eye(3)
    from ..viewer.transform_tool import rotation_matrix
    for ax, a in (((1, 0, 0), rx), ((0, 1, 0), ry), ((0, 0, 1), rz)):
        if a:
            R = rotation_matrix(np.array(ax, float), float(a)) @ R
    v = (v - o) @ R.T + o
    v += [dx, dy, dz]
    return Mesh(v, mesh.faces.copy())


register(Operation(
    "transform_precise", "Transformer précisément…", "placé", transform_precise,
    [Param("ref", "Recentrage", REF[0], choices=REF),
     Param("ref_z", "Hauteur Z de la section", 0.0, -100000, 100000, 0.1, decimals=4, suffix=" mm"),
     Param("rx", "Rotation autour de X", 0.0, -360, 360, 0.1, decimals=4, suffix=" °"),
     Param("ry", "Rotation autour de Y", 0.0, -360, 360, 0.1, decimals=4, suffix=" °"),
     Param("rz", "Rotation autour de Z", 0.0, -360, 360, 0.1, decimals=4, suffix=" °"),
     Param("pivot", "Centre des rotations", PIVOT[0], choices=PIVOT),
     Param("px", "Pivot X", 0.0, -100000, 100000, 0.1, decimals=4, suffix=" mm"),
     Param("py", "Pivot Y", 0.0, -100000, 100000, 0.1, decimals=4, suffix=" mm"),
     Param("pz", "Pivot Z", 0.0, -100000, 100000, 0.1, decimals=4, suffix=" mm"),
     Param("dx", "Translation X", 0.0, -100000, 100000, 0.1, decimals=4, suffix=" mm"),
     Param("dy", "Translation Y", 0.0, -100000, 100000, 0.1, decimals=4, suffix=" mm"),
     Param("dz", "Translation Z", 0.0, -100000, 100000, 0.1, decimals=4, suffix=" mm")],
    menu="Modifier",
    description="Valeurs tapées, appliquées dans l'ordre : recentrage, rotations X → Y → Z autour du centre "
                "choisi, translation. Le résultat est exact (pas de glisser à la souris).",
))


# ================================================================ prolonger jusqu'à un plan
def extend_to_plane(mesh: Mesh, plane: str = "X", value: float = 0.0) -> Mesh:
    """Chaque morceau de la pièce est prolongé en ligne droite (perpendiculairement au plan) jusqu'au plan :
    enveloppe convexe du morceau et de sa projection sur le plan. Exact pour les morceaux convexes
    (boîtes, cylindres…), ex. poche de démoulage d'un ergot prolongée jusqu'au plan de joint."""
    import manifold3d as m3
    ax = "XYZ".index(plane)
    parts = mesh.to_manifold().decompose()
    out = None
    for p in parts:
        sub = Mesh.from_manifold(p)
        proj = sub.vertices.copy()
        proj[:, ax] = float(value)
        h = m3.Manifold.hull_points(np.vstack([sub.vertices, proj]))
        out = h if out is None else out + h
    if out is None or out.is_empty():
        raise ValueError("Pièce vide.")
    return Mesh.from_manifold(out)


register(Operation(
    "extend_to_plane", "Prolonger jusqu'à un plan…", "prolongé", extend_to_plane,
    [Param("plane", "Plan perpendiculaire à", "X", choices=["X", "Y", "Z"]),
     Param("value", "Position du plan", 0.0, -100000, 100000, 0.1, decimals=4, suffix=" mm")],
    menu="Modifier",
    description="Chaque morceau (convexe) est étiré en ligne droite jusqu'au plan tapé : poches de démoulage, "
                "nervures jusqu'à une paroi… Les morceaux non convexes sont remplacés par leur enveloppe.",
))
