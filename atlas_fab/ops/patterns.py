"""Motifs prêts pour le marquage : trous ronds, nid d'abeille, trous carrés, losanges, fentes, rainures.

Le motif est rendu en image (noir = trou / creux) à partir d'une distance signée, avec des bords
anticrénelés : il passe ensuite par le même chemin que les images (gravure, embossage, perçage).
"""
from __future__ import annotations

import numpy as np

PATTERNS = ["Trous ronds (grille)", "Trous ronds (quinconce)", "Nid d'abeille (hexagones)", "Trous carrés",
            "Losanges (quinconce)", "Fentes (oblongs)", "Rainures (lignes)"]
SIZE_LABEL = {PATTERNS[0]: "Diamètre", PATTERNS[1]: "Diamètre", PATTERNS[2]: "Taille (entre plats)",
              PATTERNS[3]: "Côté", PATTERNS[4]: "Largeur", PATTERNS[5]: "Largeur", PATTERNS[6]: "Largeur"}


def _sdf(kind: str, x: np.ndarray, y: np.ndarray, size: float, length: float) -> np.ndarray:
    """Distance signée (mm, < 0 dedans) à une cellule centrée à l'origine."""
    r = size / 2
    if kind in (PATTERNS[0], PATTERNS[1]):
        return np.hypot(x, y) - r
    if kind == PATTERNS[2]:          # hexagone à côtés verticaux : « size » = distance entre plats
        ax, ay = np.abs(x), np.abs(y)
        return np.maximum(ax, ax * 0.5 + ay * np.sqrt(3) / 2) - r
    if kind == PATTERNS[3]:
        return np.maximum(np.abs(x), np.abs(y)) - r
    if kind == PATTERNS[4]:          # losange : largeur « size », hauteur 1,5 × size
        a, b = r, 0.75 * size
        return (np.abs(x) / a + np.abs(y) / b - 1) * (a * b / np.hypot(a, b))
    if kind == PATTERNS[5]:          # oblong horizontal : largeur « size », longueur totale « length »
        half = max(length / 2 - r, 0.0)
        return np.hypot(np.maximum(np.abs(x) - half, 0), y) - r
    return np.abs(y) - r             # rainure horizontale de largeur « size »


def lattice(kind: str, size: float, spacing: float, length: float = 0.0):
    """Période (Tx, Ty) en mm et centres des cellules dans une période (origine : coin haut-gauche).

    « spacing » = matière entre deux trous voisins (épaisseur de mur constante en quinconce / hexagones)."""
    p = size + spacing
    if kind in (PATTERNS[1], PATTERNS[2]):
        py = p * np.sqrt(3) / 2
        return (p, 2 * py), [(p / 4, py / 2), (3 * p / 4, 1.5 * py)]
    if kind == PATTERNS[4]:
        py = 0.75 * (size + spacing)
        return (p, 2 * py), [(p / 4, py / 2), (3 * p / 4, 1.5 * py)]
    if kind == PATTERNS[5]:
        L = max(length, size)
        return (L + spacing, p), [((L + spacing) / 2, p / 2)]
    return (p, p), [(p / 2, p / 2)]


def _half_extent(kind, size, length):
    if kind == PATTERNS[5]:
        return max(length, size) / 2, size / 2
    if kind == PATTERNS[4]:
        return size / 2, 0.75 * size
    if kind == PATTERNS[2]:
        return size / 2, size / np.sqrt(3)
    return size / 2, size / 2


def pattern_image(kind: str, size: float, spacing: float, length: float = 0.0,
                  extent: tuple[float, float] | None = None, max_px: int = 2500):
    """(image (H, W) dans [0, 1] — noir = trou —, largeur en mm).

    extent None : une seule période exacte, à répéter sans espacement (aucune couture) ;
    extent (largeur, hauteur) en mm : panneau de cellules entières, centré."""
    size, spacing, length = float(size), float(spacing), float(length)
    if size <= 0 or spacing < 0:
        raise ValueError("Taille > 0 et espacement ≥ 0 requis.")
    (tx, ty), centers = lattice(kind, size, spacing, length)
    W, H = (tx, ty) if extent is None else (float(extent[0]), float(extent[1]))
    finest = min(size, spacing) if spacing > 0 else size
    px = max(finest / 8, max(W, H) / max_px)
    nx0 = max(int(round(W / px)), 4)
    # proportions exactes : la hauteur sur la pièce vaut largeur × ny / nx, on choisit nx pour que
    # ny / nx colle à H / W (sinon la période répétée dérive, ex. √3 du nid d'abeille)
    best = None
    for nx in range(nx0, int(nx0 * 1.6) + 2):
        ny = max(int(round(nx * H / W)), 4)
        err = abs(ny / nx - H / W)
        if best is None or err < best[0] - 1e-12:
            best = (err, nx, ny)
        if err / (H / W) < 2e-4:
            break
    _, nx, ny = best
    X, Y = np.meshgrid((np.arange(nx) + 0.5) * W / nx, (np.arange(ny) + 0.5) * H / ny)
    if extent is not None:   # réseau centré sur le panneau
        X = X - W / 2 + tx / 2
        Y = Y - H / 2 + ty / 2
    ix, iy = np.floor(X / tx), np.floor(Y / ty)
    d = np.full(X.shape, np.inf)
    hw, hh = _half_extent(kind, size, length)
    for cx, cy in centers:
        for sx in (-1, 0, 1):
            for sy in (-1, 0, 1):
                ccx, ccy = (ix + sx) * tx + cx, (iy + sy) * ty + cy
                if kind == PATTERNS[6]:
                    dd = _sdf(kind, X * 0, Y - ccy, size, length)
                else:
                    dd = _sdf(kind, X - ccx, Y - ccy, size, length)
                if extent is not None:   # cellules entières seulement
                    gx, gy = ccx + W / 2 - tx / 2, ccy + H / 2 - ty / 2
                    if kind == PATTERNS[6]:
                        whole = (gy - hh >= -1e-9) & (gy + hh <= H + 1e-9)
                    else:
                        whole = (gx - hw >= -1e-9) & (gx + hw <= W + 1e-9) & \
                            (gy - hh >= -1e-9) & (gy + hh <= H + 1e-9)
                    dd = np.where(whole, dd, np.inf)
                d = np.minimum(d, dd)
    img = np.clip(0.5 + d / px, 0.0, 1.0).astype(np.float32)
    return img, W
