"""Préparation à l'impression 3D : surplombs, orientation automatique, creusage avec trous de vidange.

Convention des trancheurs : une face a besoin de support si elle penche vers le bas de plus que l'angle de
surplomb mesuré depuis la verticale (45° par défaut) — un mur vertical passe, un plafond horizontal non.
Les faces posées sur le plateau n'en ont pas besoin."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .cancel import checkpoint
from .mesh import Mesh

BED_EPS = 0.05          # mm : faces à moins de cette hauteur = posées sur le plateau


def _areas_normals(m: Mesh):
    v, f = m.vertices, m.faces
    c = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    a = np.linalg.norm(c, axis=1)
    n = c / np.maximum(a, 1e-30)[:, None]
    return 0.5 * a, n


def overhang_codes(m: Mesh, angle: float = 45.0, up=(0, 0, 1)) -> np.ndarray:
    """Par triangle : 0 = sans support, 1 = surplomb limite (dans les 10° sous l'angle), 2 = à supporter,
    3 = posé sur le plateau."""
    up = np.asarray(up, float)
    _, n = _areas_normals(m)
    nz = n @ up
    h = m.vertices @ up
    h = h - h.min()
    hf = h[m.faces].max(axis=1)
    s = np.sin(np.radians(angle))
    s_lim = np.sin(np.radians(max(angle - 10.0, 0.0)))
    codes = np.zeros(len(n), np.int64)
    codes[-nz > s_lim] = 1
    codes[-nz > s] = 2
    codes[(hf < BED_EPS) & (nz < -0.98)] = 3
    return codes


@dataclass
class Orientation:
    down: np.ndarray            # direction de la pièce qui sera tournée vers le plateau
    support_area: float         # mm² de surface à supporter
    support_volume: float       # mm³ estimés (surface × hauteur au-dessus du plateau)
    contact: float              # mm² posés sur le plateau
    height: float               # mm
    footprint: tuple            # (x, y) mm après rotation
    score: float = 0.0

    def rotation(self) -> np.ndarray:
        return rotation_to(self.down, np.array([0.0, 0.0, -1.0]))


def rotation_to(a, b) -> np.ndarray:
    """Matrice de rotation qui envoie le vecteur unitaire a sur b."""
    a = np.asarray(a, float) / np.linalg.norm(a)
    b = np.asarray(b, float) / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(a @ b)
    if c < -0.999999:                       # opposés : demi-tour autour d'un axe perpendiculaire
        p = np.cross(a, [1, 0, 0]) if abs(a[0]) < 0.9 else np.cross(a, [0, 1, 0])
        p /= np.linalg.norm(p)
        return 2 * np.outer(p, p) - np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


def _candidates(m: Mesh, n_hull: int = 40) -> np.ndarray:
    dirs = [np.array(d, float) for d in
            [(0, 0, -1), (0, 0, 1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0)]]
    try:                                    # grandes faces planes de l'enveloppe convexe : bases stables
        from scipy.spatial import ConvexHull
        pts = m.vertices
        if len(pts) > 200_000:
            pts = pts[np.random.default_rng(0).choice(len(pts), 200_000, replace=False)]
        hull = ConvexHull(pts)
        eq = hull.equations[:, :3]
        tri = pts[hull.simplices]
        area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
        groups: list[list] = []
        for i in np.argsort(-area):
            for g in groups:
                if g[0] @ eq[i] > 0.999:
                    g[1] += area[i]
                    break
            else:
                groups.append([eq[i], area[i]])
            if len(groups) > 4 * n_hull:
                break
        groups.sort(key=lambda g: -g[1])
        dirs += [g[0] / np.linalg.norm(g[0]) for g in groups[:n_hull]]
    except Exception:  # noqa: BLE001 — enveloppe impossible (pièce plate…) : directions principales seules
        pass
    out = []
    for d in dirs:
        if all(d @ e < 0.999 for e in out):
            out.append(d)
    return np.array(out)


def orientations(m: Mesh, angle: float = 45.0, keep: int = 6) -> list[Orientation]:
    """Orientations candidates, la meilleure d'abord : le moins de support possible (volume), puis une
    pièce peu haute et bien posée."""
    area, n = _areas_normals(m)
    cen = m.vertices[m.faces].mean(axis=1)
    s = np.sin(np.radians(angle))
    total = float(area.sum())
    res = []
    for d in _candidates(m):
        checkpoint()
        up = -d
        nz = n @ up
        h_v = m.vertices @ up
        z0 = h_v.min()
        hc = cen @ up - z0
        hmax = m.vertices[m.faces] @ up
        on_bed = (hmax.max(axis=1) - z0 < BED_EPS) & (nz < -0.98)
        over = (-nz > s) & ~on_bed
        sup_a = float(area[over].sum())
        sup_v = float((area[over] * (-nz[over]) * hc[over]).sum())
        contact = float(area[on_bed].sum())
        height = float(h_v.max() - z0)
        R = rotation_to(d, [0, 0, -1])
        xy = m.vertices @ R.T
        fp = (float(np.ptp(xy[:, 0])), float(np.ptp(xy[:, 1])))
        score = sup_v + 0.02 * total * height - 0.05 * contact * height
        res.append(Orientation(d, sup_a, sup_v, contact, height, fp, score))
    res.sort(key=lambda o: o.score)
    return res[:keep]


def oriented(m: Mesh, o: Orientation) -> Mesh:
    """La pièce tournée, posée sur Z = 0, centrée en X / Y comme avant."""
    c = m.vertices.mean(axis=0)
    v = (m.vertices - c) @ o.rotation().T
    v[:, :2] += c[:2]
    v[:, 2] -= v[:, 2].min()
    return Mesh(v, m.faces.copy())


# =================================================================== creusage
def hollow_with_holes(mesh: Mesh, wall: float = 2.0, holes: int = 2, diameter: float = 3.0,
                      voxel: float = 0.0) -> Mesh:
    """Pièce creuse (paroi d'épaisseur `wall`) avec `holes` trous de vidange verticaux dans le fond, aux
    points les plus bas de la cavité (résine : la cavité se vide et l'air circule ; poudre : évacuation)."""
    import manifold3d as m3
    from ..ops.offset_ops import guarantee_distance, offset_mesh
    if wall <= 0:
        raise ValueError("Épaisseur de paroi nulle.")
    inner = offset_mesh(mesh, -float(wall), voxel, True)
    inner, _ = guarantee_distance(inner, mesh, -float(wall))
    if inner.n_faces == 0:
        raise ValueError("Pièce trop fine pour cette épaisseur de paroi : rien à creuser.")
    checkpoint()
    out = mesh.to_manifold() - inner.to_manifold()
    if holes > 0:
        r = float(diameter) / 2
        zmin_out = float(mesh.vertices[:, 2].min())
        iv = inner.vertices
        low = iv[iv[:, 2] < iv[:, 2].min() + max(wall, 0.15 * np.ptp(iv[:, 2]))]
        # points bas les plus éloignés les uns des autres (et du bord de la cavité : moyenne locale)
        pick = [low[np.argmin(low[:, 2])]]
        while len(pick) < holes and len(low) > len(pick):
            dmin = np.min([np.linalg.norm(low[:, :2] - p[:2], axis=1) for p in pick], axis=0)
            pick.append(low[int(np.argmax(dmin))])
        h_in = float(np.ptp(iv[:, 2]))
        for p in pick:     # du dessous du plateau jusqu'un peu dans la cavité, sans risquer d'en percer le haut
            length = (p[2] - zmin_out) + 1.0 + min(1.0 + 0.5 * wall, 0.4 * h_in)
            cyl = m3.Manifold.cylinder(length, r, r, 48).translate((float(p[0]), float(p[1]), zmin_out - 1.0))
            out = out - cyl
    res = Mesh.from_manifold(out)
    if res.n_faces == 0:
        raise ValueError("Résultat vide.")
    return res
