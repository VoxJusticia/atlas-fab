"""Échelle par paliers : réduction (ou agrandissement) progressive des sections le long d'un axe.

Exemple : -3 % tous les 40 mm en partant du bas. Chaque section perpendiculaire à l'axe est mise à
l'échelle autour de l'axe central de la pièce ; la longueur le long de l'axe n'est pas modifiée.
Mode « Paliers » : niveaux constants reliés par une transition douce (pas de marche ni de
déchirure) ; mode « Progressif » : variation continue.
"""
from __future__ import annotations

import numpy as np

from ..core.mesh import Mesh
from .base import Operation, Param, register

STEP_MODES = ["Paliers (transition douce)", "Progressif (continu)"]
STARTS = ["Depuis le min de l'axe (bas)", "Depuis le max de l'axe (haut)"]


def _smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def scale_levels(t: np.ndarray, band: float, mode: str, transition: float) -> np.ndarray:
    """Nombre de paliers franchis (réel) à la distance t du départ."""
    if mode == STEP_MODES[1]:
        return t / band
    tr = min(max(transition, 1e-6), band)
    k = np.floor(t / band)
    r = t - k * band
    return k + _smoothstep((r - (band - tr)) / tr)


def graded_scale(mesh: Mesh, axis: str = "Z", percent: float = -3.0, band: float = 40.0,
                 start: str = STARTS[0], mode: str = STEP_MODES[0], transition: float = 5.0,
                 refine: bool = True) -> Mesh:
    if band <= 0:
        raise ValueError("La longueur d'un palier doit être positive.")
    a = "XYZ".index(axis[0])
    lo, hi = mesh.bounds()
    work = mesh
    if refine:  # assez de sommets le long de l'axe pour suivre les transitions (et seulement là)
        from .marking import _refine
        diag = float(np.linalg.norm(hi - lo))
        target = max((transition if mode == STEP_MODES[0] else band) / 2, diag / 300)
        z = mesh.vertices[mesh.faces][:, :, a]
        zmin, zmax = z.min(1), z.max(1)
        if mode == STEP_MODES[0]:   # faces qui touchent une zone de transition
            zone = np.zeros(mesh.n_faces, bool)
            n_bands = int(np.ceil((hi[a] - lo[a]) / band)) + 1
            for k in range(1, n_bands + 1):
                e = k * band
                t0, t1 = (lo[a] + e - transition, lo[a] + e) if start == STARTS[0] else (hi[a] - e, hi[a] - e + transition)
                zone |= (zmax >= t0) & (zmin <= t1)
        else:
            zone = np.ones(mesh.n_faces, bool)
        zone &= (zmax - zmin) > target
        if zone.any():
            work, _ = _refine(mesh, zone, target)
    v = work.vertices.copy()
    t = (v[:, a] - lo[a]) if start == STARTS[0] else (hi[a] - v[:, a])
    k = scale_levels(t, float(band), mode, float(transition))
    factor = (1.0 + float(percent) / 100.0) ** k
    c = (lo + hi) / 2
    for j in range(3):
        if j != a:
            v[:, j] = c[j] + (v[:, j] - c[j]) * factor
    return Mesh(v, work.faces)


register(Operation(
    "graded_scale", "Échelle par paliers…", "échelle par paliers", graded_scale,
    [Param("axis", "Le long de l'axe", "Z", choices=["X", "Y", "Z"]),
     Param("percent", "Variation par palier", -3.0, -50, 50, 0.5, suffix=" %",
           tip="Négatif = réduction (ex. −2 à −5 %), positif = agrandissement. Les paliers se cumulent."),
     Param("band", "Longueur d'un palier", 40.0, 0.1, 10000, 5, suffix=" mm", tip="Ex. 30 à 50 mm"),
     Param("start", "Départ", STARTS[0], choices=STARTS),
     Param("mode", "Mode", STEP_MODES[0], choices=STEP_MODES),
     Param("transition", "Longueur de transition", 5.0, 0.1, 1000, 1, suffix=" mm",
           tip="Paliers : zone où l'on passe en douceur d'un niveau au suivant."),
     Param("refine", "Raffiner si nécessaire", True,
           tip="Ajoute des triangles le long de l'axe pour que les transitions soient bien suivies.")],
    menu="Modifier",
    description="Réduit les sections perpendiculaires à l'axe palier par palier, autour de l'axe central de la "
                "pièce. La longueur le long de l'axe est conservée.",
))
