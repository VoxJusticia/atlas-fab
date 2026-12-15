"""Moteur solide de l'atelier CAO (OpenCASCADE).

Une « pièce CAO » est un objet de la scène qui porte un **arbre de construction** (`obj.cad`) :

    cad = {"features": [fonction, …], "base": TopoDS_Shape | None}
    fonction = {"id", "kind", "name", "sketch" (uid de l'esquisse), "params", "op", "suppressed", "to_local"}

- kind : extrude | pocket | revolve | groove | hole (sur une esquisse) ; fillet | chamfer | shell | pattern
  (modificateurs : arêtes / faces repérées par un point dans le repère de la pièce, retrouvées au recalcul) ;
- exprs : {réglage: expression} liée aux variables de conception (voir params.py) ;
- op   : new (corps de départ) | add (union) | cut (enlèvement) | common (intersection) ;
- to_local : matrice 4×4 monde -> repère de la pièce au moment où la fonction a été créée (la pièce peut être
  déplacée ensuite : ses fonctions restent attachées à elle) ;
- base : solide de départ (STEP importé) sur lequel s'empilent les fonctions.

`rebuild` rejoue toutes les fonctions dans l'ordre à partir des esquisses ACTUELLES : modifier une cote
d'esquisse ou un réglage de fonction recalcule toute la pièce. Les profils sont construits en arêtes exactes
(lignes, arcs, cercles, ellipses, splines), le solide obtenu est exact (export STEP natif)."""
from __future__ import annotations

import copy
import itertools

import numpy as np

from .io import _static

OPS = {"new": "Nouveau corps", "add": "Ajouter", "cut": "Enlever", "common": "Intersection"}
_fid = itertools.count(1)


# ================================================================== conversions
def _gp_pnt(p):
    from OCP.gp import gp_Pnt
    return gp_Pnt(float(p[0]), float(p[1]), float(p[2]))


def _gp_dir(d):
    from OCP.gp import gp_Dir
    return gp_Dir(float(d[0]), float(d[1]), float(d[2]))


def _w(plane, xy):
    """Point 2D de l'esquisse -> point 3D monde."""
    return plane.origin + float(xy[0]) * plane.u + float(xy[1]) * plane.v


def _normal(plane):
    n = np.cross(plane.u, plane.v)
    return n / np.linalg.norm(n)


def _trsf(m):
    from OCP.gp import gp_Trsf
    m = np.asarray(m, float)
    t = gp_Trsf()
    t.SetValues(*m[0, :4], *m[1, :4], *m[2, :4])
    return t


def transform(shape, m):
    if m is None or np.allclose(np.asarray(m, float), np.eye(4)):
        return shape
    from .io import transform_brep
    return transform_brep(shape, np.asarray(m, float))


# ================================================================== arêtes exactes
def _harray(kind: str):
    """Tableau de points OpenCASCADE (le nom de la classe dépend de la version d'OCP)."""
    try:
        from OCP.OCP import collections as C
        return C.HArray1_gp_Pnt2d if kind == "2d" else C.HArray1_gp_Pnt
    except ImportError:
        import OCP.TColgp as T
        return T.TColgp_HArray1OfPnt2d if kind == "2d" else T.TColgp_HArray1OfPnt


def spline2d(points, samples: int = 0):
    """Interpolation (OpenCASCADE) passant par les points 2D ; renvoie la courbe et, si samples, des points."""
    from OCP.Geom2dAPI import Geom2dAPI_Interpolate
    from OCP.gp import gp_Pnt2d
    P = np.asarray(points, float)
    periodic = len(P) > 3 and np.linalg.norm(P[0] - P[-1]) < 1e-9
    if periodic:
        P = P[:-1]
    arr = _harray("2d")(1, len(P))
    for i, (x, y) in enumerate(P, start=1):
        arr.SetValue(i, gp_Pnt2d(float(x), float(y)))
    it = Geom2dAPI_Interpolate(arr, periodic, 1e-7)
    it.Perform()
    c = it.Curve()
    if not samples:
        return c, None
    t0, t1 = c.FirstParameter(), c.LastParameter()
    out = np.array([(lambda q: (q.X(), q.Y()))(c.Value(t)) for t in np.linspace(t0, t1, samples)])
    if periodic:
        out[-1] = out[0]
    return c, out


def _edges(model, e, plane):
    """Arêtes OpenCASCADE (monde) d'une entité d'esquisse."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Ax2, gp_Circ, gp_Elips
    P = model.pts
    t = e["type"]
    n = _normal(plane)
    if t == "line":
        return [BRepBuilderAPI_MakeEdge(_gp_pnt(_w(plane, P[e["p1"]])), _gp_pnt(_w(plane, P[e["p2"]]))).Edge()]
    if t == "arc":
        a0, sw = model.arc_angles(e)
        r = model.radius(e)
        c = P[e["c"]]
        mid = c + r * np.array([np.cos(a0 + sw / 2), np.sin(a0 + sw / 2)])
        arc = GC_MakeArcOfCircle(_gp_pnt(_w(plane, P[e["p1"]])), _gp_pnt(_w(plane, mid)),
                                 _gp_pnt(_w(plane, P[e["p2"]]))).Value()
        return [BRepBuilderAPI_MakeEdge(arc).Edge()]
    if t == "circle":
        ax = gp_Ax2(_gp_pnt(_w(plane, P[e["c"]])), _gp_dir(n), _gp_dir(plane.u))
        return [BRepBuilderAPI_MakeEdge(gp_Circ(ax, float(e["r"]))).Edge()]
    if t == "ellipse":
        c, p = P[e["c"]], P[e["p"]]
        a = float(np.linalg.norm(p - c))
        b = float(e["b"])
        d2 = (p - c) / max(a, 1e-12)
        if b > a:                                  # OpenCASCADE : grand rayon d'abord
            a, b = b, a
            d2 = np.array([-d2[1], d2[0]])
        xd = d2[0] * plane.u + d2[1] * plane.v
        ax = gp_Ax2(_gp_pnt(_w(plane, c)), _gp_dir(n), _gp_dir(xd))
        return [BRepBuilderAPI_MakeEdge(gp_Elips(ax, a, b)).Edge()]
    if t == "spline":
        from OCP.GeomAPI import GeomAPI_Interpolate
        ids = list(e["pts"])
        periodic = len(ids) > 3 and ids[0] == ids[-1]
        if periodic:
            ids = ids[:-1]
        pts = [_w(plane, P[i]) for i in ids]
        arr = _harray("3d")(1, len(pts))
        for i, q in enumerate(pts, start=1):
            arr.SetValue(i, _gp_pnt(q))
        it = GeomAPI_Interpolate(arr, periodic, 1e-7)
        it.Perform()
        return [BRepBuilderAPI_MakeEdge(it.Curve()).Edge()]
    raise ValueError(f"élément « {t} » non utilisable dans un profil")


def _polygon_wire(poly2d, plane):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    mp = BRepBuilderAPI_MakePolygon()
    Q = np.asarray(poly2d, float)
    keep = np.r_[True, np.linalg.norm(np.diff(Q, axis=0), axis=1) > 1e-9]
    for q in Q[keep]:
        mp.Add(_gp_pnt(_w(plane, q)))
    mp.Close()
    return mp.Wire()


def _wire(edges):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire
    mw = BRepBuilderAPI_MakeWire()
    for ed in edges:
        mw.Add(ed)
    if not mw.IsDone():
        raise ValueError("contour non fermé (extrémités disjointes)")
    return mw.Wire()


# ================================================================== profils -> faces
def profile_loops(model, plane):
    """[(polygone 2D, constructeur de fil 3D)] des boucles fermées de l'esquisse (même règle que
    SketchModel.profiles)."""
    loops = []
    for e in model.ents:
        if e["construction"]:
            continue
        t = e["type"]
        if t in ("circle", "ellipse"):
            loops.append((model.polyline(e)[:-1], lambda e=e: _wire(_edges(model, e, plane))))
        elif t == "contour":
            poly = model.polyline(e)[:-1]
            loops.append((poly, lambda poly=poly: _polygon_wire(poly, plane)))
        elif t == "text":
            for poly in model.text_polys(e):
                loops.append((poly, lambda poly=poly: _polygon_wire(poly, plane)))
    edges = [e for e in model.ents if e["type"] in ("line", "arc", "spline") and not e["construction"]]
    for auto in (False, True):
        found, edges = model._loops(edges, auto_merge=auto, with_ents=True)
        for poly, ents in found:
            loops.append((poly, lambda ents=ents: _wire([ed for x in ents for ed in _edges(model, x, plane)])))
    return loops


def _depths(polys):
    import manifold3d as m3
    from .cad import _area
    cs = []
    for p in polys:
        p = np.asarray(p, float)
        if _area(p) < 0:
            p = p[::-1]
        cs.append(m3.CrossSection([p], m3.FillRule.NonZero))
    areas = [c.area() for c in cs]
    inside = [[j for j, cj in enumerate(cs) if j != i and areas[j] > areas[i]
               and (ci - cj).area() < 1e-9 * max(areas[i], 1e-12) + 1e-9] for i, ci in enumerate(cs)]
    return [len(x) for x in inside], inside


def profile_faces(sketch) -> list:
    """Faces planes (monde) du profil : une boucle contenue dans une autre est un trou (île dans un trou =
    pleine…), les boucles qui se chevauchent seulement se réunissent (à l'extrusion)."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    loops = profile_loops(sketch.model, sketch.plane)
    if not loops:
        raise ValueError("L'esquisse n'a aucun profil fermé.")
    depth, inside = _depths([p for p, _ in loops])
    wires = [build() for _, build in loops]
    faces = []
    for i, d in enumerate(depth):
        if d % 2:
            continue
        mf = BRepBuilderAPI_MakeFace(wires[i], True)
        if not mf.IsDone():
            raise ValueError("profil impossible à remplir (contour qui se recoupe ?)")
        face = mf.Face()
        for j, dj in enumerate(depth):
            if dj == d + 1 and i in inside[j]:
                hole = BRepBuilderAPI_MakeFace(wires[j], True).Face()
                face = BRepAlgoAPI_Cut(face, hole).Shape()
        faces.append(face)
    return faces


# ================================================================== fonctions -> solide outil (monde)
def _fuse_all(shapes):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    out = shapes[0]
    for s in shapes[1:]:
        out = BRepAlgoAPI_Fuse(out, s).Shape()
    return out


def _prism(face, vec):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Vec
    return BRepPrimAPI_MakePrism(face, gp_Vec(*map(float, vec)), True).Shape()


def _draft(solid, plane_pt, n, angle_deg):
    """Dépouille des faces latérales (le haut rétrécit si angle > 0), plan neutre = plan de l'esquisse."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepOffsetAPI import BRepOffsetAPI_DraftAngle
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pln
    to_face = _static(TopoDS, "Face")
    dr = BRepOffsetAPI_DraftAngle(solid)
    neutral = gp_Pln(_gp_pnt(plane_pt), _gp_dir(n))
    ex = TopExp_Explorer(solid, TopAbs_FACE)
    while ex.More():
        f = to_face(ex.Current())
        s = BRepAdaptor_Surface(f)
        lateral = True
        if s.GetType() == GeomAbs_Plane:
            fn = s.Plane().Axis().Direction()
            lateral = abs(fn.X() * n[0] + fn.Y() * n[1] + fn.Z() * n[2]) < 0.999
        if lateral:
            dr.Add(f, _gp_dir(n), np.radians(float(angle_deg)), neutral)
            if not dr.AddDone():
                raise ValueError("dépouille impossible sur ce profil")
        ex.Next()
    dr.Build()
    if not dr.IsDone():
        raise ValueError("dépouille impossible sur ce profil")
    return dr.Shape()


def tool_shape(sketch, kind: str, p: dict, through_len: float | None = None):
    """Solide (monde) de la fonction, avant combinaison avec la pièce."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1
    from .sketch import EXTRUDE_DIRS
    faces = profile_faces(sketch)
    pl = sketch.plane
    n = _normal(pl)
    if kind in ("extrude", "pocket"):
        d = float(p.get("distance", 10.0))
        direction = p.get("direction", EXTRUDE_DIRS[0 if kind == "extrude" else 1])
        if p.get("through"):
            d = float(through_len or p.get("through_len") or 1e4)
            direction = EXTRUDE_DIRS[2]
        if d <= 0:
            raise ValueError("La distance doit être positive.")
        off = float(p.get("offset", 0.0))
        taper = float(p.get("taper", 0.0))
        parts = []
        if p.get("two_sides") and float(p.get("distance2", 0)) > 0 and not p.get("through"):
            spans = [(off, d), (off, -float(p["distance2"]))]
        elif direction == EXTRUDE_DIRS[1]:
            spans = [(off, -d)]
        elif direction == EXTRUDE_DIRS[2]:
            spans = [(off - d / 2, d)]
        else:
            spans = [(off, d)]
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.gp import gp_Trsf, gp_Vec
        for start, length in spans:
            for f in faces:
                if abs(start) > 1e-12:
                    t = gp_Trsf()
                    t.SetTranslation(gp_Vec(*map(float, n * start)))
                    f = BRepBuilderAPI_Transform(f, t, True).Shape()
                s = _prism(f, n * length)
                if taper:
                    s = _draft(s, pl.origin + n * start, n * np.sign(length), taper)
                parts.append(s)
        return _fuse_all(parts)
    # révolution : axe = ligne de l'esquisse (id) ou axe du repère
    axis = p.get("axis", "v")
    m = sketch.model
    if isinstance(axis, (int, np.integer)) and m.ent(int(axis)) is not None:
        e = m.ent(int(axis))
        a, b = m.pts[e["p1"]], m.pts[e["p2"]]
    elif axis == "h":
        a, b = np.zeros(2), np.array([1.0, 0])
    else:
        a, b = np.zeros(2), np.array([0, 1.0])
    d2 = (b - a) / max(np.linalg.norm(b - a), 1e-12)
    ax = gp_Ax1(_gp_pnt(_w(pl, a)), _gp_dir(d2[0] * pl.u + d2[1] * pl.v))
    ang = np.radians(float(p.get("angle", 360.0)))
    parts = []
    for f in faces:
        rv = BRepPrimAPI_MakeRevol(f, ax, ang, True)
        if not rv.IsDone():
            raise ValueError("révolution impossible (le profil traverse l'axe ?)")
        parts.append(rv.Shape())
    return _fuse_all(parts)


# ================================================================== combinaisons, contrôle
def _combine(body, tool, op):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    if op == "new" or body is None:
        if op in ("cut", "common"):
            raise ValueError("rien à enlever : cette fonction est la première de la pièce")
        return tool
    algo = {"add": BRepAlgoAPI_Fuse, "cut": BRepAlgoAPI_Cut, "common": BRepAlgoAPI_Common}[op](body, tool)
    if not algo.IsDone():
        raise ValueError("opération booléenne impossible")
    return algo.Shape()


def clean(shape):
    """Fusionne les faces coplanaires / cocylindriques issues des booléens (arêtes parasites)."""
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    try:
        u = ShapeUpgrade_UnifySameDomain(shape, True, True, True)
        u.Build()
        return u.Shape()
    except Exception:  # noqa: BLE001
        return shape


def volume(shape) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    _static(BRepGProp, "VolumeProperties")(shape, g)
    return float(g.Mass())


def is_empty(shape) -> bool:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    return shape is None or not TopExp_Explorer(shape, TopAbs_FACE).More()


def bbox_diag(shape) -> float:
    from OCP.BRepBndLib import BRepBndLib
    from OCP.Bnd import Bnd_Box
    box = Bnd_Box()
    _static(BRepBndLib, "Add")(shape, box)
    lo, hi = box.CornerMin(), box.CornerMax()
    return float(np.linalg.norm([hi.X() - lo.X(), hi.Y() - lo.Y(), hi.Z() - lo.Z()]))


# ================================================================== arbre
def new_feature(kind: str, name: str, sketch_uid: str | None, params: dict, op: str, to_local=None) -> dict:
    return dict(id=__import__("uuid").uuid4().hex[:10], kind=kind, name=name, sketch=sketch_uid, params=dict(params), op=op,
                suppressed=False, to_local=None if to_local is None else np.asarray(to_local, float).tolist())


def copy_cad(cad: dict | None) -> dict | None:
    if cad is None:
        return None
    return dict(base=cad.get("base"), features=copy.deepcopy(cad.get("features", [])))


def through_length(body, sketch) -> float:
    d = bbox_diag(body) if body is not None and not is_empty(body) else 0.0
    return 2 * d + 2 * float(np.linalg.norm(sketch.plane.origin)) + 100.0


INT_PARAMS = ("count", "count2")
SKETCH_KINDS = ("extrude", "pocket", "revolve", "groove", "hole")
MODIFIER_KINDS = ("fillet", "chamfer", "shell", "pattern")
KIND_NAMES = {"extrude": "Extrusion", "pocket": "Poche", "revolve": "Révolution", "groove": "Rainure",
              "hole": "Perçage", "fillet": "Congé", "chamfer": "Chanfrein", "shell": "Coque",
              "pattern": "Répétition"}


def feature_tool(f: dict, sketches: dict, body=None):
    """Solide outil (repère de la pièce) d'une fonction de l'arbre."""
    sk = sketches.get(f.get("sketch"))
    if sk is None:
        raise ValueError("son esquisse a été supprimée")
    p = f["params"]
    if f["kind"] == "hole":
        tool = hole_tool(sk, p, through_length(body, sk))
    else:
        tool = tool_shape(sk, f["kind"], p, through_length(body, sk) if p.get("through") else None)
    return transform(tool, f.get("to_local"))


def resolve_exprs(cad: dict, values: dict) -> list:
    """Remplace les réglages liés à une expression (f["exprs"] = {réglage: "L/2"}) par leur valeur.
    Renvoie les erreurs [(fonction, réglage, message)]."""
    from .params import ExprError, evaluate
    errors = []
    for f in cad.get("features", []):
        for k, ex in (f.get("exprs") or {}).items():
            try:
                v = evaluate(ex, values)
                f["params"][k] = int(round(v)) if k in INT_PARAMS else v
            except ExprError as exc:
                errors.append((f["name"], k, str(exc)))
    return errors


def rebuild(cad: dict, sketches: dict, upto: int | None = None, values: dict | None = None):
    """Rejoue l'arbre. Renvoie (solide, états) ; états[i] = "ok" | "désactivée" | message d'erreur |
    "non recalculée" (après une erreur). Le solide est celui obtenu avant la première erreur."""
    if values is not None:
        resolve_exprs(cad, values)
    body = cad.get("base")
    states = []
    failed = False
    tools = {}                                    # id -> (outil, op) : pour les répétitions
    feats = cad.get("features", [])
    for i, f in enumerate(feats):
        if upto is not None and i >= upto:
            states.append("non recalculée")
            continue
        if failed:
            states.append("non recalculée")
            continue
        if f.get("suppressed"):
            states.append("désactivée")
            continue
        try:
            from .cancel import checkpoint
            checkpoint()
            kind = f["kind"]
            if kind in MODIFIER_KINDS:
                if body is None or is_empty(body):
                    raise ValueError("il faut d'abord un corps")
                out = apply_modifier(body, f, tools)
            else:
                tool = feature_tool(f, sketches, body)
                op = "cut" if kind == "hole" else f["op"]
                tools[f["id"]] = (tool, op)
                out = _combine(body, tool, op)
            if is_empty(out):
                raise ValueError("le résultat est vide (l'esquisse ne touche pas la pièce ?)")
            body = clean(out)
            states.append("ok")
        except Exception as exc:  # noqa: BLE001
            msg = str(exc) or exc.__class__.__name__
            states.append(f"erreur : {msg}")
            failed = True
    if body is None or is_empty(body):
        raise ValueError("la pièce est vide : " + next((s for s in states if s.startswith("erreur")),
                                                         "aucune fonction active"))
    return body, states


# ================================================================== perçages
THREADS = {   # filetage : (pas, Ø perçage avant taraudage, Ø passage moyen, lamage CHC Ø × prof., fraisure Ø)
    "M2": (0.4, 1.6, 2.4, (4.3, 2.2), 4.4), "M2.5": (0.45, 2.05, 2.9, (5.0, 2.7), 5.5),
    "M3": (0.5, 2.5, 3.4, (6.5, 3.4), 6.3), "M4": (0.7, 3.3, 4.5, (8.0, 4.4), 8.4),
    "M5": (0.8, 4.2, 5.5, (10.0, 5.4), 10.4), "M6": (1.0, 5.0, 6.6, (11.0, 6.4), 12.4),
    "M8": (1.25, 6.8, 9.0, (15.0, 8.6), 16.4), "M10": (1.5, 8.5, 11.0, (18.0, 10.8), 20.4),
    "M12": (1.75, 10.2, 13.5, (20.0, 13.0), 24.4), "M16": (2.0, 14.0, 17.5, (26.0, 17.5), 32.4),
    "M20": (2.5, 17.5, 22.0, (33.0, 21.5), 40.4),
}
HOLE_TYPES = ["Simple", "Lamage", "Fraisage", "Taraudé"]


def hole_points(sketch) -> list:
    """Centres des perçages : points de l'esquisse (hors construction), sinon centres des cercles."""
    m = sketch.model
    pts = [m.pts[e["p"]] for e in m.ents if e["type"] == "point" and not e["construction"]]
    if not pts:
        pts = [m.pts[e["c"]] for e in m.ents if e["type"] == "circle" and not e["construction"]]
    return [np.asarray(q, float) for q in pts]


def hole_tool(sketch, p: dict, through_len: float):
    """Solide enlevé par un perçage (tous les points de l'esquisse), dans le repère monde de l'esquisse.
    p : type, diameter, depth, through, tip (pointe de foret 118°), cb_d / cb_depth (lamage),
    cs_d / cs_angle (fraisage), reverse (sens : par défaut dans la matière, contre la normale)."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2
    pts = hole_points(sketch)
    if not pts:
        raise ValueError("l'esquisse du perçage ne contient aucun point (placez des points aux centres)")
    n = _normal(sketch.plane)
    d = n if p.get("reverse") else -n
    r = float(p.get("diameter", 5.0)) / 2
    if r <= 0:
        raise ValueError("diamètre nul")
    typ = p.get("type", "Simple")
    through = bool(p.get("through"))
    depth = float(through_len if through else p.get("depth", 10.0))
    if depth <= 0:
        raise ValueError("profondeur nulle")
    parts = []
    for q in pts:
        c = _w(sketch.plane, q)
        top = 0.0
        sub = []
        if typ == "Lamage":
            rc, hc = float(p.get("cb_d", 2 * r + 4)) / 2, float(p.get("cb_depth", 3.0))
            if rc <= r or hc <= 0:
                raise ValueError("lamage : diamètre plus grand que le perçage et profondeur > 0")
            sub.append(BRepPrimAPI_MakeCylinder(gp_Ax2(_gp_pnt(c), _gp_dir(d)), rc, hc).Shape())
        elif typ == "Fraisage":
            rk = float(p.get("cs_d", 2 * r + 4)) / 2
            ang = np.radians(float(p.get("cs_angle", 90.0)) / 2)
            if rk <= r:
                raise ValueError("fraisure : diamètre plus grand que le perçage")
            hk = (rk - r) / np.tan(ang)
            sub.append(BRepPrimAPI_MakeCone(gp_Ax2(_gp_pnt(c), _gp_dir(d)), rk, r, hk).Shape())
        sub.append(BRepPrimAPI_MakeCylinder(gp_Ax2(_gp_pnt(c + top * d), _gp_dir(d)), r, depth).Shape())
        if p.get("tip", True) and not through:
            ht = r / np.tan(np.radians(59.0))
            sub.append(BRepPrimAPI_MakeCone(gp_Ax2(_gp_pnt(c + depth * d), _gp_dir(d)), r, 0.0, ht).Shape())
        parts += sub
    return _fuse_all(parts)


def hole_label(p: dict) -> str:
    t = p.get("type", "Simple")
    s = f"Ø{p.get('diameter', 0):g}"
    if t == "Taraudé" and p.get("thread"):
        s = f"{p['thread']} taraudé (Ø{p.get('diameter', 0):g})"
    elif t == "Lamage":
        s += f", lamage Ø{p.get('cb_d', 0):g} × {p.get('cb_depth', 0):g}"
    elif t == "Fraisage":
        s += f", fraisure Ø{p.get('cs_d', 0):g} à {p.get('cs_angle', 90):g}°"
    return s + (", traversant" if p.get("through") else f", prof. {p.get('depth', 0):g}")


# ================================================================== arêtes / faces de référence
def _occ_coll(kind: str):
    """Listes / tables de formes OpenCASCADE (le nom de la classe dépend de la version d'OCP)."""
    try:
        import OCP.TopTools as T
        return getattr(T, "TopTools_IndexedMapOfShape" if kind == "IndexedMap" else "TopTools_ListOfShape")
    except (ImportError, AttributeError):
        import OCP.OCP.collections as C
        for n in ((f"{kind}_TopoDS_Shape_TopTools_ShapeMapHasher", f"{kind}_TopoDS_Shape") if kind == "IndexedMap"
                  else ("List_TopoDS_Shape",)):
            if hasattr(C, n):
                return getattr(C, n)
        raise


def _sub_shapes(shape, kind):
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    m = _occ_coll("IndexedMap")()
    _static(TopExp, "MapShapes")(shape, TopAbs_EDGE if kind == "edge" else TopAbs_FACE, m)
    cast = _static(TopoDS, "Edge" if kind == "edge" else "Face")
    return [cast(m.FindKey(i)) for i in range(1, m.Extent() + 1)]


def _dist(a, b) -> float:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    d = BRepExtrema_DistShapeShape(a, b)
    return float(d.Value()) if d.IsDone() else 1e30


def _vertex(p):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    return BRepBuilderAPI_MakeVertex(_gp_pnt(p)).Vertex()


def edge_mid(edge) -> np.ndarray:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    c = BRepAdaptor_Curve(edge)
    q = c.Value((c.FirstParameter() + c.LastParameter()) / 2)
    return np.array([q.X(), q.Y(), q.Z()])


def edge_polyline(edge, n: int = 24) -> np.ndarray:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    c = BRepAdaptor_Curve(edge)
    return np.array([(lambda q: (q.X(), q.Y(), q.Z()))(c.Value(t))
                     for t in np.linspace(c.FirstParameter(), c.LastParameter(), n)])


def nearest(shape, point, kind: str):
    """(sous-forme la plus proche du point, distance)."""
    v = _vertex(point)
    best, bd = None, 1e30
    for s in _sub_shapes(shape, kind):
        d = _dist(v, s)
        if d < bd:
            best, bd = s, d
    return best, bd


def face_point_normal(face, near) -> tuple:
    """Point de la face le plus proche de `near` et normale extérieure en ce point."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.TopAbs import TopAbs_REVERSED
    d = BRepExtrema_DistShapeShape(_vertex(near), face)
    q = d.PointOnShape2(1)
    u, v = 0.0, 0.0
    try:
        d.ParOnFaceS2(1, u, v)
    except Exception:  # noqa: BLE001
        pass
    sa = BRepAdaptor_Surface(face)
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.BRep import BRep_Tool
    pr = GeomAPI_ProjectPointOnSurf(q, _static(BRep_Tool, "Surface")(face))
    u, v = pr.LowerDistanceParameters() if pr.NbPoints() else (sa.FirstUParameter(), sa.FirstVParameter())
    props = BRepLProp_SLProps(sa, u, v, 1, 1e-6)
    nn = props.Normal() if props.IsNormalDefined() else None
    n = np.array([nn.X(), nn.Y(), nn.Z()]) if nn is not None else np.zeros(3)
    if face.Orientation() == TopAbs_REVERSED:
        n = -n
    return np.array([q.X(), q.Y(), q.Z()]), n


def _match_tol(body) -> float:
    return max(2.0, 0.02 * bbox_diag(body))


def _bbox(shape):
    from OCP.BRepBndLib import BRepBndLib
    from OCP.Bnd import Bnd_Box
    box = Bnd_Box()
    _static(BRepBndLib, "Add")(shape, box)
    lo, hi = box.CornerMin(), box.CornerMax()
    lo, hi = np.array([lo.X(), lo.Y(), lo.Z()]), np.array([hi.X(), hi.Y(), hi.Z()])
    return lo, np.maximum(hi - lo, 1e-9)


def _curve_info(edge):
    """(type, direction) : direction de la ligne, ou axe du cercle / de l'ellipse ; None sinon."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Line
    c = BRepAdaptor_Curve(edge)
    t = c.GetType()
    d = None
    if t == GeomAbs_Line:
        q = c.Line().Direction()
        d = np.array([q.X(), q.Y(), q.Z()])
    elif t == GeomAbs_Circle:
        q = c.Circle().Axis().Direction()
        d = np.array([q.X(), q.Y(), q.Z()])
    elif t == GeomAbs_Ellipse:
        q = c.Ellipse().Axis().Direction()
        d = np.array([q.X(), q.Y(), q.Z()])
    return int(t), d


def _edge_faces(body, edge, faces=None):
    faces = faces if faces is not None else _sub_shapes(body, "face")
    return [f for f in faces if any(e.IsSame(edge) for e in _sub_shapes(f, "edge"))]


def edge_signature(body, edge) -> dict:
    """Description d'une arête qui survit aux changements de cotes : type de courbe, direction, normales des
    deux faces voisines, position relative dans la boîte englobante de la pièce."""
    lo, size = _bbox(body)
    mid = edge_mid(edge)
    typ, d = _curve_info(edge)
    normals = []
    for f in _edge_faces(body, edge):
        _q, n = face_point_normal(f, mid)
        if np.linalg.norm(n) > 0:
            normals.append(np.round(n, 6).tolist())
    return dict(mid=mid.tolist(), rel=((mid - lo) / size).tolist(), type=typ,
                dir=None if d is None else d.tolist(), normals=normals)


def _sig_match(sig, body, edge, faces) -> bool:
    typ, d = _curve_info(edge)
    if typ != sig.get("type"):
        return False
    if sig.get("dir") is not None and (d is None or abs(np.dot(d, sig["dir"])) < 0.995):
        return False
    ns = sig.get("normals") or []
    if ns:
        mid = edge_mid(edge)
        cand = []
        for f in _edge_faces(body, edge, faces):
            _q, n = face_point_normal(f, mid)
            cand.append(n)
        if len(cand) != len(ns):
            return False
        for n0 in ns:
            if not any(np.dot(n0, n) > 0.99 for n in cand):
                return False
    return True


def find_edges(body, refs: list) -> list:
    """Retrouve les arêtes choisies dans le corps recalculé. ref = signature (dict) ou ancien point [x, y, z]."""
    out = []
    tol = _match_tol(body)
    lo, size = _bbox(body)
    edges = faces = None
    for i, r in enumerate(refs):
        if isinstance(r, dict):
            edges = edges if edges is not None else _sub_shapes(body, "edge")
            faces = faces if faces is not None else _sub_shapes(body, "face")
            rel0, mid0 = np.asarray(r["rel"], float), np.asarray(r["mid"], float)
            diag = float(np.linalg.norm(size))
            best, bs = None, 1e30
            for e in edges:
                m = edge_mid(e)
                score = float(np.linalg.norm((m - lo) / size - rel0)) + 0.2 * float(np.linalg.norm(m - mid0)) / diag
                if score < bs and _sig_match(r, body, e, faces):
                    best, bs = e, score
            if best is None:
                e, d = nearest(body, mid0, "edge")
                if e is None or d > tol:
                    raise ValueError(f"arête n° {i + 1} introuvable (la pièce a trop changé : resélectionnez-la)")
                best = e
            out.append(best)
        else:
            e, d = nearest(body, r, "edge")
            if e is None or d > tol:
                raise ValueError(f"arête n° {i + 1} introuvable (la pièce a trop changé : resélectionnez-la)")
            out.append(e)
    return out


def _face_center(face) -> np.ndarray:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    _static(BRepGProp, "SurfaceProperties")(face, g)
    c = g.CentreOfMass()
    return np.array([c.X(), c.Y(), c.Z()])


def _face_type(face) -> int:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    return int(BRepAdaptor_Surface(face).GetType())


def face_signature(body, face, near=None) -> dict:
    lo, size = _bbox(body)
    c = _face_center(face)
    pt, n = face_point_normal(face, c if near is None else near)
    return dict(p=pt.tolist(), n=n.tolist(), c=c.tolist(), rel=((c - lo) / size).tolist(), type=_face_type(face))


def find_faces(body, refs: list) -> list:
    out = []
    tol = _match_tol(body)
    lo, size = _bbox(body)
    diag = float(np.linalg.norm(size))
    faces = _sub_shapes(body, "face")
    for i, r in enumerate(refs):
        pt, n0 = np.asarray(r["p"], float), np.asarray(r.get("n", (0, 0, 0)), float)
        best, bs = None, 1e30
        if "rel" in r:                                       # signature : type, normale, position relative
            rel0 = np.asarray(r["rel"], float)
            for f in faces:
                if _face_type(f) != r.get("type"):
                    continue
                c = _face_center(f)
                _q, n = face_point_normal(f, c)
                if np.linalg.norm(n0) > 0 and n @ n0 < 0.99:
                    continue
                score = float(np.linalg.norm((c - lo) / size - rel0)) + \
                    0.2 * float(np.linalg.norm(c - np.asarray(r.get("c", c)))) / diag
                if score < bs:
                    best, bs = f, score
        if best is None:                                     # ancien format, ou rien de semblable : le plus proche
            v = _vertex(pt)
            for f in faces:
                d = _dist(v, f)
                if d <= tol:
                    if np.linalg.norm(n0) > 0:
                        _q, n = face_point_normal(f, pt)
                        d += 0.0 if n @ n0 > 0.5 else tol * 10
                    if d < bs:
                        best, bs = f, d
            if best is None or bs > tol:
                raise ValueError(f"face n° {i + 1} introuvable (la pièce a trop changé : resélectionnez-la)")
        out.append(best)
    return out


# ================================================================== congés, chanfreins, coque, répétitions
def _solid_of(shape):
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    ex = TopExp_Explorer(shape, TopAbs_SOLID)
    sols = []
    while ex.More():
        sols.append(_static(TopoDS, "Solid")(ex.Current()))
        ex.Next()
    return sols[0] if len(sols) == 1 else shape


def apply_modifier(body, f: dict, tools: dict):
    p = f["params"]
    kind = f["kind"]
    if kind in ("fillet", "chamfer"):
        from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
        edges = _sub_shapes(body, "edge") if p.get("all_edges") else find_edges(body, p.get("edges", []))
        if not edges:
            raise ValueError("aucune arête choisie")
        size = float(p.get("radius" if kind == "fillet" else "distance", 1.0))
        if size <= 0:
            raise ValueError("taille nulle")
        mk = BRepFilletAPI_MakeFillet(body) if kind == "fillet" else BRepFilletAPI_MakeChamfer(body)
        for e in edges:
            mk.Add(size, e)
        try:
            mk.Build()
            ok = mk.IsDone()
        except Exception:  # noqa: BLE001
            ok = False
        if not ok:
            raise ValueError(f"{'rayon' if kind == 'fillet' else 'distance'} de {size:g} mm impossible sur ces "
                             "arêtes (trop grand pour les faces voisines ?)")
        return mk.Shape()
    if kind == "shell":
        from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
        t = float(p.get("thickness", 2.0))
        if t <= 0:
            raise ValueError("épaisseur nulle")
        faces = find_faces(body, p.get("faces", []))
        lst = _occ_coll("List")()
        for fc in faces:
            lst.Append(fc)
        mk = BRepOffsetAPI_MakeThickSolid()
        mk.MakeThickSolidByJoin(_solid_of(body), lst, t if p.get("outside") else -t, 1e-3)
        try:
            mk.Build()
            ok = mk.IsDone()
        except Exception:  # noqa: BLE001
            ok = False
        if not ok:
            raise ValueError(f"coque de {t:g} mm impossible (épaisseur trop grande pour un rayon ou un détail ?)")
        return mk.Shape()
    if kind == "pattern":
        mats = pattern_matrices(p)
        if not mats:
            raise ValueError("répétition vide (nombre ≥ 2)")
        out = body
        if p.get("whole_body"):
            copies = [_transform_any(body, m) for m in mats]
            for c in copies:
                out = _combine(out, c, "add")
            return out
        ids = p.get("features", [])
        if not ids:
            raise ValueError("choisissez les fonctions à répéter")
        for fid in ids:
            if fid not in tools:
                raise ValueError("une fonction répétée est désactivée, supprimée ou placée après la répétition")
            tool, op = tools[fid]
            op = "add" if op == "new" else op
            for m in mats:
                out = _combine(out, _transform_any(tool, m), op)
        return out
    raise ValueError(f"fonction inconnue : {kind}")


def _transform_any(shape, m):
    """Transformation (rotation / translation / symétrie) exacte d'une forme."""
    m = np.asarray(m, float)
    if np.linalg.det(m[:3, :3]) > 0:
        return transform(shape, m)
    A = np.eye(3) - m[:3, :3]                       # = 2 n nᵀ pour une symétrie plane
    n = A[:, int(np.argmax(np.linalg.norm(A, axis=0)))]
    n = n / np.linalg.norm(n)
    return _mirror(shape, m[:3, 3] / 2, n)


def _mirror(shape, point, normal):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax2, gp_Trsf
    t = gp_Trsf()
    t.SetMirror(gp_Ax2(_gp_pnt(point), _gp_dir(normal)))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def _rot(axis, ang):
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(ang) * K + (1 - np.cos(ang)) * K @ K


AXES = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}
PATTERN_TYPES = ["Linéaire", "Circulaire", "Symétrie"]


def pattern_matrices(p: dict) -> list:
    """Transformations (4×4, repère de la pièce) des copies ; l'original n'y est pas.
    Symétrie : une seule « matrice » marquée {"mirror": (point, normale)}."""
    typ = p.get("type", "Linéaire")
    if typ == "Linéaire":
        d1 = np.asarray(AXES.get(p.get("axis", "X"), p.get("axis")), float)
        d1 = d1 / np.linalg.norm(d1) * (-1 if p.get("reverse") else 1)
        d2 = np.asarray(AXES.get(p.get("axis2", "Y"), p.get("axis2")), float)
        d2 = d2 / np.linalg.norm(d2) * (-1 if p.get("reverse2") else 1)
        n1, n2 = max(1, int(p.get("count", 3))), max(1, int(p.get("count2", 1)))
        s1, s2 = float(p.get("spacing", 10.0)), float(p.get("spacing2", 10.0))
        out = []
        for i in range(n1):
            for j in range(n2):
                if i == 0 and j == 0:
                    continue
                m = np.eye(4)
                m[:3, 3] = d1 * s1 * i + d2 * s2 * j
                out.append(m)
        return out
    if typ == "Circulaire":
        ax = np.asarray(AXES.get(p.get("axis", "Z"), p.get("axis")), float)
        c = np.asarray(p.get("center", (0, 0, 0)), float)
        n = max(2, int(p.get("count", 6)))
        tot = float(p.get("angle", 360.0))
        step = np.radians(tot) / (n if abs(tot - 360) < 1e-9 else n - 1)
        out = []
        for i in range(1, n):
            R = _rot(ax, step * i)
            m = np.eye(4)
            m[:3, :3] = R
            m[:3, 3] = c - R @ c
            out.append(m)
        return out
    if typ == "Symétrie":
        nrm = np.asarray(AXES.get(p.get("axis", "X"), p.get("axis")), float)
        c = nrm / np.linalg.norm(nrm) * float(p.get("offset", 0.0))
        m = np.eye(4)
        m[:3, :3] = np.eye(3) - 2 * np.outer(nrm, nrm) / (nrm @ nrm)
        m[:3, 3] = 2 * (nrm @ c) * nrm / (nrm @ nrm)
        return [m]
    raise ValueError(f"type de répétition inconnu : {typ}")


def mesh_of(shape):
    from .io import tessellate
    return tessellate(shape, rel_deflection=2e-4, angular=0.2)


def sketches_by_uid(doc) -> dict:
    return {sk.uid: sk for sk in doc.sketches}


def uses_sketch(cad: dict | None, uid: str) -> bool:
    return bool(cad) and any(f.get("sketch") == uid for f in cad.get("features", []))
