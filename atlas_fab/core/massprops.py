"""Propriétés de masse : volume, aire, masse, centre de gravité, matrice d'inertie et moments principaux.

Pièce CAO / STEP : calcul exact sur le solide (OpenCASCADE). Maillage : intégration exacte sur les tétraèdres
(origine, triangle), le maillage doit être fermé. Unités : mm, g/cm³, g, kg·mm²."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MATERIALS = {   # nom : masse volumique (g/cm³)
    "PLA": 1.24, "PETG": 1.27, "ABS": 1.04, "ASA": 1.07, "TPU 95A": 1.21, "Nylon PA12": 1.01,
    "PA12 (frittage SLS)": 0.95, "Résine standard (SLA)": 1.15, "Polypropylène": 0.90, "POM (Delrin)": 1.41,
    "Polyéthylène HD": 0.95, "Acier": 7.85, "Inox 316L": 8.00, "Aluminium 6061": 2.70, "Titane Ti-6Al-4V": 4.43,
    "Laiton": 8.50, "Cuivre": 8.96, "Bois (chêne)": 0.75, "Carbone (composite)": 1.55, "Eau": 1.00,
}
DEFAULT_MATERIAL = "PLA"


def material_of(obj) -> tuple[str, float]:
    """(nom, masse volumique) de la matière de l'objet (PLA par défaut)."""
    m = getattr(obj, "material", None) or DEFAULT_MATERIAL
    if "|" in m:
        name, d = m.split("|", 1)
        try:
            return name, float(d)
        except ValueError:
            pass
    return m, MATERIALS.get(m, MATERIALS[DEFAULT_MATERIAL])


@dataclass
class MassProps:
    volume: float            # mm³
    area: float              # mm²
    density: float           # g/cm³
    center: np.ndarray       # mm (monde)
    inertia: np.ndarray      # 3×3, kg·mm², au centre de gravité, axes du monde
    exact: bool

    @property
    def mass(self) -> float:          # g
        return self.volume * 1e-3 * self.density

    @property
    def principal(self):
        """(moments principaux kg·mm² croissants, axes en colonnes)."""
        w, v = np.linalg.eigh(self.inertia)
        return w, v

    def gyration(self) -> np.ndarray:
        m = self.mass * 1e-3
        w, _ = self.principal
        return np.sqrt(np.maximum(w, 0) / m) if m > 0 else np.zeros(3)


def of_shape(shape, density: float) -> MassProps:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from .io import _static
    g = GProp_GProps()
    _static(BRepGProp, "VolumeProperties")(shape, g)
    s = GProp_GProps()
    _static(BRepGProp, "SurfaceProperties")(shape, s)
    c = g.CentreOfMass()
    M = g.MatrixOfInertia()
    J = np.array([[M.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])   # mm⁵ (masse volumique 1), au CdG
    k = density * 1e-6                                                     # g/cm³ -> kg/mm³
    return MassProps(abs(g.Mass()), s.Mass(), density, np.array([c.X(), c.Y(), c.Z()]), J * k, True)


def of_mesh(vertices, faces, density: float) -> MassProps:
    """Intégrales exactes d'un polyèdre fermé (somme signée des tétraèdres origine-triangle)."""
    V = np.asarray(vertices, float)
    F = np.asarray(faces, int)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum()
    o = V.mean(axis=0)                                   # origine locale (précision numérique)
    a, b, c = a - o, b - o, c - o
    d = np.einsum("ij,ij->i", a, np.cross(b, c))          # 6 × volume signé
    vol = d.sum() / 6.0
    if abs(vol) < 1e-12:
        raise ValueError("volume nul : le maillage n'est pas fermé")
    cen = (d[:, None] * (a + b + c)).sum(axis=0) / 24.0 / vol
    # moments du second ordre : ∫ x_i x_j dV = Σ d/120 · (Σ_k p_ki p_kj + (Σ_k p_ki)(Σ_k p_kj))
    s = a + b + c
    P = (np.einsum("ni,nj->nij", a, a) + np.einsum("ni,nj->nij", b, b) + np.einsum("ni,nj->nij", c, c)
         + np.einsum("ni,nj->nij", s, s))
    C = (d[:, None, None] * P).sum(axis=0) / 120.0
    sign = 1.0 if vol > 0 else -1.0
    C *= sign
    vol = abs(vol)
    C = C - vol * np.outer(cen, cen)                      # au centre de gravité
    J = np.trace(C) * np.eye(3) - C                       # tenseur d'inertie (masse volumique 1)
    return MassProps(vol, float(area), density, cen + o, J * density * 1e-6, False)


def of_object(obj, density: float) -> MassProps:
    """En coordonnées monde (position, rotation, échelle de l'objet comprises)."""
    if obj.source_brep is not None:
        from .cadsolid import transform
        try:
            return of_shape(transform(obj.source_brep, obj.matrix() if obj.has_transform() else None), density)
        except Exception:  # noqa: BLE001
            pass
    wm = obj.world_mesh()
    return of_mesh(wm.vertices, wm.faces, density)


def combine(props: list) -> MassProps:
    """Ensemble de pièces : masses additionnées, inerties ramenées au centre commun (Huygens)."""
    m = np.array([p.mass for p in props])
    tot = m.sum()
    if tot <= 0:
        raise ValueError("masse nulle")
    cen = (m[:, None] * np.array([p.center for p in props])).sum(axis=0) / tot
    J = np.zeros((3, 3))
    for p, mi in zip(props, m):
        r = p.center - cen
        J += p.inertia + mi * 1e-3 * ((r @ r) * np.eye(3) - np.outer(r, r))
    vol = sum(p.volume for p in props)
    return MassProps(vol, sum(p.area for p in props), tot / (vol * 1e-3), cen, J, all(p.exact for p in props))


def report(name: str, p: MassProps, material: str = "") -> list:
    """Lignes (libellé, valeur) pour l'affichage, le presse-papiers et le CSV."""
    def num(v, d=3):
        v = round(float(v), d) + 0.0                     # pas de « -0,00 »
        return f"{v:,.{d}f}".replace(",", " ").replace(".", ",")
    w, ax = p.principal
    rows = [("Objet", name), ("Calcul", "exact (solide)" if p.exact else "maillage (intégration exacte)"),
            ("Matière", f"{material} · {num(p.density, 3)} g/cm³" if material else f"{num(p.density, 3)} g/cm³"),
            ("Volume", f"{num(p.volume / 1000, 3)} cm³"), ("Aire", f"{num(p.area / 100, 2)} cm²"),
            ("Masse", f"{num(p.mass, 2)} g" if p.mass < 10000 else f"{num(p.mass / 1000, 3)} kg"),
            ("Centre de gravité", f"X {num(p.center[0])} · Y {num(p.center[1])} · Z {num(p.center[2])} mm")]
    J = p.inertia
    rows += [("Inertie au CdG (kg·mm²)", f"Ixx {num(J[0, 0], 2)} · Iyy {num(J[1, 1], 2)} · Izz {num(J[2, 2], 2)}"),
             ("Produits d'inertie", f"Ixy {num(-J[0, 1], 2)} · Ixz {num(-J[0, 2], 2)} · Iyz {num(-J[1, 2], 2)}"),
             ("Moments principaux", " · ".join(num(x, 2) for x in w) + " kg·mm²")]
    for i in range(3):
        a = ax[:, i]
        rows.append((f"Axe principal {i + 1}", f"({num(a[0], 4)} ; {num(a[1], 4)} ; {num(a[2], 4)})"))
    rows.append(("Rayons de giration", " · ".join(num(x, 2) for x in p.gyration()) + " mm"))
    return rows
