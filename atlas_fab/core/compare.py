"""Comparaison d'une pièce (scan, impression, usinage…) à sa référence (CAO, modèle) : écart signé en chaque
point, statistiques pondérées par la surface, part dans la tolérance, histogramme — base du rapport PDF.

Les deux objets doivent être déjà superposés (outil Aligner). Écart > 0 : matière en trop (la pièce dépasse
de la référence) ; écart < 0 : matière manquante."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .cancel import checkpoint
from .mesh import Mesh


@dataclass
class Comparison:
    tol: float
    d_vertex: np.ndarray
    d_face: np.ndarray
    area: np.ndarray
    stats: dict = field(default_factory=dict)
    hist: tuple = ()            # (bords, part de surface par classe)


def _signed(points: np.ndarray, surface: Mesh) -> np.ndarray:
    from .curves import SurfaceProjector
    pr = SurfaceProjector(surface)
    out = np.empty(len(points))
    for s in range(0, len(points), 100_000):
        checkpoint()
        p = points[s:s + 100_000]
        q, _, n = pr.project(p)
        d = np.linalg.norm(p - q, axis=1)
        sign = np.sign(((p - q) * n).sum(1))
        sign[sign == 0] = 1
        out[s:s + 100_000] = d * sign
    return out


def compare(measured: Mesh, reference: Mesh, tol: float, bins: int = 24) -> Comparison:
    dv = _signed(measured.vertices, reference)
    f = measured.faces
    v = measured.vertices
    area = 0.5 * np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1)
    df = dv[f].mean(axis=1)
    w = area / max(area.sum(), 1e-30)
    mean = float((df * w).sum())
    std = float(np.sqrt((w * (df - mean) ** 2).sum()))
    rms = float(np.sqrt((w * df ** 2).sum()))
    inside = float(w[np.abs(df) <= tol].sum())
    above = float(w[df > tol].sum())
    below = float(w[df < -tol].sum())
    # écart dans l'autre sens : zones de la référence que la pièce ne couvre pas (manque de matière, trou…)
    checkpoint()
    back = np.abs(_signed(reference.vertices, measured))

    def wperc(q):
        o = np.argsort(df)
        c = np.cumsum(w[o])
        return float(df[o][min(np.searchsorted(c, q), len(o) - 1)])

    stats = {
        "min": float(dv.min()), "max": float(dv.max()), "mean": mean, "std": std, "rms": rms,
        "p05": wperc(0.05), "p95": wperc(0.95),
        "inside": inside, "above": above, "below": below,
        "hausdorff": float(max(np.abs(dv).max(), back.max())),
        "ref_uncovered": float(back.max()),
        "area": float(area.sum()), "n_points": int(len(dv)),
        "conform": bool(np.abs(dv).max() <= tol),
    }
    lim = max(tol * 3, float(np.percentile(np.abs(df), 99)), 1e-6)
    edges = np.linspace(-lim, lim, bins + 1)
    h, _ = np.histogram(np.clip(df, -lim, lim), edges, weights=w)
    return Comparison(tol, dv, df, area, stats, (edges, h))


def colour(value: float, tol: float, lim: float) -> tuple[float, float, float]:
    """Couleur d'un écart : vert dans la tolérance ; vers le bleu (manque) ou le rouge (en trop) au-delà."""
    if abs(value) <= tol:
        return 0.30, 0.78, 0.38
    u = min((abs(value) - tol) / max(lim - tol, 1e-12), 1.0)
    if value > 0:
        stops = [(1.0, 0.90, 0.25), (1.0, 0.55, 0.15), (0.85, 0.12, 0.12)]
    else:
        stops = [(0.35, 0.85, 0.95), (0.25, 0.55, 0.95), (0.20, 0.20, 0.80)]
    i = min(int(u * 2), 1)
    t = u * 2 - i
    a, b = np.array(stops[i]), np.array(stops[i + 1])
    return tuple(a + (b - a) * t)
