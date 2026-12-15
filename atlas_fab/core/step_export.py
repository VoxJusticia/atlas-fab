"""Conversion maillage -> B-rep « propre » pour l'export STEP.

Trois modes :
  - facettes : un triangle = une face plane (exact, lourd, peu exploitable en CAO) ;
  - faces planes fusionnées : les triangles coplanaires sont réunis (pièces prismatiques : quelques faces) ;
  - surfaces B-spline : la surface est découpée en zones lisses (arêtes vives = frontières), chaque zone devient
    UNE surface B-spline (remplissage contraint par ses arêtes et par des points de la zone), les zones planes
    restent des plans exacts. Les arêtes partagées sont identiques des deux côtés : les faces sont cousues en un
    solide fermé. Idéal pour reprendre un scan / une forme libre dans un logiciel de CAO ;
  - formes exactes : en plus, les zones reconnues (core/primitives.py) deviennent de vrais plans, cylindres,
    cônes et sphères, et les arêtes en arc de cercle de vrais cercles : un trou se mesure (Ø) et se modifie
    dans n'importe quel logiciel de CAO, comme après Geomagic Design X.
"""
from __future__ import annotations

from collections import defaultdict, deque

from .cancel import checkpoint
import numpy as np

from .mesh import Mesh

MAX_ZONES = 600      # au-delà : pièce organique, le mode « formes exactes » n'a pas de sens
MAX_ZONES_RAW = 1500  # morceaux avant fusion : au-delà, abandon immédiat (pas besoin d'aller au bout)
MODES = ["Facettes (exact, lourd)", "Faces planes fusionnées (pièces prismatiques)",
         "Surfaces B-spline par zones (formes libres, scans)",
         "Formes exactes + B-spline (plans, cylindres, cônes, sphères, tores : pièces mécaniques)"]


# ================================================================= segmentation
def _face_data(mesh: Mesh):
    v, f = mesh.vertices, mesh.faces
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    area = np.linalg.norm(n, axis=1) / 2
    n = n / np.maximum(2 * area[:, None], 1e-30)
    he = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    owner = np.tile(np.arange(len(f)), 3)
    key = {}
    for i, (a, b) in enumerate(he.tolist()):
        key[(a, b)] = owner[i]
    return n, area, he, owner, key


def segment(mesh: Mesh, sharp_deg: float = 30.0, cone_deg: float = 65.0, min_faces: int = 6):
    """Zones lisses : croissance de région (pas d'arête vive, normales dans un cône autour de la moyenne)."""
    f = mesh.faces
    n, area, he, owner, key = _face_data(mesh)
    nbr = [[] for _ in range(len(f))]
    for (a, b), fa in key.items():
        fb = key.get((b, a))
        if fb is not None and fb != fa:
            nbr[fa].append(fb)
    cs, cc = np.cos(np.radians(sharp_deg)), np.cos(np.radians(cone_deg))
    label = -np.ones(len(f), np.int64)
    order = np.argsort(-area)
    lab = 0
    for seed in order:
        if label[seed] >= 0:
            continue
        label[seed] = lab
        acc = n[seed] * area[seed]
        q = deque([seed])
        while q:
            x = q.popleft()
            for y in nbr[x]:
                if label[y] >= 0 or n[x] @ n[y] < cs:
                    continue
                m = acc / max(np.linalg.norm(acc), 1e-30)
                if n[y] @ m < cc:
                    continue
                label[y] = lab
                acc = acc + n[y] * area[y]
                q.append(y)
        lab += 1
    # petites zones -> fusion avec la voisine la plus liée
    for _ in range(3):
        counts = np.bincount(label, minlength=lab)
        small = np.nonzero((counts > 0) & (counts < min_faces))[0]
        if not len(small):
            break
        for s in small:
            faces = np.nonzero(label == s)[0]
            votes = defaultdict(int)
            for x in faces:
                for y in nbr[x]:
                    if label[y] != s and n[x] @ n[y] >= cs:      # seulement à travers une arête douce
                        votes[label[y]] += 1
            if votes:
                label[faces] = max(votes, key=votes.get)
    _, label = np.unique(label, return_inverse=True)
    return label, n, nbr


def _loops(mesh: Mesh, faces: np.ndarray):
    """Boucles de bord (listes de sommets orientées) d'un ensemble de faces."""
    f = mesh.faces[faces]
    he = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    s = set(map(tuple, he.tolist()))
    nxt = {}
    for a, b in he.tolist():
        if (b, a) not in s:
            nxt[a] = b
    loops, seen = [], set()
    for start in list(nxt):
        if start in seen:
            continue
        loop, x = [], start
        while x not in seen and x in nxt:
            seen.add(x)
            loop.append(x)
            x = nxt[x]
        if len(loop) >= 3:
            loops.append(loop)
    return loops


def _components(faces, nbr, allowed: set):
    comp, seen = [], set()
    for s in faces:
        if s in seen:
            continue
        cur, q = [], [s]
        seen.add(s)
        while q:
            x = q.pop()
            cur.append(x)
            for y in nbr[x]:
                if y in allowed and y not in seen:
                    seen.add(y)
                    q.append(y)
        comp.append(np.array(cur))
    return comp


def disk_patches(mesh: Mesh, label, nbr, max_depth: int = 6, keep=()):
    """Découpe chaque zone en morceaux à UN seul contour (disques), nécessaires au remplissage.

    keep : étiquettes laissées entières (plans percés : une face avec des contours intérieurs)."""
    cent = mesh.vertices[mesh.faces].mean(1)
    out = []
    work = [(np.nonzero(label == k)[0], 0) for k in range(label.max() + 1)]
    while work:
        faces, depth = work.pop()
        if not len(faces):
            continue
        if int(label[faces[0]]) in keep:
            for comp in _components(faces, nbr, set(faces.tolist())):
                out.append((comp, len(_loops(mesh, comp)) >= 1))
            continue
        loops = _loops(mesh, faces)
        if len(loops) == 1 or depth >= max_depth or len(faces) < 4:
            out.append((faces, len(loops) == 1))
            continue
        c = cent[faces]
        mu = c.mean(0)
        _, _, vt = np.linalg.svd(c - mu, full_matrices=False)
        # direction de coupe qui donne des morceaux à un seul contour (un tube se coupe dans sa longueur)
        best = None
        for d in vt:
            side = (c - mu) @ d > 0
            comps = [comp for part in (faces[side], faces[~side]) if len(part)
                     for comp in _components(part, nbr, set(part.tolist()))]
            score = sum(abs(len(_loops(mesh, cp)) - 1) for cp in comps) + 0.01 * len(comps)
            if best is None or score < best[0]:
                best = (score, comps)
            if score < 0.05:
                break
        comps = sorted(best[1], key=len, reverse=True)
        # miettes de la coupe (1-3 triangles isolés d'un côté) : rendues au morceau voisin, sinon elles feraient
        # une face minuscule et mal bordée
        big = [set(c.tolist()) for c in comps if len(c) >= 4]
        for c in comps:
            if len(c) >= 4 or not big:
                continue
            touch = [b for b in big if any(y in b for x in c.tolist() for y in nbr[x])]
            (touch[0] if touch else big[0]).update(c.tolist())
        if big:
            comps = [np.array(sorted(b), np.int64) for b in big]
        for comp in comps:
            work.append((comp, depth + 1))
    return out


# ================================================================= construction B-rep
def _occ():
    from OCP import BRepBuilderAPI, BRepOffsetAPI, GeomAbs, GeomAPI, TColgp, gp, TopoDS
    return BRepBuilderAPI, BRepOffsetAPI, GeomAbs, GeomAPI, TColgp, gp, TopoDS




def _area(face, centre: bool = False):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, g)
    if centre:
        c = g.CentreOfMass()
        return float(g.Mass()), np.array([c.X(), c.Y(), c.Z()])
    return float(g.Mass())


def _max_dist(shape, pts) -> float:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt
    worst = 0.0
    for p in pts:
        d = BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, p))).Vertex(), shape)
        if d.IsDone():
            worst = max(worst, d.Value())
    return worst


def _fit_circle3d(P, tol):
    """Cercle passant à moins de tol de tous les points (centre, normale, rayon) ou None."""
    if len(P) < 4:
        return None
    c = P.mean(0)
    _, sv, vt = np.linalg.svd(P - c, full_matrices=False)
    nrm = vt[2]
    if np.abs((P - c) @ nrm).max() > tol:
        return None
    u, w = vt[0], vt[1]
    Q = np.c_[(P - c) @ u, (P - c) @ w]
    A = np.c_[2 * Q, np.ones(len(Q))]
    sol, *_ = np.linalg.lstsq(A, (Q * Q).sum(1), rcond=None)
    r = float(np.sqrt(max(sol[2] + sol[:2] @ sol[:2], 0)))
    ctr = c + sol[0] * u + sol[1] * w
    if r <= 0 or r > 1e3 * np.ptp(P, axis=0).max():
        return None
    d = np.abs(np.linalg.norm(Q - sol[:2], axis=1) - r)
    if d.max() > tol:
        return None
    from .primitives import _snap_axis, _snap_value
    nrm2 = _snap_axis(nrm)
    r2 = _snap_value(r, tol / 4)
    if not np.array_equal(nrm2, nrm) or r2 != r:
        dd = np.abs(np.linalg.norm((P - ctr) - np.outer((P - ctr) @ nrm2, nrm2), axis=1) - r2)
        if dd.max() <= tol and np.abs((P - ctr) @ nrm2).max() <= tol:
            nrm, r = nrm2, r2
    return ctr, nrm, r


def _primitive_surface(pr, pts, variant: int = 0, seam_pt=None):
    """Surface OCC exacte d'une forme reconnue, couture placée à l'opposé de la zone.

    Sphère, variante 1 : pôle au centre de la zone (calotte, demi-sphère dont le bord passerait par les pôles)."""
    from OCP.Geom import (Geom_ConicalSurface, Geom_CylindricalSurface, Geom_Plane, Geom_SphericalSurface,
                          Geom_ToroidalSurface)
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt
    c = pts.mean(0)
    if pr.kind == "plane":
        return Geom_Plane(gp_Pnt(*map(float, pr.point)), gp_Dir(*map(float, pr.axis)))
    if pr.kind == "sphere":
        m = c - pr.point
        m = m / max(np.linalg.norm(m), 1e-300)
        z = np.cross(m, np.eye(3)[int(np.argmin(np.abs(m)))])
        z /= np.linalg.norm(z)
        if variant == 1:
            m, z = -z, m         # axe Z = direction de la zone, X perpendiculaire
            if seam_pt is not None:
                # couture passant par un sommet existant du contour : le bord n'est pas recoupé
                # (sinon un point nouveau que la face voisine ne connaît pas → arêtes non cousues)
                w = seam_pt - pr.point
                w = w - (w @ z) * z
                if np.linalg.norm(w) > 1e-9:
                    m = w / np.linalg.norm(w)     # X = m ci-dessous (gp_Dir(-m) avec m = -X)
                    m = -m
        ax = gp_Ax3(gp_Pnt(*map(float, pr.point)), gp_Dir(*map(float, z)), gp_Dir(*map(float, -m)))
        return Geom_SphericalSurface(ax, float(pr.radius))
    d = pr.axis
    w = c - pr.point
    rad = w - (w @ d) * d
    if np.linalg.norm(rad) < 1e-9:
        rad = np.cross(d, np.eye(3)[int(np.argmin(np.abs(d)))])
    x = -rad / np.linalg.norm(rad)
    if pr.kind == "cylinder":
        ax = gp_Ax3(gp_Pnt(*map(float, pr.point)), gp_Dir(*map(float, d)), gp_Dir(*map(float, x)))
        return Geom_CylindricalSurface(ax, float(pr.radius))
    if pr.kind == "torus":
        # couture du grand cercle à l'opposé de la zone ; variante 1 : axe retourné (sens du tube inversé)
        dd = -d if variant == 1 else d
        ax = gp_Ax3(gp_Pnt(*map(float, pr.point)), gp_Dir(*map(float, dd)), gp_Dir(*map(float, x)))
        return Geom_ToroidalSurface(ax, float(pr.radius), float(pr.minor))
    h0 = float(np.median((pts - pr.point) @ d))
    h0 = h0 if h0 > 1e-6 else 1.0
    org = pr.point + d * h0
    ax = gp_Ax3(gp_Pnt(*map(float, org)), gp_Dir(*map(float, d)), gp_Dir(*map(float, x)))
    return Geom_ConicalSurface(ax, float(pr.angle), float(h0 * np.tan(pr.angle)))


def _snap_to_primitives(mesh: Mesh, label: np.ndarray, prims: list, iters: int = 40) -> np.ndarray:
    """Sommets projetés sur la (les) forme(s) exacte(s) de leur(s) zone(s) ; sommets de zones libres inchangés."""
    v = mesh.vertices.copy()
    f = mesh.faces
    vl = np.repeat(label, 3)
    vi = f.reshape(-1)
    pairs = np.unique(np.c_[vi, vl], axis=0)                    # (sommet, zone) distincts
    pairs = pairs[np.array([prims[z] is not None for z in pairs[:, 1].tolist()], bool)]
    if not len(pairs):
        return v
    cnt = np.bincount(pairs[:, 0], minlength=len(v))

    def proj(P, pr):
        r = pr.residuals(P)
        return P - r[:, None] * pr.normals(P)

    # sommets d'une seule forme : projection directe (par zone, vectorisé)
    one = pairs[cnt[pairs[:, 0]] == 1]
    for z in np.unique(one[:, 1]).tolist():
        ids = one[one[:, 1] == z, 0]
        P = v[ids]
        for _ in range(3):           # cône : la normale n'est qu'approchée, quelques pas suffisent
            P = proj(P, prims[z])
        v[ids] = P
    # sommets partagés : projections alternées sur chaque forme (converge vers l'intersection)
    multi = pairs[cnt[pairs[:, 0]] > 1]
    if len(multi):
        groups = {}
        for x, z in multi.tolist():
            groups.setdefault(x, []).append(z)
        by_set = {}
        for x, zs in groups.items():
            by_set.setdefault(tuple(zs), []).append(x)
        for zs, ids in by_set.items():
            ids = np.array(ids)
            P0 = v[ids]
            P = P0.copy()
            for _ in range(iters):
                for z in zs:
                    P = proj(P, prims[z])
            if len(zs) == 2:
                P = _snap_common_circle(P, prims[zs[0]], prims[zs[1]])
            # garde-fou : un sommet ne bouge pas de plus que quelques tolérances (formes presque parallèles…)
            lim = 20 * max(max(pr.max_err for pr in (prims[z] for z in zs)), 1e-3)
            far = np.linalg.norm(P - P0, axis=1) > lim
            P[far] = P0[far]
            v[ids] = P
    return v


def _orient_like_mesh(face, mesh: Mesh, faces, fn):
    """Face exacte retournée si sa normale (orientation comprise) s'oppose à celle des triangles de sa zone :
    la normale d'une surface exacte suit la forme (axe du cylindre…), pas l'extérieur de la pièce, et une
    face à l'envers peut renverser tout un bossage lors de la couture."""
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt, gp_Vec
    try:
        g = BRepGProp_Face(face)
        u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
        cen = mesh.vertices[mesh.faces[faces]].mean(1)
        votes = 0.0
        for a in (0.3, 0.5, 0.7):
            for b in (0.3, 0.5, 0.7):
                p, nv = gp_Pnt(), gp_Vec()
                g.Normal(u0 + a * (u1 - u0), v0 + b * (v1 - v0), p, nv)
                if nv.Magnitude() < 1e-12:
                    continue
                P = np.array([p.X(), p.Y(), p.Z()])
                N = np.array([nv.X(), nv.Y(), nv.Z()]) / nv.Magnitude()
                k = int(np.argmin(((cen - P) ** 2).sum(1)))
                votes += float(N @ fn[faces[k]])
        if votes < 0:
            return face.Reversed()
    except Exception:  # noqa: BLE001
        pass
    return face


def _common_axis(a, b):
    """Axe commun (point, direction) de deux formes de révolution coaxiales, ou None."""
    def line(pr):
        if pr.kind in ("cylinder", "cone", "torus"):
            return pr.point, pr.axis
        return None
    la, lb = line(a), line(b)
    if la is None and lb is None:
        # sphère + plan : axe = normale du plan par le centre de la sphère
        sph = a if a.kind == "sphere" else b if b.kind == "sphere" else None
        pl = a if a.kind == "plane" else b if b.kind == "plane" else None
        return (sph.point, pl.axis) if sph is not None and pl is not None else None
    if la is not None and lb is not None:
        if abs(la[1] @ lb[1]) < np.cos(np.radians(0.5)):
            return None
        w = lb[0] - la[0]
        if np.linalg.norm(w - (w @ la[1]) * la[1]) > 1e-3 * (1 + np.linalg.norm(w)):
            return None
        return la
    ln = la or lb
    other = b if la is not None else a
    if other.kind == "plane":
        return ln if abs(other.axis @ ln[1]) >= np.cos(np.radians(0.5)) else None
    if other.kind == "sphere":
        w = other.point - ln[0]
        return ln if np.linalg.norm(w - (w @ ln[1]) * ln[1]) <= 1e-3 * (1 + np.linalg.norm(w)) else None
    return None


def _snap_common_circle(P, a, b):
    """Sommets de la frontière entre deux formes coaxiales posés sur leur cercle commun exact (intersection ou,
    pour un congé, cercle de tangence) : calculé dans le demi-plan (rayon, hauteur) autour de l'axe."""
    ax = _common_axis(a, b)
    if ax is None or len(P) < 3:
        return P
    from scipy.optimize import least_squares
    o, d = ax
    d = d / np.linalg.norm(d)
    w = P - o
    h = w @ d
    rad = w - np.outer(h, d)
    rho = np.linalg.norm(rad, axis=1)
    if np.median(rho) < 1e-9:
        return P
    e = rad / np.maximum(rho, 1e-300)[:, None]
    e0 = np.cross(d, [1.0, 0, 0] if abs(d[0]) < 0.9 else [0, 1.0, 0])
    e0 /= np.linalg.norm(e0)

    def at(q):
        return (o + q[1] * d + q[0] * e0)[None]

    def fun(q):
        X = at(q)
        return np.array([a.residuals(X)[0], b.residuals(X)[0]])

    q0 = np.array([np.median(rho), np.median(h)])

    def profile(pr):
        """Profil de la forme dans le demi-plan (rayon, hauteur) : fonction t → (rho, h) et t de départ."""
        if pr.kind == "plane":
            hp = float((pr.point - o) @ d)
            return (lambda t: np.array([t, hp])), q0[0]
        if pr.kind == "cylinder":
            return (lambda t: np.array([pr.radius, t])), q0[1]
        if pr.kind in ("sphere", "torus"):
            R = pr.radius if pr.kind == "torus" else 0.0
            r = pr.minor if pr.kind == "torus" else pr.radius
            hc = float((pr.point - o) @ d)
            t0 = float(np.arctan2(q0[1] - hc, q0[0] - R))
            return (lambda t: np.array([R + r * np.cos(t), hc + r * np.sin(t)])), t0
        return None, None

    # point du profil de l'une où l'autre forme s'annule (intersection) ou est la plus proche (tangence) :
    # recherche 1D le long du profil exact — précise même en tangence, où un ajustement 2D s'enlise
    q = None
    best = np.inf
    from scipy.optimize import minimize_scalar
    for A, B in ((a, b), (b, a)):
        prof, t0 = profile(A)
        if prof is None:
            continue
        g = lambda t: abs(float(B.residuals(at(prof(t)))[0]))
        span = 2.0 * max(1.0, (A.minor or A.radius) if A.kind in ("sphere", "torus") else float(np.ptp(rho) + np.ptp(h)) + 1.0)
        if A.kind in ("sphere", "torus"):
            span = 1.0                             # radians autour du point de départ
        ts = np.linspace(t0 - span, t0 + span, 801)
        vals = np.array([g(t) for t in ts])
        k = int(vals.argmin())
        lo, hi = ts[max(k - 1, 0)], ts[min(k + 1, len(ts) - 1)]
        r_ = minimize_scalar(g, bounds=(lo, hi), method="bounded", options={"xatol": 1e-12})
        tq = r_.x
        # raccord presque tangent (congé) : l'écart de quelques µm entre les deux formes ajustées donnerait deux
        # cercles d'intersection voisins au lieu du cercle de tangence voulu → point où les normales sont
        # parallèles, sur le profil de la forme courbe
        X = at(prof(tq))
        if A.kind in ("sphere", "torus") and abs(float(A.normals(X)[0] @ B.normals(X)[0])) > np.cos(np.radians(15)):
            par = lambda t: 1.0 - abs(float(A.normals(at(prof(t)))[0] @ B.normals(at(prof(t)))[0]))
            r2 = minimize_scalar(par, bounds=(tq - 0.3, tq + 0.3), method="bounded", options={"xatol": 1e-12})
            if g(r2.x) <= 3 * max(A.max_err, B.max_err, 1e-3):
                tq = r2.x
                best, q = -1.0, prof(tq)          # tangence reconnue : prioritaire sur les intersections
                break
        val = g(tq)
        if val < best:
            best, q = val, prof(tq)
    if q is None:
        try:
            q = least_squares(fun, q0, xtol=1e-14, ftol=1e-15, gtol=1e-15, max_nfev=400).x
        except ValueError:
            return P
    scale = max(a.max_err, b.max_err, 1e-3)
    if np.abs(fun(q)).max() > 0.2 * scale or q[0] <= 0:
        return P                  # les deux formes ne se rejoignent pas ici
    near = np.hypot(rho - q[0], h - q[1]) <= 30 * scale     # sommets de CE cercle (deux formes peuvent en avoir 2)
    out = P.copy()
    out[near] = o + np.outer(np.full(near.sum(), q[1]), d) + q[0] * e[near]
    return out


def to_bspline_shape(mesh: Mesh, sharp_deg: float = 30.0, tol: float | None = None,
                     progress=None, max_dev: float | None = None, cone_deg: float = 65.0,
                     primitives: bool = False, fit_tol: float | None = None):
    """Renvoie (shape OCC, rapport texte). Une zone dont la surface B-spline s'écarte
    du maillage de plus de max_dev (défaut 0,5 % de la taille) reste en facettes.

    primitives : zones reconnues comme plan / cylindre / cône / sphère / tore (à fit_tol près) → surfaces exactes."""
    BB, BO, GA, GAPI, TC, gp, TopoDS = _occ()
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
    from OCP.ShapeFix import ShapeFix_Shape
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer

    v = mesh.vertices
    size = float(np.ptp(v, axis=0).max())
    tol = tol or max(1e-3, 2e-4 * size)
    max_dev = max_dev or 5e-3 * size
    worst = 0.0
    prims = None
    if primitives:
        from .primitives import segment_primitives
        from .primitives import summary as prim_summary
        fit_tol = fit_tol or max(0.01, 2e-4 * size)
        label, prims = segment_primitives(mesh, fit_tol, sharp_deg, max_zones=MAX_ZONES_RAW)
        n_zones = int(label.max()) + 1 if len(label) else 0
        n_free = sum(p is None for p in prims)
        if n_zones > MAX_ZONES or (n_zones > 50 and n_free > 0.3 * n_zones):
            raise ValueError(
                f"forme organique : {n_zones} zones dont {n_free} sans forme simple. Les surfaces exactes "
                "conviennent aux pièces mécaniques (plans, perçages, alésages…) ; pour cette pièce, "
                "choisir « Facettes » ou « Surfaces B-spline ».")
        fn = _face_data(mesh)[0]
        # marge du garde-fou d'aire : un maillage bruité (scan) a une aire et un bord qui s'écartent de la
        # surface exacte de l'ordre de la tolérance d'ajustement ; une face du mauvais côté s'écarte bien plus
        et = max(tol, fit_tol)
        # maillage bruité : la coupe entre deux faces d'une même forme (anneau coupé en deux) suit le bruit,
        # l'aire d'une moitié varie de quelques % ; le centre de gravité écarte toujours le mauvais côté
        rel_gap = 0.10 if fit_tol > 2 * tol else 0.02
        # maillage débruité : chaque sommet posé sur la forme exacte de sa zone, ceux d'une frontière sur
        # l'intersection des formes voisines (projections alternées) → les bords suivent la vraie ligne de
        # raccord (cercle de tangence d'un congé…) et non le bruit du scan. Sans effet sur un maillage de CAO.
        mesh = Mesh(_snap_to_primitives(mesh, label, prims), mesh.faces)
        v = mesh.vertices
        from .primitives import _adjacency
        nbr = _adjacency(mesh)
    else:
        label, fn, nbr = segment(mesh, sharp_deg, cone_deg)
    keep = {i for i, pr in enumerate(prims) if pr is not None and pr.kind == "plane"} if prims else set()
    patches = disk_patches(mesh, label, nbr, keep=keep)
    farea = _face_data(mesh)[1] if prims is not None else None
    pid = -np.ones(len(mesh.faces), np.int64)
    for i, (faces, _) in enumerate(patches):
        pid[faces] = i
    # sommets jonctions : touchent >= 3 zones, ou bord ouvert entre 2 zones
    vpatch = defaultdict(set)
    for i, tri in enumerate(mesh.faces.tolist()):
        for x in tri:
            vpatch[x].add(int(pid[i]))
    loops_of = [_loops(mesh, faces) if ok else [] for faces, ok in patches]
    junction = {x for x, s in vpatch.items() if len(s) >= 3}
    for loops in loops_of:
        for L in loops:
            if not any(x in junction for x in L):
                a = min(L)
                d = np.linalg.norm(v[L] - v[a], axis=1)
                junction |= {a, L[int(np.argmax(d))]}
            elif sum(x in junction for x in L) == 1:
                a = next(x for x in L if x in junction)
                d = np.linalg.norm(v[L] - v[a], axis=1)
                junction.add(L[int(np.argmax(d))])
    vcache, ecache = {}, {}

    def vert(i):
        if i not in vcache:
            vcache[i] = BB.BRepBuilderAPI_MakeVertex(gp.gp_Pnt(*v[i])).Vertex()
        return vcache[i]

    def edge(chain):
        key = tuple(chain) if chain[0] <= chain[-1] else tuple(chain[::-1])
        if key in ecache:
            return ecache[key]
        P = v[list(key)]
        a, b = P[0], P[-1]
        ab = b - a
        L = np.linalg.norm(ab)
        dev = 0.0 if len(P) <= 2 or L < 1e-12 else float(
            np.linalg.norm(np.cross(P - a, ab / L), axis=1).max())
        circ = _fit_circle3d(P, max(tol, fit_tol or 0)) if (primitives and dev >= tol and len(P) >= 4) else None
        if dev < tol:
            e = BB.BRepBuilderAPI_MakeEdge(vert(key[0]), vert(key[-1])).Edge()
        elif circ is not None:
            # vrai arc de cercle (bord d'un trou, d'un cylindre…) ; sens et étendue suivent la chaîne
            from OCP.Geom import Geom_Circle
            ctr, nrm, r = circ
            rel = P - ctr
            rel -= np.outer(rel @ nrm, nrm)
            xa = rel[0] / max(np.linalg.norm(rel[0]), 1e-300)
            ya = np.cross(nrm, xa)
            ang = np.unwrap(np.arctan2(rel @ ya, rel @ xa))
            sweep = float(ang[-1] - ang[0])
            if sweep < 0:
                nrm, ya, sweep = -nrm, -ya, -sweep
            ax2 = gp.gp_Ax2(gp.gp_Pnt(*map(float, ctr)), gp.gp_Dir(*map(float, nrm)), gp.gp_Dir(*map(float, xa)))
            crv = Geom_Circle(ax2, float(r))
            mk = BB.BRepBuilderAPI_MakeEdge(crv, vert(key[0]), vert(key[-1]), 0.0, min(sweep, 2 * np.pi))
            if mk.IsDone():
                e = mk.Edge()
                n_arcs[0] += 1
            else:
                circ = None
        if dev >= tol and circ is None:
            Q = _cut_on_surface(P, list(key)) if primitives else None
            if Q is None:
                # rééchantillonnage régulier (abscisse curviligne), au plus 40 points
                s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))])
                k = int(np.clip(len(P), 4, 40))
                t = np.linspace(0, s[-1], k)
                Q = np.column_stack([np.interp(t, s, P[:, j]) for j in range(3)])
            from OCP.collections import Array1_gp_Pnt
            arr = Array1_gp_Pnt(1, len(Q))
            for i, q in enumerate(Q, start=1):
                arr.SetValue(i, gp.gp_Pnt(*q))
            crv = GAPI.GeomAPI_PointsToBSpline(arr, 3, 8, GA.GeomAbs_C2, tol * 0.5).Curve()
            e = BB.BRepBuilderAPI_MakeEdge(crv, vert(key[0]), vert(key[-1])).Edge()
        ecache[key] = e
        return e

    # étiquettes des faces autour de chaque sommet : une chaîne dont tous les sommets intérieurs ne touchent
    # qu'une forme courbe est une coupe à l'intérieur de cette forme (anneau de congé coupé en deux…)
    vlab = defaultdict(set)
    if primitives:
        for fi, tri in enumerate(mesh.faces.tolist()):
            for x in tri:
                vlab[x].add(int(label[fi]))
    surf_cache = {}

    def _cut_on_surface(P, idx):
        """Coupe intérieure à une forme courbe : son tracé est libre, on prend une ligne droite dans les
        paramètres (u, v) de la surface exacte entre les deux extrémités. Une courbe qui suit le bruit du scan
        peut s'enrouler autour du tube d'un tore une fois projetée (trace 2D aberrante → toute une partie du
        solide retournée à l'assemblage)."""
        inner = idx[1:-1]
        if not inner:
            return None
        labs = set().union(*(vlab[x] for x in inner))
        if len(labs) != 1:
            return None
        k = next(iter(labs))
        pr = prims[k] if 0 <= k < len(prims) else None
        if pr is None or pr.kind == "plane":
            return None
        from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
        if k not in surf_cache:
            zone = np.unique(mesh.faces[label == k].reshape(-1))
            surf_cache[k] = _primitive_surface(pr, v[zone], 0)
        S = surf_cache[k]
        uv = []
        for q in P[[0, len(P) // 2, -1]]:
            pj = GeomAPI_ProjectPointOnSurf(gp.gp_Pnt(*map(float, q)), S)
            if pj.NbPoints() == 0:
                return None
            uv.append(pj.LowerDistanceParameters())
        uv = np.array(uv, float)
        # périodes : chemin le plus court en u comme en v (le milieu de la chaîne départage)
        for j, per in ((0, S.UPeriod() if S.IsUPeriodic() else 0.0), (1, S.VPeriod() if S.IsVPeriodic() else 0.0)):
            if per:
                uv[:, j] = np.unwrap(uv[:, j], period=per)
        t = np.linspace(0.0, 1.0, 24)[:, None]
        UV = uv[0] + t * (uv[-1] - uv[0])
        Q = np.array([[S.Value(float(a), float(b)).X(), S.Value(float(a), float(b)).Y(),
                       S.Value(float(a), float(b)).Z()] for a, b in UV])
        Q[0], Q[-1] = P[0], P[-1]
        # la ligne doit rester dans la zone : sinon (forme qui contourne un trou…) on garde la chaîne
        mid = Q[len(Q) // 2]
        if np.linalg.norm(mid - P[len(P) // 2]) > 0.25 * np.linalg.norm(P[-1] - P[0]) + 4 * max(tol, fit_tol or 0):
            return None
        return Q

    def chains(loop):
        n = len(loop)
        js = [i for i, x in enumerate(loop) if x in junction]
        out = []
        for a, b in zip(js, js[1:] + [js[0] + n]):
            out.append([loop[i % n] for i in range(a, b + 1)])
        return out

    sew = BB.BRepBuilderAPI_Sewing(tol * 5)
    n_plane = n_bs = n_fallback = 0
    n_arcs = [0]
    n_exact = 0
    from OCP.ShapeFix import ShapeFix_Face
    errors: list[str] = []
    for i, ((faces, ok), loops) in enumerate(zip(patches, loops_of)):
        checkpoint()
        if progress:
            progress(i, len(patches))
        done = False
        pr = prims[int(label[faces[0]])] if prims is not None else None
        if pr is not None and len(loops) >= 1 and (len(loops) == 1 or pr.kind == "plane"):
            try:
                wires = []
                for L in loops:
                    w = BB.BRepBuilderAPI_MakeWire()
                    for e in (edge(c) for c in chains(L)):
                        w.Add(e)
                    wires.append(w.Wire())
                if len(loops) > 1:   # plan percé : le contour extérieur est celui qui entoure la plus grande aire
                    nrm = pr.axis
                    u = np.cross(nrm, np.eye(3)[int(np.argmin(np.abs(nrm)))])
                    u /= np.linalg.norm(u)
                    w2 = np.cross(nrm, u)

                    def parea(L):
                        q = v[L]
                        x, y = q @ u, q @ w2
                        return abs(0.5 * (x @ np.roll(y, -1) - y @ np.roll(x, -1)))
                    order = sorted(range(len(loops)), key=lambda j: -parea(loops[j]))
                    wires = [wires[j] for j in order]
                allv = np.unique(mesh.faces[faces].reshape(-1))
                a_mesh = float(farea[faces].sum())
                c_mesh = (mesh.vertices[mesh.faces[faces]].mean(1) * farea[faces, None]).sum(0) / max(a_mesh, 1e-300)
                # sens des contours par rapport à la surface et placement des pôles : toutes les variantes
                # essayées, gardée celle dont l'aire colle à la zone du maillage (sinon OCC construit le
                # complément : le reste de la sphère, l'extérieur du contour…). L'écart à la forme est déjà
                # vérifié par l'ajustement (pr.max_err).
                best = None
                variants = [(var, flip) for var in ((1, 0) if pr.kind == "sphere" else (0, 1) if pr.kind == "torus"
                                                    else (0,))
                            for flip in (False, True)]
                for var, flip in variants:
                    surf = _primitive_surface(pr, v[allv], var, v[chains(loops[0])[0][0]])
                    outer = TopoDS.TopoDS.Wire(wires[0].Reversed()) if flip else wires[0]
                    mk = BB.BRepBuilderAPI_MakeFace(surf, outer, True)
                    if not mk.IsDone():
                        continue
                    cand = mk.Face()
                    for wi in wires[1:]:      # trous : chaque contour dans le sens qui retire de l'aire
                        best_in = None
                        for wo in (wi, TopoDS.TopoDS.Wire(wi.Reversed())):
                            mi = BB.BRepBuilderAPI_MakeFace(cand, wo)
                            if mi.IsDone():
                                a_ = _area(mi.Face())
                                if a_ > 0 and (best_in is None or a_ < best_in[0]):
                                    best_in = (a_, mi.Face())
                        if best_in is not None:
                            cand = best_in[1]
                    fx = ShapeFix_Face(cand)
                    fx.Perform()
                    cand = fx.Face()
                    a_c, c_c = _area(cand, True)
                    gap = abs(a_c - a_mesh)
                    # même aire ET même centre de gravité (une demi-sphère et son complément ont la même aire)
                    off = float(np.linalg.norm(c_c - c_mesh))
                    score = gap / a_mesh + off / np.sqrt(a_mesh)
                    if best is None or score < best[2]:
                        best = (gap, cand, score, off)
                    if gap <= 0.002 * a_mesh and off <= 0.02 * np.sqrt(a_mesh) + tol:
                        break
                if best is None:
                    errors.append(f"{pr.describe()} : face non construite")
                elif best[0] > rel_gap * a_mesh + 8 * et * np.sqrt(a_mesh) or \
                        best[3] > (1.5 * rel_gap if rel_gap > 0.02 else 0.05) * np.sqrt(a_mesh) + 4 * et:
                    # garde-fou : contours pincés, face sur le mauvais côté… → méthode B-spline / facettes
                    errors.append(f"{pr.describe()} : aire {a_mesh + best[0]:.2f} ou {a_mesh - best[0]:.2f} "
                                  f"au lieu de {a_mesh:.2f}, centre décalé de {best[3]:.2f} → repli")
                else:
                    sew.Add(_orient_like_mesh(best[1], mesh, faces, fn))
                    if pr.kind == "plane":
                        n_plane += 1
                    else:
                        n_exact += 1
                    worst = max(worst, pr.max_err)
                    done = True
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{type(exc).__name__}: {exc}")
        if not done and ok and len(loops) == 1:
            try:
                edges = [edge(c) for c in chains(loops[0])]
                nm = fn[faces]
                planar = (nm @ nm.mean(0) / max(np.linalg.norm(nm.mean(0)), 1e-30)).min() > np.cos(np.radians(0.3))
                if planar:
                    w = BB.BRepBuilderAPI_MakeWire()
                    for e in edges:
                        w.Add(e)
                    face = BB.BRepBuilderAPI_MakeFace(w.Wire(), True)
                    if face.IsDone():
                        sew.Add(face.Face())
                        n_plane += 1
                        done = True
                if not done:
                    fill = BO.BRepOffsetAPI_MakeFilling(3, 15, 2, False, 1e-5, tol, 0.01, 0.1, 8, 9)
                    for e in edges:
                        fill.Add(e, GA.GeomAbs_C0)
                    inner = np.unique(mesh.faces[faces].reshape(-1))
                    bset = set(loops[0])
                    inner = np.array([x for x in inner.tolist() if x not in bset])
                    if len(inner) > 80:
                        inner = inner[np.linspace(0, len(inner) - 1, 80).astype(int)]
                    for x in inner:
                        fill.Add(gp.gp_Pnt(*v[x]))
                    fill.Build()
                    if fill.IsDone():
                        surf = fill.Shape()
                        allv = np.unique(mesh.faces[faces].reshape(-1))
                        samp = allv[np.linspace(0, len(allv) - 1, min(len(allv), 40)).astype(int)]
                        err = _max_dist(surf, v[samp])
                        if err <= max_dev:
                            sew.Add(surf)
                            n_bs += 1
                            worst = max(worst, err)
                            done = True
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{type(exc).__name__}: {exc}")
                done = False
        if not done:          # repli : facettes de la zone
            from .io import mesh_to_shape
            sub = mesh.faces[faces]
            used, inv = np.unique(sub, return_inverse=True)
            sew.Add(mesh_to_shape(Mesh(v[used], inv.reshape(-1, 3))))
            n_fallback += 1
    sew.Perform()
    shape = sew.SewedShape()
    closed = False
    exp = TopExp_Explorer(shape, TopAbs_SHELL)
    if exp.More():
        shell = TopoDS.TopoDS.Shell(exp.Current())
        try:
            # orientation cohérente des faces (une face exacte peut sortir retournée : sa normale suit la
            # forme, pas le maillage) puis solide orienté vers l'extérieur
            from OCP.ShapeFix import ShapeFix_Shell
            fs = ShapeFix_Shell()
            fs.Init(shell)
            fs.Perform()
            shell = fs.Shell()
            ms = BRepBuilderAPI_MakeSolid(shell)
            if ms.IsDone():
                shape = ms.Solid()
                from OCP.BRepLib import BRepLib
                BRepLib.OrientClosedSolid_s(shape)
                closed = True
        except Exception:  # noqa: BLE001
            pass
    fix = ShapeFix_Shape(shape)
    fix.Perform()
    shape = fix.Shape()
    if prims is not None:
        # garde-fou final : jamais un STEP « exact » faux. Solide invalide (arête mal orientée entre un congé et
        # sa face, sur un scan bruité…) ou volume différent du maillage → l'appelant repasse en B-spline
        from OCP.BRepCheck import BRepCheck_Analyzer
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        vm = abs(float(mesh.volume())) if hasattr(mesh, "volume") else 0.0
        if closed and vm > 0:
            g = GProp_GProps()
            BRepGProp.VolumeProperties_s(shape, g)
            if not BRepCheck_Analyzer(shape).IsValid() or abs(abs(g.Mass()) - vm) > 0.02 * vm:
                # état gardé pour le diagnostic (journal, tests)
                to_bspline_shape.debug = dict(shape=shape, errors=errors, prims=prims, label=label, mesh=mesh,
                                              patches=patches, counts=(n_exact, n_plane, n_bs, n_fallback))
                raise ValueError(
                    f"formes exactes : solide non valide (volume {abs(g.Mass()):.1f} au lieu de {vm:.1f}) — "
                    "export en surfaces B-spline à la place")
        report = (f"{len(patches)} faces · formes reconnues : {prim_summary(prims, label)} · "
                  f"{n_exact} faces exactes courbes, {n_plane} planes, {n_bs} B-spline, {n_arcs[0]} arêtes en arc"
                  + (f", {n_fallback} zones en facettes" if n_fallback else "")
                  + (" · solide fermé" if closed else " · surface ouverte")
                  + (f" · écart max {worst:.3g} mm" if worst else ""))
        to_bspline_shape.errors = errors
        return shape, report
    report = (f"{len(patches)} zones : {n_bs} surfaces B-spline, {n_plane} plans"
              + (f", {n_fallback} en facettes (zones non convertibles)" if n_fallback else "")
              + (" · solide fermé" if closed else " · surface ouverte")
              + (f" · écart max {worst:.3g} mm" if n_bs else ""))
    to_bspline_shape.errors = errors
    return shape, report


def unify_planes(mesh: Mesh):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

    from .io import mesh_to_shape
    shape = mesh_to_shape(mesh)
    sew = BRepBuilderAPI_Sewing(1e-6 * (1 + float(np.ptp(mesh.vertices, axis=0).max())))
    sew.Add(shape)
    sew.Perform()
    u = ShapeUpgrade_UnifySameDomain(sew.SewedShape(), True, True, True)
    u.Build()
    return u.Shape()


def count_faces(shape) -> int:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    n, e = 0, TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        n += 1
        e.Next()
    return n


def deviation(shape, mesh: Mesh, samples: int = 200):
    """Écart (mm) entre des sommets du maillage et la B-rep : (moyen, max)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt
    v = mesh.vertices
    idx = np.linspace(0, len(v) - 1, min(samples, len(v))).astype(int)
    d = []
    for i in idx:
        vx = BRepBuilderAPI_MakeVertex(gp_Pnt(*v[i])).Vertex()
        ext = BRepExtrema_DistShapeShape(vx, shape)
        if ext.IsDone():
            d.append(ext.Value())
    d = np.array(d) if d else np.zeros(1)
    return float(d.mean()), float(d.max())
