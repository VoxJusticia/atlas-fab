"""Plans de construction : plans nommés et paramétriques sur lesquels on pose des esquisses.

Définition (dict) : {id, name, kind, visible, exprs, …}
- kind "offset" : base (plan principal « XY (dessus) »… ou id d'un autre plan), offset (mm, le long de la normale) ;
- kind "angle"  : base, axis ("u" = axe horizontal du plan de base, "v" = vertical), angle (°), offset ;
- kind "3pts"   : pts = 3 points [x, y, z] ;
- kind "face"   : origin, normal, up (face cliquée), offset.
Modifier un plan déplace les esquisses posées dessus (sketch.plane_id), puis les pièces sont recalculées."""
from __future__ import annotations

import uuid

import numpy as np

from .sketch import PRESETS, Plane, preset_plane

KINDS = {"offset": "Décalé (parallèle)", "angle": "Incliné (rotation autour d'un axe)",
         "3pts": "Par 3 points", "face": "Sur une face cliquée"}


def new_plane(name: str, kind: str, **kw) -> dict:
    d = dict(id=uuid.uuid4().hex[:10], name=name, kind=kind, visible=True, exprs={})
    d.update(kw)
    return d


def _rot(axis, ang):
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(ang) * K + (1 - np.cos(ang)) * K @ K


def resolve(d: dict, values: dict | None) -> list:
    from .params import ExprError, evaluate
    errs = []
    for k, ex in (d.get("exprs") or {}).items():
        try:
            d[k] = evaluate(ex, values or {})
        except ExprError as exc:
            errs.append(f"{d['name']} · {k} : {exc}")
    return errs


def base_plane(base, planes: dict, values=None, _depth=0) -> Plane:
    if base in PRESETS:
        return preset_plane(base, 0.0)
    if base in planes and _depth < 20:
        return plane_of(planes[base], planes, values, _depth + 1)
    raise ValueError("plan de base introuvable")


def plane_of(d: dict, planes: dict | None = None, values=None, _depth: int = 0) -> Plane:
    planes = planes or {}
    if values is not None:
        resolve(d, values)
    kind = d["kind"]
    off = float(d.get("offset", 0.0))
    if kind == "offset":
        b = base_plane(d.get("base", "XY (dessus)"), planes, values, _depth)
        n = b.n / np.linalg.norm(b.n)
        return Plane(b.origin + off * n, b.u.copy(), b.v.copy())
    if kind == "angle":
        b = base_plane(d.get("base", "XY (dessus)"), planes, values, _depth)
        axis = b.u if d.get("axis", "u") == "u" else b.v
        R = _rot(axis, np.radians(float(d.get("angle", 45.0))))
        u, v = R @ b.u, R @ b.v
        n = np.cross(u, v)
        return Plane(b.origin + off * n / np.linalg.norm(n), u, v)
    if kind == "3pts":
        p = np.asarray(d["pts"], float)
        u = p[1] - p[0]
        n = np.cross(u, p[2] - p[0])
        if np.linalg.norm(u) < 1e-9 or np.linalg.norm(n) < 1e-9:
            raise ValueError("les 3 points sont confondus ou alignés")
        u = u / np.linalg.norm(u)
        n = n / np.linalg.norm(n)
        return Plane(p[0] + off * n, u, np.cross(n, u))
    if kind == "face":
        pl = Plane.make(np.asarray(d["origin"], float), np.asarray(d["normal"], float),
                        np.asarray(d.get("up", (0, 0, 1)), float))
        n = pl.n / np.linalg.norm(pl.n)
        return Plane(pl.origin + off * n, pl.u, pl.v)
    raise ValueError(f"type de plan inconnu : {kind}")


def describe(d: dict, planes: dict) -> str:
    k = d["kind"]
    off = float(d.get("offset", 0.0))
    base = d.get("base", "")
    bname = planes[base]["name"] if base in planes else base
    if k == "offset":
        s = f"{bname} décalé de {off:g} mm"
    elif k == "angle":
        s = f"{bname} incliné de {float(d.get('angle', 0)):g}° autour de {'X' if d.get('axis', 'u') == 'u' else 'Y'}" \
            + (f", décalé de {off:g} mm" if off else "")
    elif k == "3pts":
        s = "par 3 points" + (f", décalé de {off:g} mm" if off else "")
    else:
        s = "sur une face" + (f", décalé de {off:g} mm" if off else "")
    if d.get("exprs"):
        s += "  ƒ"
    return s


def dependents(planes: list, pid: str) -> list:
    """Plans construits (directement ou non) sur le plan pid."""
    out, frontier = [], {pid}
    while frontier:
        nxt = {p["id"] for p in planes if p.get("base") in frontier and p["id"] not in out}
        out += list(nxt)
        frontier = nxt
    return out
