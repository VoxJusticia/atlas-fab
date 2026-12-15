"""Gros maillages (scans de plusieurs millions de triangles) : simplification proposée à l'import.

1. sans dépasser un écart maximal (pièce fermée : simplification de Manifold, garantie sur l'écart ;
   surface ouverte : décimation quadrique de MeshLab par paliers, l'écart mesuré à chaque palier) ;
2. puis, si besoin, jusqu'au nombre de triangles visé (décimation quadrique, bords préservés).
L'écart réel est mesuré à la fin (échantillon des sommets d'origine projetés sur le résultat)."""
from __future__ import annotations

import numpy as np

from .cancel import checkpoint
from .mesh import Mesh


def deviation(original: Mesh, simplified: Mesh, samples: int = 60_000) -> float:
    """Écart maximal (mm) des sommets d'origine (échantillon) à la surface simplifiée."""
    from .compare import _signed
    v = original.vertices
    if len(v) > samples:
        v = v[np.random.default_rng(0).choice(len(v), samples, replace=False)]
    return float(np.abs(_signed(v, simplified)).max(initial=0.0))


def _quadric(mesh: Mesh, target: int) -> Mesh:
    ms = mesh.to_meshlab()
    ms.meshing_decimation_quadric_edge_collapse(
        targetfacenum=int(target), qualitythr=0.5, preservenormal=True, preservetopology=True,
        preserveboundary=True, boundaryweight=2.0, optimalplacement=True, planarquadric=True, autoclean=True)
    return Mesh.from_meshlab(ms)


def reduce(mesh: Mesh, target: int, tol: float) -> tuple[Mesh, dict]:
    n0 = mesh.n_faces
    out = mesh
    method = ""
    closed = mesh.boundary_edge_count() == 0
    if closed:
        try:
            mf = mesh.to_manifold()
            if mf.num_tri() > 0:
                out = Mesh.from_manifold(mf.as_original().simplify(float(tol)))
                method = "écart garanti"
        except Exception:  # noqa: BLE001 — maillage non manifold : décimation ci-dessous
            out = mesh
    checkpoint()
    if not method:
        # surface ouverte : paliers de décimation tant que l'écart mesuré reste sous la tolérance
        cur = mesh
        t = n0
        while t > target:
            t = max(int(t * 0.6), int(target))
            cand = _quadric(cur, t)
            checkpoint()
            if deviation(mesh, cand, 20_000) > tol:
                break
            cur = cand
        out = cur
        method = "écart mesuré par paliers"
    if out.n_faces > target:
        out = _quadric(out, target)
        method += ", puis réduit au nombre visé"
    checkpoint()
    dev = deviation(mesh, out)
    return out, dict(before=n0, after=out.n_faces, deviation=dev, method=method)
