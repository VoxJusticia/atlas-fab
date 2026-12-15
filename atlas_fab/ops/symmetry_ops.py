"""Symétrie : miroir de la pièce, ou pièce rendue symétrique (une moitié + son reflet, soudées)."""
from __future__ import annotations

import numpy as np

from ..core.mesh import Mesh
from .base import Operation, Param, register

SYM_MODES = ["Miroir", "Symétriser (garder le côté +)", "Symétriser (garder le côté −)", "Miroir + original (union)"]
PLANE_POS = ["Centre de l'objet", "Origine (0)", "Valeur"]


def mirror_matrix(axis: int, position: float) -> np.ndarray:
    m = np.eye(4)
    m[axis, axis] = -1.0
    m[axis, 3] = 2.0 * position
    return m


def symmetry(mesh: Mesh, plane: str = "X", where: str = PLANE_POS[0], value: float = 0.0,
             mode: str = SYM_MODES[0]) -> Mesh:
    axis = "XYZ".index(plane[0])
    if where == PLANE_POS[0]:
        pos = float(mesh.center()[axis])
    elif where == PLANE_POS[1]:
        pos = 0.0
    else:
        pos = float(value)
    mirrored = mesh.transformed(mirror_matrix(axis, pos))   # faces réorientées par transformed()
    if mode == SYM_MODES[0]:
        return mirrored
    import manifold3d as m3  # noqa: F401
    if mode == SYM_MODES[3]:
        return Mesh.from_manifold(mesh.to_manifold() + mirrored.to_manifold())
    n = [0.0, 0.0, 0.0]
    n[axis] = 1.0 if mode == SYM_MODES[1] else -1.0
    keep = mesh.to_manifold().trim_by_plane(n, pos * n[axis])   # garde le demi-espace n·x >= offset
    if keep.is_empty():
        raise ValueError("Rien de la pièce n'est de ce côté du plan.")
    half = Mesh.from_manifold(keep)
    other = half.transformed(mirror_matrix(axis, pos))
    return Mesh.from_manifold(half.to_manifold() + other.to_manifold())


register(Operation(
    "symmetry", "Symétrie…", "symétrie", symmetry,
    [Param("plane", "Plan perpendiculaire à", "X", choices=["X", "Y", "Z"]),
     Param("where", "Position du plan", PLANE_POS[0], choices=PLANE_POS),
     Param("value", "Valeur (si « Valeur »)", 0.0, -100000, 100000, 1, suffix=" mm"),
     Param("mode", "Mode", SYM_MODES[0], choices=SYM_MODES,
           tip="Miroir : reflet de la pièce.\nSymétriser : coupe au plan, garde un côté et le recopie en miroir "
               "(pièce parfaitement symétrique, soudée).\nMiroir + original : union des deux.")],
    menu="Modifier",
    description="Plan X / Y / Z passant par le centre de l'objet, l'origine ou une valeur. Cochez « nouvel "
                "objet » pour garder l'original (copie miroir).",
))
