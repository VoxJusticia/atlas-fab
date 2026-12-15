"""Outils de modification d'esquisse (fonctions pures sur un SketchModel) :
ajuster (couper), prolonger, chanfrein 2D, décaler, symétrie, répétition linéaire / circulaire, et projection
des arêtes d'une pièce (géométrie de référence fixe, cotable)."""
from __future__ import annotations

import numpy as np

EPS = 1e-9


class SketchOpError(ValueError):
    pass


# ================================================================== intersections
def _cross(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _line_line(a, b, c, d):
    """Paramètres (t, u) de l'intersection des droites ab et cd, ou None si parallèles."""
    r, s = b - a, d - c
    den = _cross(r, s)
    if abs(den) < 1e-14:
        return None
    t = _cross(c - a, s) / den
    u = _cross(c - a, r) / den
    return t, u


def _line_circle(a, b, c, R):
    """Paramètres t de la droite a + t (b - a) qui coupent le cercle (c, R)."""
    d = b - a
    f = a - c
    A, B, C = d @ d, 2 * f @ d, f @ f - R * R
    disc = B * B - 4 * A * C
    if A < 1e-30 or disc < 0:
        return []
    sq = np.sqrt(disc)
    return sorted({(-B - sq) / (2 * A), (-B + sq) / (2 * A)})


def _circle_circle(c1, r1, c2, r2):
    d = float(np.linalg.norm(c2 - c1))
    if d < 1e-12 or d > r1 + r2 + 1e-12 or d < abs(r1 - r2) - 1e-12:
        return []
    a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
    h = np.sqrt(max(r1 * r1 - a * a, 0.0))
    m = c1 + a * (c2 - c1) / d
    n = np.array([-(c2 - c1)[1], (c2 - c1)[0]]) / d
    return [m + h * n, m - h * n] if h > 1e-12 else [m]


def _ang(c, p):
    return float(np.arctan2(p[1] - c[1], p[0] - c[0]))


def _in_arc(model, e, p, tol=1e-7):
    a0, sw = model.arc_angles(e)
    t = (_ang(model.pts[e["c"]], p) - a0) % (2 * np.pi)
    return t <= sw + tol or t >= 2 * np.pi - tol


def intersections(model, e, others) -> list:
    """Points d'intersection (2D) de l'entité e avec les entités `others` : [(point, entité coupante)]."""
    P = model.pts
    out = []
    for o in others:
        if o["id"] == e["id"] or o["type"] in ("point", "text"):
            continue
        pts = []
        te, to = e["type"], o["type"]
        if te == "line" and to == "line":
            a, b, c, d = P[e["p1"]], P[e["p2"]], P[o["p1"]], P[o["p2"]]
            r = _line_line(a, b, c, d)
            if r is not None and -1e-9 <= r[1] <= 1 + 1e-9:
                pts.append(a + r[0] * (b - a))
        elif te == "line" and to in ("circle", "arc"):
            a, b = P[e["p1"]], P[e["p2"]]
            for t in _line_circle(a, b, P[o["c"]], model.radius(o)):
                q = a + t * (b - a)
                if to == "circle" or _in_arc(model, o, q):
                    pts.append(q)
        elif te in ("circle", "arc") and to == "line":
            a, b = P[o["p1"]], P[o["p2"]]
            for t in _line_circle(a, b, P[e["c"]], model.radius(e)):
                if -1e-9 <= t <= 1 + 1e-9:
                    pts.append(a + t * (b - a))
        elif te in ("circle", "arc") and to in ("circle", "arc"):
            for q in _circle_circle(P[e["c"]], model.radius(e), P[o["c"]], model.radius(o)):
                if to == "circle" or _in_arc(model, o, q):
                    pts.append(q)
        else:                                         # autres courbes : intersection des tracés
            pe = model.polyline(e)
            for poly in model.polylines(o):
                for i in range(len(pe) - 1):
                    for j in range(len(poly) - 1):
                        r = _line_line(pe[i], pe[i + 1], poly[j], poly[j + 1])
                        if r is not None and -1e-12 <= r[0] <= 1 and -1e-12 <= r[1] <= 1:
                            pts.append(pe[i] + r[0] * (pe[i + 1] - pe[i]))
        out += [(np.asarray(q, float), o) for q in pts]
    return out


# ================================================================== points partagés
def _point_at(model, xy, tol=1e-6):
    for pid, q in model.pts.items():
        if np.linalg.norm(q - xy) < tol:
            return pid
    return None


def _new_or_existing(model, xy, on_ent=None):
    pid = _point_at(model, xy)
    if pid is None:
        pid = model.add_point(xy)
        if on_ent is not None and on_ent["type"] in ("line", "circle", "arc"):
            model.add_con("on", [pid, on_ent["id"]])
    return pid


def _usage(model, pid) -> int:
    return sum(1 for e in model.ents if pid in model.ent_points(e))


# ================================================================== ajuster (couper)
def trim(model, eid: int, click) -> str:
    """Supprime le morceau de l'entité situé entre les deux intersections qui encadrent le clic."""
    e = model.ent(eid)
    if e is None:
        raise SketchOpError("élément introuvable")
    click = np.asarray(click, float)
    P = model.pts
    inter = intersections(model, e, model.ents)
    if e["type"] == "line":
        a, b = P[e["p1"]], P[e["p2"]]
        d = b - a
        L2 = max(d @ d, 1e-30)
        cuts = sorted({round(float((q - a) @ d / L2), 12): (q, o) for q, o in inter
                       if 1e-9 < (q - a) @ d / L2 < 1 - 1e-9}.items())
        tc = float(np.clip((click - a) @ d / L2, 0, 1))
        ts = [0.0] + [t for t, _ in cuts] + [1.0]
        info = [None] + [v for _, v in cuts] + [None]
        k = max(i for i in range(len(ts) - 1) if ts[i] <= tc + 1e-12)
        if len(ts) == 2:
            model.delete(ent_ids=[eid])
            return "élément supprimé (aucune intersection)"
        lo, hi = ts[k], ts[k + 1]
        if lo == 0.0:                                    # bout de départ retiré
            q, o = info[k + 1]
            e["p1"] = _new_or_existing(model, q, o)
            _drop_dims(model, eid)
        elif hi == 1.0:
            q, o = info[k]
            e["p2"] = _new_or_existing(model, q, o)
            _drop_dims(model, eid)
        else:                                            # milieu : la ligne devient deux lignes
            qa, oa = info[k]
            qb, ob = info[k + 1]
            old_p2 = e["p2"]
            e["p2"] = _new_or_existing(model, qa, oa)
            e2 = model.add_line(_new_or_existing(model, qb, ob), old_p2, e["construction"])
            for c in list(model.cons):
                if c["refs"] == [eid] and c["type"] in ("horizontal", "vertical"):
                    model.add_con(c["type"], [e2["id"]])
            _drop_dims(model, eid)
        return "morceau retiré"
    if e["type"] in ("circle", "arc"):
        c = P[e["c"]]
        r = model.radius(e)
        if e["type"] == "circle":
            a0, sw = 0.0, 2 * np.pi
        else:
            a0, sw = model.arc_angles(e)
        par = sorted({round((_ang(c, q) - a0) % (2 * np.pi), 12): q for q, _o in inter}.items())
        par = [(t, q) for t, q in par if (1e-9 < t < sw - 1e-9) or e["type"] == "circle"]
        if not par or (e["type"] == "circle" and len(par) < 2):
            model.delete(ent_ids=[eid])
            return "élément supprimé (pas assez d'intersections)"
        tc = (_ang(c, click) - a0) % (2 * np.pi)
        onto = {round((_ang(c, q) - a0) % (2 * np.pi), 12): o for q, o in inter}
        if e["type"] == "circle":
            ts = [t for t, _ in par]
            qs = [q for _, q in par]
            k = max((i for i in range(len(ts)) if ts[i] <= tc), default=len(ts) - 1)
            start, end = (k + 1) % len(ts), k               # on garde de la coupure suivante à la précédente
            p1 = _new_or_existing(model, qs[start], onto[round(ts[start], 12)])
            p2 = _new_or_existing(model, qs[end], onto[round(ts[end], 12)])
            arc = model.add_arc(e["c"], p1, p2, e["construction"])
            for cc in model.cons:
                cc["refs"] = [arc["id"] if x == eid else x for x in cc["refs"]]
            model.ents = [x for x in model.ents if x["id"] != eid]
            return "cercle ouvert en arc"
        ts = [0.0] + [t for t, _ in par] + [sw]
        qs = [None] + [q for _, q in par] + [None]
        k = max(i for i in range(len(ts) - 1) if ts[i] <= tc + 1e-12)
        if ts[k] == 0.0:
            e["p1"] = _new_or_existing(model, qs[k + 1], onto[round(ts[k + 1], 12)])
        elif ts[k + 1] == sw:
            e["p2"] = _new_or_existing(model, qs[k], onto[round(ts[k], 12)])
        else:
            old_p2 = e["p2"]
            e["p2"] = _new_or_existing(model, qs[k], onto[round(ts[k], 12)])
            model.add_arc(e["c"], _new_or_existing(model, qs[k + 1], onto[round(ts[k + 1], 12)]), old_p2,
                          e["construction"])
        return "morceau d'arc retiré"
    raise SketchOpError("ajuster : seulement les lignes, arcs et cercles")


def _drop_dims(model, eid):
    model.cons = [c for c in model.cons if not (eid in c["refs"] and c["type"] in ("length",))]


# ================================================================== prolonger
def extend(model, eid: int, click) -> str:
    """Prolonge l'extrémité de la ligne la plus proche du clic jusqu'au premier élément rencontré."""
    e = model.ent(eid)
    if e is None or e["type"] != "line":
        raise SketchOpError("prolonger : cliquez près du bout d'une ligne")
    P = model.pts
    a, b = P[e["p1"]], P[e["p2"]]
    click = np.asarray(click, float)
    end_key = "p2" if np.linalg.norm(click - b) < np.linalg.norm(click - a) else "p1"
    fixed, moving = (a, b) if end_key == "p2" else (b, a)
    d = moving - fixed
    best = None
    for o in model.ents:
        if o["id"] == eid or o["type"] in ("point", "text"):
            continue
        cands = []
        if o["type"] == "line":
            r = _line_line(fixed, moving, P[o["p1"]], P[o["p2"]])
            if r is not None and -1e-9 <= r[1] <= 1 + 1e-9:
                cands.append(r[0])
        elif o["type"] in ("circle", "arc"):
            for t in _line_circle(fixed, moving, P[o["c"]], model.radius(o)):
                q = fixed + t * d
                if o["type"] == "circle" or _in_arc(model, o, q):
                    cands.append(t)
        for t in cands:
            if t > 1 + 1e-9 and (best is None or t < best[0]):
                best = (t, o)
    if best is None:
        raise SketchOpError("rien à atteindre dans le prolongement de cette ligne")
    q = fixed + best[0] * d
    old = e[end_key]
    if _usage(model, old) > 1:
        raise SketchOpError("ce bout est relié à un autre élément : il ne peut pas être prolongé")
    e[end_key] = _new_or_existing(model, q, best[1])
    if old != e[end_key] and _usage(model, old) == 0:
        model.delete(point_ids=[old])
    _drop_dims(model, eid)
    return "ligne prolongée"


# ================================================================== chanfrein 2D
def chamfer(model, pid: int, d1: float, d2: float | None = None) -> dict:
    """Coin entre deux lignes -> segment de chanfrein (distances d1, d2 le long de chaque ligne)."""
    d2 = d1 if d2 is None else d2
    lines = [e for e in model.ents if e["type"] == "line" and pid in (e["p1"], e["p2"])]
    if len(lines) != 2:
        raise SketchOpError("chanfrein : cliquez un coin où se rejoignent exactement deux lignes")
    P = model.pts
    o = P[pid]
    oth = [e["p2"] if e["p1"] == pid else e["p1"] for e in lines]
    L = [np.linalg.norm(P[x] - o) for x in oth]
    if d1 >= L[0] - 1e-9 or d2 >= L[1] - 1e-9:
        raise SketchOpError("chanfrein trop grand pour ces lignes")
    t1 = o + (P[oth[0]] - o) / L[0] * d1
    t2 = o + (P[oth[1]] - o) / L[1] * d2
    i1, i2 = model.add_point(t1), model.add_point(t2)
    for e, ni in zip(lines, (i1, i2)):
        if e["p1"] == pid:
            e["p1"] = ni
        else:
            e["p2"] = ni
    ch = model.add_line(i1, i2, lines[0]["construction"])
    model.cons = [k for k in model.cons if pid not in k["refs"]]
    model.pts.pop(pid, None)
    return ch


# ================================================================== décaler
def _chain(model, ents):
    """Ordonne des lignes / arcs reliés bout à bout -> (liste [(entité, inversée)], fermée)."""
    ents = list(ents)
    if not ents:
        raise SketchOpError("rien de sélectionné")
    ends = {}
    for e in ents:
        for k in ("p1", "p2"):
            ends.setdefault(e[k], []).append(e)
    start = next((p for p, es in ends.items() if len(es) == 1), ents[0]["p1"])
    order, used, node = [], set(), start
    while True:
        nxt = next((e for e in ends.get(node, []) if e["id"] not in used), None)
        if nxt is None:
            break
        used.add(nxt["id"])
        rev = nxt["p2"] == node
        order.append((nxt, rev))
        node = nxt["p1"] if rev else nxt["p2"]
    if len(used) != len(ents):
        raise SketchOpError("décaler : les éléments choisis doivent former une seule chaîne reliée bout à bout")
    return order, node == start


def offset(model, ent_ids, dist: float) -> list:
    """Copie décalée d'une chaîne (lignes, arcs) ou de cercles. dist > 0 : vers l'extérieur d'une boucle
    fermée (à gauche du sens de parcours pour une chaîne ouverte). Coins vifs recalculés exactement."""
    P = model.pts
    sel = [model.ent(i) for i in ent_ids if model.ent(i) is not None]
    made = []
    for c in [e for e in sel if e["type"] == "circle"]:
        r = c["r"] + dist
        if r <= 0:
            raise SketchOpError("décalage plus grand que le rayon")
        n = model.add_circle(c["c"], r, c["construction"])
        model.add_con("concentric", [c["id"], n["id"]])
        made.append(n)
    chain_ents = [e for e in sel if e["type"] in ("line", "arc")]
    if not chain_ents:
        if not made:
            raise SketchOpError("décaler : choisissez des lignes, arcs ou cercles")
        return made
    order, closed = _chain(model, chain_ents)
    # sens : extérieur d'une boucle fermée = à droite si la boucle tourne dans le sens trigo
    poly = np.vstack([model.polyline(e)[::-1] if rev else model.polyline(e) for e, rev in order])
    from .cad import _area
    side = -1.0 if (closed and _area(poly) > 0) else 1.0      # +1 = gauche
    k = side * dist
    pieces = []                                               # (type, données, sens) dans l'ordre de parcours
    for e, rev in order:
        a, b = (P[e["p2"]], P[e["p1"]]) if rev else (P[e["p1"]], P[e["p2"]])
        if e["type"] == "line":
            d = (b - a) / max(np.linalg.norm(b - a), 1e-30)
            n = np.array([-d[1], d[0]])
            pieces.append(("line", (a + k * n, b + k * n), e, rev))
        else:
            c = P[e["c"]]
            r = model.radius(e)
            ccw_travel = not rev                              # arc stocké en sens trigo de p1 vers p2
            # à gauche d'un parcours trigo = vers le centre
            r2 = r - k if ccw_travel else r + k
            if r2 <= 1e-9:
                raise SketchOpError("décalage plus grand que le rayon d'un arc")
            pieces.append(("arc", (c, r2, a, b), e, rev))
    # points de jonction
    def start_pt(pc):
        if pc[0] == "line":
            return pc[1][0]
        c, r2, a, _b = pc[1]
        return c + r2 * (a - c) / np.linalg.norm(a - c)

    def end_pt(pc):
        if pc[0] == "line":
            return pc[1][1]
        c, r2, _a, b = pc[1]
        return c + r2 * (b - c) / np.linalg.norm(b - c)

    joints = []
    n_p = len(pieces)
    rng = range(n_p) if closed else range(n_p - 1)
    for i in rng:
        p, q = pieces[i], pieces[(i + 1) % n_p]
        ep, sq = end_pt(p), start_pt(q)
        if np.linalg.norm(ep - sq) < 1e-7:
            joints.append(ep)
            continue
        cand = []
        if p[0] == "line" and q[0] == "line":
            r = _line_line(p[1][0], p[1][1], q[1][0], q[1][1])
            if r is not None:
                cand = [p[1][0] + r[0] * (p[1][1] - p[1][0])]
        elif p[0] == "line" or q[0] == "line":
            ln, ar = (p, q) if p[0] == "line" else (q, p)
            cand = [ln[1][0] + t * (ln[1][1] - ln[1][0]) for t in _line_circle(ln[1][0], ln[1][1], ar[1][0], ar[1][1])]
        else:
            cand = _circle_circle(p[1][0], p[1][1], q[1][0], q[1][1])
        joints.append(min(cand, key=lambda x: np.linalg.norm(x - (ep + sq) / 2)) if cand else (ep + sq) / 2)
    if closed:
        jid = [model.add_point(j) for j in joints]
        starts = [jid[i - 1] for i in range(n_p)]
        ends_ = jid
    else:
        jid = [model.add_point(j) for j in joints]
        starts = [model.add_point(start_pt(pieces[0]))] + jid
        ends_ = jid + [model.add_point(end_pt(pieces[-1]))]
    for (kind, data, src, rev), s_id, e_id in zip(pieces, starts, ends_):
        if kind == "line":
            ne = model.add_line(s_id, e_id, src["construction"])
            model.add_con("parallel", [src["id"], ne["id"]])
        else:                                   # arcs stockés en sens trigo : départ / arrivée selon le parcours
            ne = model.add_arc(src["c"], e_id, s_id, src["construction"]) if rev else \
                model.add_arc(src["c"], s_id, e_id, src["construction"])
        made.append(ne)
    return made


# ================================================================== symétrie, répétition
def mirror(model, ent_ids, axis_id: int) -> list:
    """Copie symétrique des éléments par rapport à la ligne axis_id (contraintes de symétrie ajoutées)."""
    P = model.pts
    ax = model.ent(axis_id)
    if ax is None or ax["type"] != "line":
        raise SketchOpError("l'axe de symétrie doit être une ligne")
    a, b = P[ax["p1"]], P[ax["p2"]]
    d = (b - a) / max(np.linalg.norm(b - a), 1e-30)

    def refl(q):
        v = q - a
        return a + 2 * (v @ d) * d - v

    pmap = {}

    def mp(pid):
        if pid not in pmap:
            q = P[pid]
            if abs(_cross(d, q - a)) < 1e-9:
                pmap[pid] = pid                          # point sur l'axe : partagé
            else:
                pmap[pid] = model.add_point(refl(q))
                model.add_con("symmetric", [pid, pmap[pid], axis_id])
        return pmap[pid]

    made = []
    for i in ent_ids:
        e = model.ent(i)
        if e is None or i == axis_id:
            continue
        t = e["type"]
        if t == "line":
            made.append(model.add_line(mp(e["p1"]), mp(e["p2"]), e["construction"]))
        elif t == "arc":
            made.append(model.add_arc(mp(e["c"]), mp(e["p2"]), mp(e["p1"]), e["construction"]))   # sens inversé
        elif t == "circle":
            n = model.add_circle(mp(e["c"]), e["r"], e["construction"])
            model.add_con("equal", [e["id"], n["id"]])
            made.append(n)
        elif t == "spline":
            pts = [mp(p) for p in e["pts"]]
            made.append(model.add_ent("spline", e["construction"], pts=pts, p1=pts[0], p2=pts[-1]))
        elif t == "ellipse":
            made.append(model.add_ent("ellipse", e["construction"], c=mp(e["c"]), p=mp(e["p"]), b=e["b"]))
        elif t == "point":
            made.append(model.add_ent("point", e["construction"], p=mp(e["p"])))
    if not made:
        raise SketchOpError("rien à copier (sélectionnez les éléments ET la ligne d'axe)")
    return made


def _copy_transformed(model, ent_ids, f):
    pmap = {}

    def mp(pid):
        if pid not in pmap:
            pmap[pid] = model.add_point(f(model.pts[pid]))
        return pmap[pid]

    made = []
    for i in ent_ids:
        e = model.ent(i)
        if e is None:
            continue
        t = e["type"]
        if t == "line":
            made.append(model.add_line(mp(e["p1"]), mp(e["p2"]), e["construction"]))
        elif t == "arc":
            made.append(model.add_arc(mp(e["c"]), mp(e["p1"]), mp(e["p2"]), e["construction"]))
        elif t == "circle":
            n = model.add_circle(mp(e["c"]), e["r"], e["construction"])
            model.add_con("equal", [e["id"], n["id"]])
            made.append(n)
        elif t == "spline":
            pts = [mp(p) for p in e["pts"]]
            made.append(model.add_ent("spline", e["construction"], pts=pts, p1=pts[0], p2=pts[-1]))
        elif t == "ellipse":
            made.append(model.add_ent("ellipse", e["construction"], c=mp(e["c"]), p=mp(e["p"]), b=e["b"]))
        elif t == "point":
            made.append(model.add_ent("point", e["construction"], p=mp(e["p"])))
        elif t == "text":
            made.append(model.add_ent("text", e["construction"], p=mp(e["p"]), text=e["text"],
                                      height=e.get("height", 10.0), font=e.get("font", "Segoe UI"),
                                      bold=e.get("bold", False), angle=e.get("angle", 0.0)))
    return made


def pattern_linear(model, ent_ids, count: int, dx: float, dy: float, count2: int = 1, dx2: float = 0.0,
                   dy2: float = 0.0) -> list:
    """Répétition en grille : count copies espacées de (dx, dy) [× count2 espacées de (dx2, dy2)]."""
    made = []
    for i in range(max(1, int(count))):
        for j in range(max(1, int(count2))):
            if i == 0 and j == 0:
                continue
            off = np.array([dx * i + dx2 * j, dy * i + dy2 * j])
            made += _copy_transformed(model, ent_ids, lambda q, off=off: q + off)
    return made


def pattern_circular(model, ent_ids, count: int, center, total_angle: float = 360.0) -> list:
    """count exemplaires (original compris) répartis sur total_angle autour de center."""
    c = np.asarray(center, float)
    n = max(2, int(count))
    step = np.radians(total_angle) / (n if abs(total_angle - 360) < 1e-9 else n - 1)
    made = []
    for i in range(1, n):
        a = step * i
        R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
        made += _copy_transformed(model, ent_ids, lambda q, R=R: c + R @ (q - c))
    return made


# ================================================================== projection d'une pièce (B-rep)
def project_shape(model, shape, plane, only_in_plane: bool = False, tol: float = 1e-4) -> int:
    """Ajoute les arêtes de la pièce, projetées sur le plan de l'esquisse, comme géométrie de référence FIXE
    (traits violets, construction, cotable). only_in_plane : seulement les arêtes posées sur le plan.
    Renvoie le nombre d'éléments ajoutés."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from .io import _static
    to_edge = _static(TopoDS, "Edge")
    n = plane.n / np.linalg.norm(plane.n)

    def pl(q):
        v = np.array([q.X(), q.Y(), q.Z()]) - plane.origin
        return np.array([v @ plane.u, v @ plane.v]), float(v @ n)

    seen, added = set(), 0
    ex = TopExp_Explorer(shape, TopAbs_EDGE)
    while ex.More():
        ed = to_edge(ex.Current())
        ex.Next()
        cv = BRepAdaptor_Curve(ed)
        t0, t1 = cv.FirstParameter(), cv.LastParameter()
        samples = [pl(cv.Value(t)) for t in np.linspace(t0, t1, 9)]
        if only_in_plane and any(abs(h) > tol for _, h in samples):
            continue
        q2 = np.array([s for s, _ in samples])
        if np.ptp(q2, axis=0).max() < 1e-6:
            continue                                     # arête vue de bout
        key = tuple(sorted(tuple(np.round(q, 5)) for q in (q2[0], q2[4], q2[-1])))
        if key in seen:
            continue
        seen.add(key)
        typ = cv.GetType()
        if typ == GeomAbs_Line:
            a, b = q2[0], q2[-1]
            _ref_line(model, a, b)
            added += 1
        elif typ == GeomAbs_Circle and abs(abs(np.array(
                [cv.Circle().Axis().Direction().X(), cv.Circle().Axis().Direction().Y(),
                 cv.Circle().Axis().Direction().Z()]) @ n) - 1) < 1e-6:
            c, _h = pl(cv.Circle().Location())
            r = cv.Circle().Radius()
            if abs(t1 - t0 - 2 * np.pi) < 1e-6:
                e = model.add_circle(_ref_point(model, c), r, True)
                e["ref"] = True
                e["lock_r"] = float(r)
            else:
                a, b, m = q2[0], q2[-1], q2[4]
                p1, p2 = (a, b) if _cross(a - c, m - c) > 0 or _cross(m - c, b - c) > 0 else (b, a)
                from .cad import SketchModel  # noqa: F401
                if not (((_ang(c, m) - _ang(c, p1)) % (2 * np.pi)) <= ((_ang(c, p2) - _ang(c, p1)) % (2 * np.pi))):
                    p1, p2 = p2, p1
                e = model.add_arc(_ref_point(model, c), _ref_point(model, p1), _ref_point(model, p2), True)
                e["ref"] = True
            added += 1
        else:                                            # autres courbes : polyligne fixe
            q = np.array([pl(cv.Value(t))[0] for t in np.linspace(t0, t1, 33)])
            for i in range(len(q) - 1):
                if np.linalg.norm(q[i + 1] - q[i]) > 1e-9:
                    _ref_line(model, q[i], q[i + 1])
            added += 1
    return added


def _ref_point(model, xy):
    pid = _point_at(model, np.asarray(xy, float))
    if pid is None:
        pid = model.add_point(xy)
    model.fixed_pts[pid] = np.asarray(xy, float).tolist()
    return pid


def _ref_line(model, a, b):
    e = model.add_line(_ref_point(model, a), _ref_point(model, b), True)
    e["ref"] = True
    return e
