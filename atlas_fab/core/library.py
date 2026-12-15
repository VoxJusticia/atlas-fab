"""Bibliothèque de formes et de modèles.

- Formes paramétriques (exactes, construites avec Manifold : toujours fermées) rangées par catégorie :
  formes de base, pièces pratiques (impression 3D / assemblage), orthoprothèse.
- « Mes modèles » : objets enregistrés par l'utilisateur (STL + fiche JSON) dans le dossier de données
  d'Atlas-Fab, réinsérables dans n'importe quel projet.
Chaque forme : clé, nom, catégorie, paramètres (clé, libellé, défaut, min, max, unité), fonction de
construction. Les formes sont posées sur Z = 0, centrées en X / Y."""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from .mesh import Mesh

SEG = 96   # segments des cercles


@dataclass
class P:
    key: str
    label: str
    default: float
    min: float = 0.1
    max: float = 2000.0
    suffix: str = " mm"
    decimals: int = 2


@dataclass
class Shape:
    key: str
    name: str
    category: str
    params: list
    build: Callable
    description: str = ""
    icon: str = "library"


def _m3():
    import manifold3d as m3
    return m3


def _ring_profile(pts):
    m3 = _m3()
    return m3.CrossSection([np.asarray(pts, float)])


def _on_floor(m) -> Mesh:
    out = Mesh.from_manifold(m)
    v = out.vertices.copy()
    lo, hi = v.min(0), v.max(0)
    v[:, 0] -= (lo[0] + hi[0]) / 2
    v[:, 1] -= (lo[1] + hi[1]) / 2
    v[:, 2] -= lo[2]
    return Mesh(v, out.faces)


# ------------------------------------------------------------------ formes de base
def box(x, y, z):
    return _on_floor(_m3().Manifold.cube([x, y, z], True))


def rounded_box(x, y, z, r):
    m3 = _m3()
    r = min(r, x / 2 - 1e-3, y / 2 - 1e-3, z / 2 - 1e-3)
    if r <= 1e-3:
        return box(x, y, z)
    s = m3.Manifold.sphere(r, 32)
    pts = [s.translate([sx * (x / 2 - r), sy * (y / 2 - r), sz * (z / 2 - r)])
           for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    return _on_floor(m3.Manifold.batch_hull(pts))


def cylinder(d, h):
    return _on_floor(_m3().Manifold.cylinder(h, d / 2, d / 2, SEG))


def tube(d, e, h):
    m3 = _m3()
    if e >= d / 2:
        return cylinder(d, h)
    return _on_floor(m3.Manifold.revolve(_ring_profile([(d / 2 - e, 0), (d / 2, 0), (d / 2, h), (d / 2 - e, h)]),
                                         SEG))


def sphere(d):
    return _on_floor(_m3().Manifold.sphere(d / 2, SEG))


def half_sphere(d):
    m3 = _m3()
    return _on_floor(m3.Manifold.sphere(d / 2, SEG).trim_by_plane([0, 0, 1], 0.0))


def cone(d1, d2, h):
    return _on_floor(_m3().Manifold.cylinder(h, d1 / 2, max(d2 / 2, 0.0), SEG))


def torus(D, d):
    m3 = _m3()
    R, r = D / 2, d / 2
    if r >= R:
        r = R * 0.95
    cs = m3.CrossSection.circle(r, 48).translate([R, 0])
    return _on_floor(m3.Manifold.revolve(cs, SEG))


def hex_prism(s, h):
    return _on_floor(_m3().Manifold.cylinder(h, s / np.sqrt(3), s / np.sqrt(3), 6))


def slot(L, w, h):
    m3 = _m3()
    L = max(L, w + 1e-3)
    c = m3.Manifold.cylinder(h, w / 2, w / 2, SEG)
    return _on_floor(m3.Manifold.batch_hull([c.translate([-(L - w) / 2, 0, 0]), c.translate([(L - w) / 2, 0, 0])]))


# ------------------------------------------------------------------ pièces pratiques
def perforated_plate(L, W, e, d, pitch):
    m3 = _m3()
    plate = m3.Manifold.cube([L, W, e], True)
    holes = []
    nx, ny = int((L - pitch / 2) // pitch), int((W - pitch / 2) // pitch)
    for i in range(max(nx, 0)):
        for j in range(max(ny, 0)):
            x = (i - (nx - 1) / 2) * pitch
            y = (j - (ny - 1) / 2) * pitch
            holes.append(m3.Manifold.cylinder(e * 3, d / 2, d / 2, 32, True).translate([x, y, 0]))
    if holes:
        plate = plate - m3.Manifold.batch_boolean(holes, m3.OpType.Add)
    return _on_floor(plate)


def spacer(d_out, d_in, h):
    return tube(d_out, max((d_out - d_in) / 2, 0.1), h)


def dowel(d, h, c):
    m3 = _m3()
    c = min(c, d / 2 * 0.9, h / 2)
    body = m3.Manifold.cylinder(h - c, d / 2, d / 2, SEG)
    tip = m3.Manifold.cylinder(c, d / 2, d / 2 - c, SEG).translate([0, 0, h - c])
    return _on_floor(body + tip)


NUTS = {3: (5.5, 2.4), 4: (7.0, 3.2), 5: (8.0, 4.0), 6: (10.0, 5.0), 8: (13.0, 6.5), 10: (16.0, 8.0)}


def nut_trap(M, play, wall):
    """Bloc avec logement d'écrou hexagonal + trou de vis (M3…M10, jeu pour l'impression)."""
    m3 = _m3()
    M = min(NUTS, key=lambda k: abs(k - M))
    s, t = NUTS[M]
    s += 2 * play
    size = s + 2 * wall
    h = t + play + wall + 2
    blk = m3.Manifold.cube([size, size, h], True).translate([0, 0, h / 2])
    nut = m3.Manifold.cylinder(t + play + 0.01, s / np.sqrt(3), s / np.sqrt(3), 6).translate([0, 0, h - (t + play)])
    screw = m3.Manifold.cylinder(h * 3, (M + 2 * play) / 2, (M + 2 * play) / 2, 48, True)
    return _on_floor(blk - nut - screw)


def strap_loop(w_strap, e_strap, wall, h):
    """Passant de sangle : plaque avec une fente aux dimensions de la sangle (+ jeu de 0,5 mm)."""
    m3 = _m3()
    sw, se = w_strap + 1.0, e_strap + 0.5
    L, W = sw + 2 * wall, se + 2 * wall + 6
    plate = m3.Manifold.cube([L, W, h], True)
    hole = m3.Manifold.cube([sw, se, h * 3], True)
    return _on_floor(plate - hole)


# ------------------------------------------------------------------ orthoprothèse
def tapered_sleeve(d_top, d_bottom, h, e):
    """Manchon conique (emboîture, fût) : paroi d'épaisseur constante (mesurée horizontalement)."""
    m3 = _m3()
    r0, r1 = d_bottom / 2, d_top / 2
    pts = [(max(r0 - e, 0.1), 0), (r0, 0), (r1, h), (max(r1 - e, 0.1), h)]
    return _on_floor(m3.Manifold.revolve(_ring_profile(pts), SEG))


def half_shell(d, h, e, angle):
    """Coque (gouttière) : portion de cylindre creux, ouverture de `angle` degrés."""
    m3 = _m3()
    r = d / 2
    pts = [(max(r - e, 0.1), 0), (r, 0), (r, h), (max(r - e, 0.1), h)]
    shell = m3.Manifold.revolve(_ring_profile(pts), SEG, float(np.clip(angle, 10, 360)))
    return _on_floor(shell.rotate([0, 0, -float(np.clip(angle, 10, 360)) / 2]))


def curved_plate(R, w, L, e):
    """Plaque de renfort cintrée : longueur L développée sur un rayon R, largeur w, épaisseur e."""
    m3 = _m3()
    ang = float(np.clip(np.degrees(L / max(R, 1e-3)), 1, 359))
    pts = [(R, 0), (R + e, 0), (R + e, w), (R, w)]
    m = m3.Manifold.revolve(_ring_profile(pts), SEG, ang).rotate([0, 0, -ang / 2])
    return _on_floor(m)


def pad(L, W, e, r):
    """Patin / coussinet : pavé aux bords arrondis (rayon limité à la moitié de l'épaisseur)."""
    return rounded_box(L, W, e, min(r, e / 2 - 0.01))


SHAPES = [
    Shape("box", "Pavé", "Formes de base", [P("x", "Longueur X", 40), P("y", "Largeur Y", 30), P("z", "Hauteur Z", 20)],
          box, icon="view_iso"),
    Shape("rounded_box", "Pavé arrondi", "Formes de base",
          [P("x", "Longueur X", 40), P("y", "Largeur Y", 30), P("z", "Hauteur Z", 20), P("r", "Rayon", 4, 0.1, 500)],
          rounded_box, icon="fillet"),
    Shape("cylinder", "Cylindre", "Formes de base", [P("d", "Diamètre", 20), P("h", "Hauteur", 30)], cylinder,
          icon="sk_circle"),
    Shape("tube", "Tube", "Formes de base", [P("d", "Diamètre extérieur", 30), P("e", "Épaisseur", 3),
                                             P("h", "Hauteur", 40)], tube, icon="curve_ring"),
    Shape("sphere", "Sphère", "Formes de base", [P("d", "Diamètre", 30)], sphere, icon="sk_circle"),
    Shape("half_sphere", "Demi-sphère", "Formes de base", [P("d", "Diamètre", 30)], half_sphere, icon="sk_arc"),
    Shape("cone", "Cône / tronc de cône", "Formes de base",
          [P("d1", "Diamètre en bas", 30), P("d2", "Diamètre en haut", 10, 0.0), P("h", "Hauteur", 30)], cone,
          icon="cad_revolve"),
    Shape("torus", "Tore", "Formes de base", [P("D", "Diamètre moyen", 40), P("d", "Diamètre du tube", 8)], torus,
          icon="curve_ring"),
    Shape("hex_prism", "Prisme hexagonal", "Formes de base", [P("s", "Sur plats", 20), P("h", "Hauteur", 10)],
          hex_prism, icon="sk_ngon"),
    Shape("slot", "Oblong", "Formes de base", [P("L", "Longueur", 40), P("w", "Largeur", 12), P("h", "Hauteur", 5)],
          slot, icon="sk_slot"),
    Shape("perforated_plate", "Plaque perforée", "Pièces pratiques",
          [P("L", "Longueur", 80), P("W", "Largeur", 50), P("e", "Épaisseur", 3), P("d", "Ø des trous", 4),
           P("pitch", "Pas des trous", 8)], perforated_plate, "Aération, allègement, fixation", icon="drill"),
    Shape("spacer", "Entretoise", "Pièces pratiques",
          [P("d_out", "Ø extérieur", 10), P("d_in", "Ø intérieur (vis)", 4.4), P("h", "Hauteur", 8)], spacer,
          icon="curve_ring"),
    Shape("dowel", "Pion de centrage", "Pièces pratiques",
          [P("d", "Diamètre", 6), P("h", "Hauteur", 12), P("c", "Chanfrein", 1, 0.0)], dowel, icon="align_holes"),
    Shape("nut_trap", "Logement d'écrou", "Pièces pratiques",
          [P("M", "Vis M", 4, 3, 10, "", 0), P("play", "Jeu d'impression", 0.2, 0.0, 2.0), P("wall", "Paroi", 3)],
          nut_trap, "Bloc avec logement hexagonal et trou de vis (M3 à M10)", icon="sk_ngon"),
    Shape("strap_loop", "Passant de sangle", "Pièces pratiques",
          [P("w_strap", "Largeur de sangle", 25), P("e_strap", "Épaisseur de sangle", 2), P("wall", "Bord", 4),
           P("h", "Épaisseur de la pièce", 3)], strap_loop, "Fente = sangle + jeu", icon="sk_slot"),
    Shape("tapered_sleeve", "Manchon conique", "Orthoprothèse",
          [P("d_top", "Ø en haut", 90), P("d_bottom", "Ø en bas", 70), P("h", "Hauteur", 120),
           P("e", "Épaisseur", 3)], tapered_sleeve, "Emboîture, fût, manchon d'essai", icon="cad_revolve"),
    Shape("half_shell", "Coque / gouttière", "Orthoprothèse",
          [P("d", "Diamètre", 80), P("h", "Hauteur", 150), P("e", "Épaisseur", 3),
           P("angle", "Ouverture", 200, 10, 360, " °", 0)], half_shell, "Portion de cylindre creux (attelle)",
          icon="curve_ring"),
    Shape("curved_plate", "Plaque cintrée", "Orthoprothèse",
          [P("R", "Rayon de courbure", 50), P("w", "Largeur", 40), P("L", "Longueur développée", 100),
           P("e", "Épaisseur", 3)], curved_plate, "Renfort, attelle courbe", icon="sk_arc"),
    Shape("pad", "Patin / coussinet", "Orthoprothèse",
          [P("L", "Longueur", 60), P("W", "Largeur", 40), P("e", "Épaisseur", 6), P("r", "Arrondi", 3)], pad,
          "Appui, cale de décharge", icon="fillet"),
]
CATEGORIES = ["Formes de base", "Pièces pratiques", "Orthoprothèse", "Mes modèles"]


def shape(key: str) -> Shape:
    return next(s for s in SHAPES if s.key == key)


def build(key: str, **params) -> Mesh:
    s = shape(key)
    vals = {p.key: float(params.get(p.key, p.default)) for p in s.params}
    return s.build(**vals)


# ------------------------------------------------------------------ mes modèles
def user_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    d = Path(base) / "Atlas" / "bibliotheque"
    d.mkdir(parents=True, exist_ok=True)
    return d


def user_models(folder: Path | None = None) -> list[dict]:
    folder = folder or user_dir()
    out = []
    for js in sorted(folder.glob("*.json")):
        try:
            meta = json.loads(js.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        meta["path"] = str(js.with_suffix(".stl"))
        meta["meta"] = str(js)
        if Path(meta["path"]).exists():
            out.append(meta)
    return out


def save_user_model(name: str, mesh: Mesh, color: str = "#7768D0", note: str = "",
                    folder: Path | None = None) -> Path:
    from .io import save
    folder = folder or user_dir()
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in name).strip() or "modele"
    stem = safe
    i = 2
    while (folder / f"{stem}.json").exists():
        stem = f"{safe} ({i})"
        i += 1
    save(str(folder / f"{stem}.stl"), mesh)
    size = np.ptp(mesh.vertices, axis=0)
    (folder / f"{stem}.json").write_text(json.dumps(dict(
        name=name, color=color, note=note, created=time.strftime("%Y-%m-%d %H:%M"),
        size=[round(float(x), 2) for x in size], triangles=int(mesh.n_faces)), ensure_ascii=False, indent=1),
        encoding="utf-8")
    return folder / f"{stem}.stl"


def load_user_model(meta: dict) -> Mesh:
    from .io import load
    m = load(meta["path"])
    return m[0] if isinstance(m, tuple) else m


def delete_user_model(meta: dict):
    for p in (meta.get("path"), meta.get("meta")):
        if p and Path(p).exists():
            Path(p).unlink()
