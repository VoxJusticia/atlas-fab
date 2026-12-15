"""Rectification par zones (orthoprothèse : moulage d'un membre, d'un tronc…), comme dans les logiciels de
CFAO d’orthoprothèse : on désigne des zones et, pour chacune, une valeur

  - en %  : la zone grossit / rétrécit RADIALEMENT autour de l'axe principal de la pièce (axe du membre) :
            +3 % = périmètre local augmenté de 3 % ;
  - en mm : la surface de la zone est poussée le long de sa normale (+ = vers l'extérieur).

Le passage entre la zone et le reste est adouci sur une largeur de transition (poids 1 dans la zone,
décroissance douce jusqu'à 0 à « transition » mm du bord). Les zones se cumulent."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.spatial import cKDTree

from .cancel import checkpoint
from .mesh import Mesh


@dataclass
class Zone:
    name: str
    faces: np.ndarray                 # masque booléen des faces de la zone
    value: float = 3.0
    unit: str = "%"                   # "%" ou "mm"
    blend: float = 10.0               # largeur de transition (mm)
    enabled: bool = True
    extra: dict = field(default_factory=dict)


def main_axis(mesh: Mesh) -> tuple[np.ndarray, np.ndarray]:
    """(point, direction) de l'axe principal : plus grande inertie des sommets (axe d'un membre)."""
    v = mesh.vertices
    c = v.mean(0)
    _, _, vt = np.linalg.svd(v - c, full_matrices=False)
    a = vt[0]
    return c, a / np.linalg.norm(a)


def vertex_normals(mesh: Mesh) -> np.ndarray:
    v, f = mesh.vertices, mesh.faces
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    vn = np.zeros_like(v)
    for k in range(3):
        np.add.at(vn, f[:, k], fn)
    return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-30)


def zone_weights(mesh: Mesh, faces: np.ndarray, blend: float) -> np.ndarray:
    """Poids par sommet : 1 dans la zone, transition douce (smoothstep) sur `blend` mm autour."""
    v = mesh.vertices
    inside = np.zeros(len(v), bool)
    inside[np.unique(mesh.faces[faces].reshape(-1))] = True
    w = inside.astype(float)
    if blend <= 0 or not inside.any():
        return w
    out = np.flatnonzero(~inside)
    if len(out) == 0:
        return w
    d, _ = cKDTree(v[inside]).query(v[out], distance_upper_bound=blend)
    t = np.clip(1 - d / blend, 0, 1)
    t[~np.isfinite(d)] = 0
    w[out] = t * t * (3 - 2 * t)
    return w


def rectify(mesh: Mesh, zones, axis=None) -> Mesh:
    """Applique les zones (liste de Zone ou de dict) ; renvoie le maillage modifié (mêmes faces)."""
    v = mesh.vertices.astype(float).copy()
    c, a = axis if axis is not None else main_axis(mesh)
    a = np.asarray(a, float) / np.linalg.norm(a)
    rel = mesh.vertices - c
    radial = rel - np.outer(rel @ a, a)               # du point de l'axe au sommet, perpendiculaire à l'axe
    vn = vertex_normals(mesh)
    for z in zones:
        z = z if isinstance(z, Zone) else Zone(**z)
        if not z.enabled or not np.any(z.faces):
            continue
        checkpoint()
        w = zone_weights(mesh, np.asarray(z.faces, bool), float(z.blend))
        if z.unit == "%":
            v += (w * float(z.value) / 100.0)[:, None] * radial
        else:
            v += (w * float(z.value))[:, None] * vn
    return Mesh(v, mesh.faces.copy())


def zone_from_curve(mesh: Mesh, curve) -> np.ndarray:
    """Faces du maillage (non découpé) à l'intérieur d'une courbe fermée : la zone est calculée sur une copie
    découpée exactement le long de la courbe, puis reportée face par face (centres les plus proches)."""
    from ..ops.curve_ops import select_zone
    res = select_zone(mesh, curve)
    cut = res.meshes[0] if hasattr(res, "meshes") else res
    sel = getattr(res, "selection", None)
    if sel is None or not np.any(sel):
        raise ValueError("la courbe ne délimite pas de zone fermée sur la pièce")
    cc = cut.vertices[cut.faces].mean(1)
    oc = mesh.vertices[mesh.faces].mean(1)
    _, idx = cKDTree(cc).query(oc)
    return np.asarray(sel, bool)[idx]
