"""Cotes persistantes : une mesure (distance, diamètre, angle, trou / cylindre) gardée sur un objet.

Les points sont stockés dans le repère LOCAL de l'objet : la cote suit l'objet quand on le déplace ou le
tourne. La valeur affichée est recalculée à partir de la géométrie monde courante (une mise à l'échelle de
l'objet change bien la cote)."""
from __future__ import annotations

import numpy as np

KIND_NAMES = {"distance": "Distance", "circle": "Diamètre", "angle": "Angle", "cylinder": "Trou / cylindre"}


def _to_local(obj, p):
    m = np.linalg.inv(obj.matrix())
    p = np.atleast_2d(np.asarray(p, float))
    return p @ m[:3, :3].T + m[:3, 3]


def _dir_local(obj, d):
    m = np.linalg.inv(obj.matrix())[:3, :3]
    d = m @ np.asarray(d, float)
    return d / max(np.linalg.norm(d), 1e-30)


def from_measure(meas: dict, obj, index: int = 1) -> dict | None:
    """Cote (repère local de obj) à partir du dernier résultat de l'outil Mesurer."""
    if not meas or obj is None:
        return None
    kind = meas.get("kind")
    d = dict(kind=kind, name=f"Cote {index}", visible=True)
    if kind == "distance":
        d["points"] = _to_local(obj, meas["points"]).tolist()
    elif kind == "angle":
        d["points"] = _to_local(obj, meas["points"]).tolist()
    elif kind == "circle":
        d["points"] = _to_local(obj, [meas["center"]]).tolist()
        d["normal"] = _dir_local(obj, meas["normal"]).tolist()
        d["radius"] = float(meas["radius"]) / _mean_scale(obj)
    elif kind == "cylinder":
        d["points"] = _to_local(obj, [meas["center"]]).tolist()
        d["normal"] = _dir_local(obj, meas["axis"]).tolist()
        d["radius"] = float(meas["radius"]) / _mean_scale(obj)
        d["height"] = float(meas["height"]) / _mean_scale(obj)
        d["hole"] = bool(meas.get("hole"))
    else:
        return None
    return d


def _mean_scale(obj) -> float:
    return float(np.mean(np.abs(obj.scale))) if obj is not None else 1.0


def world(dim: dict, obj) -> dict:
    """Géométrie monde de la cote + libellé court et valeur à jour."""
    m = obj.matrix()
    pts = np.asarray(dim["points"], float) @ m[:3, :3].T + m[:3, 3]
    out = dict(kind=dim["kind"], points=pts)
    k = dim["kind"]
    if k == "distance":
        v = float(np.linalg.norm(pts[1] - pts[0]))
        dd = pts[1] - pts[0]
        out.update(value=v, unit="mm", label=f"{v:.3f} mm", anchor=pts.mean(0),
                   detail=f"ΔX {dd[0]:+.3f} · ΔY {dd[1]:+.3f} · ΔZ {dd[2]:+.3f}")
    elif k == "angle":
        a, b, c = pts
        u, w = a - b, c - b
        ang = float(np.degrees(np.arccos(np.clip(u @ w / max(np.linalg.norm(u) * np.linalg.norm(w), 1e-30), -1, 1))))
        out.update(value=ang, unit="°", label=f"{ang:.2f}°", anchor=b, detail="sommet = 2e point")
    else:
        n = m[:3, :3] @ np.asarray(dim["normal"], float)
        n /= max(np.linalg.norm(n), 1e-30)
        r = float(dim["radius"]) * _mean_scale(obj)
        out.update(normal=n, radius=r, value=2 * r, unit="mm", label=f"Ø {2 * r:.3f}", anchor=pts[0])
        if k == "cylinder":
            h = float(dim["height"]) * _mean_scale(obj)
            out.update(height=h, detail=f"{'trou' if dim.get('hole') else 'cylindre'} · hauteur {h:.2f}")
        else:
            out["detail"] = "cercle par 3 points"
    return out


def rows(objects) -> list[tuple[str, str, str, float, str, str]]:
    """(objet, nom, type, valeur, unité, détail) de toutes les cotes."""
    out = []
    for o in objects:
        for d in getattr(o, "dims", []):
            w = world(d, o)
            out.append((o.name, d["name"], KIND_NAMES.get(d["kind"], d["kind"]), w["value"], w["unit"],
                        w.get("detail", "")))
    return out


def to_csv(objects) -> str:
    lines = ["Objet;Cote;Type;Valeur;Unité;Détail"]
    for o, n, k, v, u, det in rows(objects):
        lines.append(f"{o};{n};{k};" + f"{v:.4f}".replace(".", ",") + f";{u};{det}")
    return "\n".join(lines) + "\n"
