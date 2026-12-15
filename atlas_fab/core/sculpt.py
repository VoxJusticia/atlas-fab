"""Pinceaux de sculpture (type Blender / ZBrush) appliqués par « touches » sur un maillage.

Chaque touche agit sur les sommets à moins de `radius` du point visé, avec un poids w(d) ∈ [0, 1]
(atténuation) multiplié par l'intensité :
  - Lisser  : rapproche chaque sommet de la moyenne de ses voisins (Laplacien) ;
  - Gonfler : pousse chaque sommet le long de SA normale ;
  - Tirer   : pousse la zone le long de la normale moyenne (bosse) ; Creuser = l'inverse ;
  - Aplatir : ramène la zone sur le plan moyen de la zone ;
  - Pincer  : resserre les sommets vers le centre de la touche (arêtes vives).
Ctrl inverse l'effet (Gonfler <-> dégonfler, Tirer <-> Creuser…).

Masque : les sommets masqués (peints avec le pinceau « Masque », affichés en gris) ne bougent pas.
Symétrie : chaque touche est répétée de l'autre côté d'un plan X, Y ou Z (voir `mirror`).
"""
from __future__ import annotations

import numpy as np
from scipy.sparse import coo_matrix, diags
from scipy.spatial import cKDTree

BRUSHES = ["Sélection", "Masque", "Lisser", "Gonfler", "Tirer", "Creuser", "Aplatir", "Pincer"]
SYMMETRY = ["Aucune", "X", "Y", "Z"]


def mirror(p, axis: int, center: float):
    """Point (ou direction si center est None) reflété par le plan axe = center."""
    q = np.array(p, float)
    q[..., axis] = (2 * center - q[..., axis]) if center is not None else -q[..., axis]
    return q


def mask_at(vertices, normals, point, radius, view_dir=None) -> np.ndarray:
    """Indices des sommets sous le pinceau (face avant seulement), pour peindre le masque."""
    d = np.linalg.norm(vertices - point, axis=1)
    hit = d <= radius
    if view_dir is not None:
        hit &= normals @ np.asarray(view_dir, float) < 0.2
    return np.flatnonzero(hit)
FALLOFFS = ["Douce", "Linéaire", "Constante", "Pointue"]


def falloff(t: np.ndarray, kind: str) -> np.ndarray:
    """t = d / rayon ∈ [0, 1] -> poids."""
    t = np.clip(t, 0, 1)
    u = 1 - t
    if kind == "Linéaire":
        return u
    if kind == "Constante":
        return np.ones_like(t)
    if kind == "Pointue":
        return u ** 3
    return 1 - t * t * (3 - 2 * t)          # smoothstep


class SculptStroke:
    """Un trait de pinceau : garde les sommets modifiés ; `faces` ne change pas."""

    def __init__(self, vertices: np.ndarray, faces: np.ndarray, mask: np.ndarray | None = None):
        self.v = np.array(vertices, float)
        self.free = None if mask is None or len(mask) != len(self.v) or not mask.any() else (~mask).astype(float)
        self.f = np.asarray(faces)
        n = len(self.v)
        f = self.f
        r = np.concatenate([f[:, 0], f[:, 1], f[:, 2], f[:, 1], f[:, 2], f[:, 0]])
        c = np.concatenate([f[:, 1], f[:, 2], f[:, 0], f[:, 0], f[:, 1], f[:, 2]])
        A = coo_matrix((np.ones(len(r)), (r, c)), shape=(n, n)).tocsr()
        A.data[:] = 1.0
        self.W = diags(1.0 / np.maximum(np.asarray(A.sum(1)).ravel(), 1)) @ A
        nf = len(f)
        self.VF = coo_matrix((np.ones(3 * nf), (f.ravel(), np.repeat(np.arange(nf), 3))), shape=(n, nf)).tocsr()
        self.tree = cKDTree(self.v)
        self.moved = 0.0
        e = self.v[f[:, 1]] - self.v[f[:, 0]]
        self.edge = float(np.median(np.linalg.norm(e, axis=1))) if len(f) else 1.0

    def normals(self, idx=None) -> np.ndarray:
        v, f = self.v, self.f
        fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        vn = np.zeros_like(v)
        for k in range(3):
            np.add.at(vn, f[:, k], fn)
        vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-30)
        return vn if idx is None else vn[idx]

    def dab(self, point, radius: float, strength: float, kind: str, fall: str = "Douce",
            invert: bool = False, view_dir=None) -> np.ndarray:
        """Applique une touche ; renvoie les indices des sommets touchés."""
        if self.moved > radius * 0.5:          # l'arbre suit la géométrie (les sommets bougent)
            self.tree = cKDTree(self.v)
            self.moved = 0.0
        idx = np.array(self.tree.query_ball_point(point, radius * 1.05), dtype=np.int64)
        if len(idx) == 0:
            return idx
        d = np.linalg.norm(self.v[idx] - point, axis=1)
        keep = d <= radius
        idx, d = idx[keep], d[keep]
        if len(idx) == 0:
            return idx
        vn = self.normals(idx)
        if view_dir is not None:               # pas l'arrière de la pièce
            front = vn @ np.asarray(view_dir, float) < 0.2
            idx, d, vn = idx[front], d[front], vn[front]
            if len(idx) == 0:
                return idx
        w = falloff(d / radius, fall) * float(strength)
        if self.free is not None:                # sommets masqués : immobiles
            w = w * self.free[idx]
        sign = -1.0 if invert else 1.0
        v = self.v
        step = radius * 0.12                    # déplacement max par touche (intensité 1)
        if kind == "Lisser":
            lap = self.W[idx] @ v - v[idx]
            delta = np.clip(w, 0, 1)[:, None] * lap
        elif kind == "Gonfler":
            delta = (sign * step * w)[:, None] * vn
        elif kind in ("Tirer", "Creuser"):
            n = vn.mean(0)
            n /= max(np.linalg.norm(n), 1e-30)
            s = sign * (1.0 if kind == "Tirer" else -1.0)
            delta = (s * step * w)[:, None] * n
        elif kind == "Aplatir":
            c = (v[idx] * w[:, None]).sum(0) / max(w.sum(), 1e-30)
            n = vn.mean(0)
            n /= max(np.linalg.norm(n), 1e-30)
            h = (v[idx] - c) @ n
            if invert:                          # inverse : accentue le relief
                h = -h
            delta = -np.clip(w, 0, 1)[:, None] * 0.5 * h[:, None] * n
        elif kind == "Pincer":
            to_c = point - v[idx]
            to_c -= (to_c @ vn.mean(0))[:, None] * vn.mean(0)[None, :] if len(idx) else 0
            delta = (sign * 0.25 * np.clip(w, 0, 1))[:, None] * to_c
        else:
            return idx
        delta = self._no_flip(idx, delta)
        v[idx] += delta
        self.moved += float(np.abs(delta).max(initial=0.0))
        return idx

    def _no_flip(self, idx: np.ndarray, delta: np.ndarray) -> np.ndarray:
        """Garde-fou : une touche ne doit retourner aucun triangle (plis noirs). Référence : la normale moyenne
        de la zone touchée. Un triangle à l'endroit qui passerait à l'envers, ou s'écraserait, bloque ses
        sommets pour cette touche ; un triangle déjà à l'envers peut, lui, se remettre à l'endroit."""
        faces = np.unique(self.VF[idx].indices)
        if len(faces) == 0:
            return delta
        f = self.f[faces]
        v = self.v
        old = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        uv, loc = np.unique(f, return_inverse=True)       # normales des sommets, sur la zone touchée
        loc = loc.reshape(-1, 3)
        vn = np.zeros((len(uv), 3))
        for j in range(3):
            np.add.at(vn, loc[:, j], old)
        ring = vn[loc].sum(1) - old
        ring /= np.maximum(np.linalg.norm(ring, axis=1, keepdims=True), 1e-30)
        no = np.linalg.norm(old, axis=1)
        was_ok = np.einsum("ij,ij->i", old, ring) > 0.05 * no
        pos = np.full(len(v), -1, np.int64)
        pos[idx] = np.arange(len(idx))
        k = pos[f]
        hit = k >= 0
        for _ in range(3):
            moved = v[f].copy()
            moved[hit] += delta[k[hit]]
            new = np.cross(moved[:, 1] - moved[:, 0], moved[:, 2] - moved[:, 0])
            nn = np.linalg.norm(new, axis=1)
            bad = was_ok & ((np.einsum("ij,ij->i", new, ring) < 0.05 * nn) | (nn < 0.05 * no)) & (no > 1e-20)
            if not bad.any():
                break
            stop = np.zeros(len(v), bool)
            stop[f[bad].ravel()] = True
            delta = delta * (~stop[idx])[:, None]
        return delta
