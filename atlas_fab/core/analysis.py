"""Analyse : sections planes, interférences entre objets, jeu minimal, carte des distances."""
from __future__ import annotations

import numpy as np

from .mesh import Mesh

# rotations (sans miroir) qui amènent l'axe X / Y / Z sur Z : nouveau = P · ancien
_P = [np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], float),
      np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]], float),
      np.eye(3)]


def to_axis_z(mf, axis: int):
    """Manifold tourné pour que `axis` devienne Z (la coupe Manifold se fait toujours à z = cte)."""
    if axis == 2:
        return mf
    return mf.transform(np.column_stack([_P[axis], np.zeros(3)]))


def _perimeter(poly: np.ndarray) -> float:
    return float(np.linalg.norm(np.roll(poly, -1, axis=0) - poly, axis=1).sum())


def section(mf_axis, axis: int, pos: float) -> dict:
    """Coupe d'un Manifold déjà tourné (to_axis_z) à la position `pos` le long de `axis`.

    Renvoie area (mm²), perimeter, contours (liste de polylignes fermées en coordonnées monde),
    size (étendue 2D), cs (CrossSection pour les combinaisons booléennes).
    """
    cs = mf_axis.slice(float(pos))
    polys = [np.asarray(p, float) for p in cs.to_polygons()]
    pt = _P[axis].T
    contours = [np.column_stack([p, np.full(len(p), pos)]) @ pt.T for p in polys if len(p) >= 2]
    if polys:
        allp = np.vstack(polys)
        size = allp.max(0) - allp.min(0)
    else:
        size = np.zeros(2)
    return dict(area=float(cs.area()), perimeter=sum(_perimeter(p) for p in polys),
                n_contours=len(polys), contours=contours, size=size, cs=cs)


def sections_table(objects: list[tuple[str, Mesh]], axis: int, positions: np.ndarray,
                   overlap: bool = True) -> tuple[list[str], list[list]]:
    """Tableau d'analyse par sections. Colonnes : position, puis pour chaque objet aire / périmètre /
    largeur × hauteur, puis l'aire commune (interférence dans la section) si 2 objets."""
    mfs = [(name, to_axis_z(m.to_manifold(), axis)) for name, m in objects]
    head = ["Position (mm)"]
    for name, _ in mfs:
        head += [f"{name} : aire (mm²)", f"{name} : périmètre (mm)", f"{name} : étendue (mm)"]
    both = overlap and len(mfs) == 2
    if both:
        head.append("Aire commune (mm²)")
    rows = []
    for pos in positions:
        row = [float(pos)]
        css = []
        for _, mf in mfs:
            s = section(mf, axis, pos)
            css.append(s["cs"])
            row += [s["area"], s["perimeter"], f"{s['size'][0]:.2f} × {s['size'][1]:.2f}"]
        if both:
            row.append(float((css[0] ^ css[1]).area()))
        rows.append(row)
    return head, rows


# ================================================================= interférences
def interference(a: Mesh, b: Mesh, search: float = 50.0) -> dict:
    """Volume commun (et son maillage), ou jeu minimal entre les deux pièces s'il n'y a pas de contact."""
    ma, mb = a.to_manifold(), b.to_manifold()
    inter = ma ^ mb
    vol = float(inter.volume())
    out = dict(volume=vol, mesh=None, gap=None, gap_points=None)
    if vol > 1e-9:
        out["mesh"] = Mesh.from_manifold(inter)
        lo, hi = out["mesh"].bounds()
        out["bounds"] = (lo, hi)
        return out
    gap = float(ma.min_gap(mb, float(search)))
    out["gap"] = gap if gap < search else None
    # localisation du point le plus proche (échantillonnage des sommets de a, projection exacte sur b)
    from .align import _sample
    from .curves import SurfaceProjector
    rng = np.random.default_rng(0)
    best = None
    for src, dst in ((a, b), (b, a)):   # dans les deux sens : sommets + points répartis sur les faces
        pts = np.vstack([src.vertices[:100_000], _sample(src, 60_000, rng)[0]])
        q, _, _ = SurfaceProjector(dst).project(pts)
        d = np.linalg.norm(q - pts, axis=1)
        i = int(d.argmin())
        if best is None or d[i] < best[0]:
            best = (float(d[i]), (pts[i], q[i]) if src is a else (q[i], pts[i]))
    out["gap_points"] = best[1]
    if out["gap"] is None:
        out["gap"] = best[0]
    return out


def distance_map(a: Mesh, b: Mesh) -> np.ndarray:
    """Distance signée de chaque sommet de a à la surface de b (négatif = à l'intérieur de b)."""
    from .curves import SurfaceProjector
    pr = SurfaceProjector(b)
    out = np.empty(len(a.vertices))
    for s in range(0, len(a.vertices), 200_000):
        p = a.vertices[s:s + 200_000]
        q, _, n = pr.project(p)
        d = np.linalg.norm(p - q, axis=1)
        sign = np.sign(((p - q) * n).sum(1))
        sign[sign == 0] = 1
        out[s:s + 200_000] = d * sign
    return out
