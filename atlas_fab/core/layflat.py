"""Mettre une pièce à plat : une face plane (la plus grande, cliquée ou sélectionnée) devient parallèle à un plan
du repère (XY, XZ, YZ) ou posée sur Z = 0."""
from __future__ import annotations

import numpy as np

from .mesh import Mesh

# cible -> (axe, sens imposé ou None = sens le plus proche : rotation la plus petite, pose sur Z = 0)
TARGETS = {
    "Posée sur Z = 0 (face en dessous)": (np.array([0, 0, -1.0]), True),
    "Parallèle à XY": (np.array([0, 0, 1.0]), False),
    "Parallèle à XZ": (np.array([0, 1.0, 0]), False),
    "Parallèle à YZ": (np.array([1.0, 0, 0]), False),
}


def _normals_areas(mesh: Mesh):
    v, f = mesh.vertices, mesh.faces
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    a = np.linalg.norm(n, axis=1)
    return n / np.maximum(a, 1e-30)[:, None], a / 2


def plane_of(mesh: Mesh, faces: np.ndarray) -> np.ndarray:
    """Normale (sortante) du plan moyen d'un groupe de faces, pondérée par l'aire."""
    n, a = _normals_areas(mesh)
    s = (n[faces] * a[faces, None]).sum(0)
    if np.linalg.norm(s) < 1e-12:
        raise ValueError("Ces faces ne forment pas une face plane (normales opposées).")
    return s / np.linalg.norm(s)


def largest_flat(mesh: Mesh, angle_deg: float = 2.0, tol: float | None = None):
    """(normale, faces, aire) de la plus grande face plane : faces de même normale (± angle) ET dans le même plan
    (± tol). Sur un moignon : la base coupée."""
    n, a = _normals_areas(mesh)
    c = mesh.vertices[mesh.faces].mean(1)
    if tol is None:
        tol = 1e-3 * float(np.linalg.norm(np.ptp(mesh.vertices, 0))) + 1e-6
    cosA = np.cos(np.radians(angle_deg))
    order = np.argsort(-a)[:200]                         # candidats : les plus grands triangles
    best = (None, None, 0.0)
    tried = np.zeros(len(n), bool)
    for i in order:
        if tried[i]:
            continue
        same = ((n @ n[i]) > cosA) & (np.abs((c - c[i]) @ n[i]) < tol)
        tried |= same
        area = float(a[same].sum())
        if area > best[2]:
            best = (plane_of(mesh, np.nonzero(same)[0]), same, area)
    if best[0] is None:
        raise ValueError("Aucune face plane trouvée.")
    return best


def flat_region(mesh: Mesh, face: int, angle_deg: float = 3.0) -> np.ndarray:
    """Faces de la zone plane qui contient `face` (voisines de proche en proche, normale à ± angle)."""
    from . import selection as sel
    n, _ = _normals_areas(mesh)
    reg = sel.smooth_region(mesh, n, int(face), angle_deg)
    return reg & ((n @ n[int(face)]) > np.cos(np.radians(3 * angle_deg)))   # pas de dérive sur une surface courbe


def rotation_to(nrm: np.ndarray, target: str) -> np.ndarray:
    """Rotation (3 × 3) la plus petite qui amène la normale sur l'axe cible."""
    axis, forced = TARGETS[target]
    t = axis if forced else (axis if nrm @ axis >= 0 else -axis)
    a = nrm / np.linalg.norm(nrm)
    v = np.cross(a, t)
    s, cth = np.linalg.norm(v), float(a @ t)
    if s < 1e-12:
        if cth > 0:
            return np.eye(3)
        p = np.cross(a, [1.0, 0, 0] if abs(a[0]) < 0.9 else [0, 1.0, 0])   # demi-tour autour d'un axe ⟂
        p /= np.linalg.norm(p)
        return 2 * np.outer(p, p) - np.eye(3)
    k = v / s
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    ang = np.arctan2(s, cth)
    return np.eye(3) + np.sin(ang) * K + (1 - np.cos(ang)) * K @ K
