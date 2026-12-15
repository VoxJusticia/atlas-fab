"""Reconnaissance de formes exactes sur un maillage (comme Geomagic Design X / QUICKSURFACE).

Plans, cylindres, cônes, sphères et tores (congés autour d'un trou ou d'un bossage) ajustés par moindres carrés géométriques (distance vraie des sommets à la
surface), avec « intention de conception » : axes ramenés sur X / Y / Z et rayons arrondis quand l'écart
reste dans la tolérance (Ø 5,9997 → Ø 6). Sert à l'export STEP (surfaces exactes : un trou devient un vrai
cylindre, mesurable dans n'importe quel logiciel de CAO) et à l'analyse « Reconnaître les formes ».
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .cancel import checkpoint
import numpy as np
from scipy.optimize import least_squares

from .mesh import Mesh

KINDS = {"plane": "plan", "cylinder": "cylindre", "cone": "cône", "sphere": "sphère", "torus": "tore"}
_AXES = np.eye(3)
_DEBUG = False


@dataclass
class Primitive:
    kind: str                 # plane / cylinder / cone / sphere / torus
    point: np.ndarray         # plan : point ; cylindre : point de l'axe ; cône : sommet ; sphère, tore : centre
    axis: np.ndarray          # plan : normale ; cylindre / cône / tore : direction de l'axe ; sphère : (0, 0, 1)
    radius: float = 0.0       # cylindre / sphère ; tore : grand rayon (axe → centre du tube) ; cône : 0
    angle: float = 0.0        # cône : demi-angle (rad)
    rms: float = 0.0
    max_err: float = 0.0
    minor: float = 0.0        # tore : petit rayon (rayon du tube = rayon du congé)

    def residuals(self, P: np.ndarray) -> np.ndarray:
        return _res(self.kind, self.point, self.axis, self.radius, self.angle, P, self.minor)

    def normals(self, P: np.ndarray) -> np.ndarray:
        """Normale (au signe près) de la forme aux points P."""
        if self.kind == "plane":
            return np.broadcast_to(self.axis, P.shape)
        w = P - self.point
        if self.kind == "sphere":
            return w / np.maximum(np.linalg.norm(w, axis=1), 1e-300)[:, None]
        h = w @ self.axis
        radial = w - h[:, None] * self.axis
        radial /= np.maximum(np.linalg.norm(radial, axis=1), 1e-300)[:, None]
        if self.kind == "cylinder":
            return radial
        if self.kind == "torus":
            t = w - self.radius * radial            # du cercle central du tube vers le point
            return t / np.maximum(np.linalg.norm(t, axis=1), 1e-300)[:, None]
        return radial * np.cos(self.angle) - self.axis * np.sin(self.angle)

    def describe(self) -> str:
        if self.kind == "plane":
            return "plan"
        if self.kind == "cylinder":
            return f"cylindre Ø {2 * self.radius:.3f}"
        if self.kind == "sphere":
            return f"sphère Ø {2 * self.radius:.3f}"
        if self.kind == "torus":
            return f"tore r {self.minor:.3f} (R {self.radius:.3f})"
        return f"cône {np.degrees(2 * self.angle):.2f}°"


def _res(kind, p0, d, r, ang, P, minor=0.0):
    w = P - p0
    if kind == "plane":
        return w @ d
    if kind == "sphere":
        return np.linalg.norm(w, axis=1) - r
    h = w @ d
    rho = np.linalg.norm(w - h[:, None] * d, axis=1)
    if kind == "cylinder":
        return rho - r
    if kind == "torus":
        return np.hypot(rho - r, h) - minor
    return rho * np.cos(ang) - h * np.sin(ang)


def _jac(kind, x, P):
    """Jacobienne exacte des résidus (sinon scipy la calcule par différences finies : 9 évaluations de plus
    par itération). x : [point(3), direction non normée(3), paramètres…] comme dans les ajustements."""
    p0 = x[:3]
    w = P - p0
    if kind == "sphere":
        n = np.linalg.norm(w, axis=1)
        J = np.empty((len(P), 4))
        J[:, :3] = -w / np.maximum(n, 1e-300)[:, None]
        J[:, 3] = -1.0
        return J
    a = x[3:6]
    na = max(np.linalg.norm(a), 1e-300)
    d = a / na
    h = w @ d
    q = w - h[:, None] * d
    rho = np.maximum(np.linalg.norm(q, axis=1), 1e-300)
    u = q / rho[:, None]
    proj = np.eye(3) - np.outer(d, d)

    def chain(g):               # dérivée / d (unitaire) → dérivée / a (non normé)
        return (g @ proj) / na
    J = np.empty((len(P), 7 if kind != "torus" else 8))
    if kind == "cylinder":
        J[:, :3] = -u
        J[:, 3:6] = chain(-h[:, None] * u)
        J[:, 6] = -1.0
    elif kind == "cone":
        c, s_ = np.cos(x[6]), np.sin(x[6])
        J[:, :3] = -c * u + s_ * d
        J[:, 3:6] = chain(c * (-h[:, None] * u) - s_ * w)
        J[:, 6] = -rho * s_ - h * c
    else:                       # tore : x = [centre, axe, R, r]
        e = np.maximum(np.hypot(rho - x[6], h), 1e-300)
        e1, e2 = (rho - x[6]) / e, h / e
        J[:, :3] = -e1[:, None] * u - e2[:, None] * d
        J[:, 3:6] = chain(e1[:, None] * (-h[:, None] * u) + e2[:, None] * w)
        J[:, 6] = -e1
        J[:, 7] = -1.0
    return J


def _unit(x):
    return x / max(np.linalg.norm(x), 1e-300)


# ================================================================= ajustements
def fit_plane(P, N=None, W=None, C=None):
    c = P.mean(0)
    _, _, vt = np.linalg.svd(P - c, full_matrices=False)
    n = vt[2]
    if N is not None and (N @ n).sum() < 0:
        n = -n
    return Primitive("plane", c, n)


def fit_sphere(P, N=None, W=None, C=None):
    A = np.c_[2 * P, np.ones(len(P))]
    b = (P * P).sum(1)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    c = sol[:3]
    r = float(np.sqrt(max(sol[3] + c @ c, 1e-300)))
    f = least_squares(lambda x: np.linalg.norm(P - x[:3], axis=1) - x[3], np.r_[c, r], method="lm",
                      jac=lambda x: _jac("sphere", x, P))
    return Primitive("sphere", f.x[:3], np.array([0.0, 0.0, 1.0]), float(abs(f.x[3])))


def _circle2d(Q):
    A = np.c_[2 * Q, np.ones(len(Q))]
    b = (Q * Q).sum(1)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    c = sol[:2]
    return c, float(np.sqrt(max(sol[2] + c @ c, 1e-300)))


def fit_cylinder(P, N, W=None, C=None):
    W = np.ones(len(N)) if W is None else W
    M = (N * W[:, None]).T @ N
    ev, evec = np.linalg.eigh(M)
    if ev[0] > 0.05 * ev.sum():           # normales pas dans un plan : pas un cylindre
        return None
    d = evec[:, 0]
    u = _unit(np.cross(d, _AXES[np.argmin(np.abs(d))]))
    v = np.cross(d, u)
    c2, r = _circle2d(np.c_[P @ u, P @ v])
    p0 = c2[0] * u + c2[1] * v

    def f(x):
        return _res("cylinder", x[:3], _unit(x[3:6]), x[6], 0, P)
    s = least_squares(f, np.r_[p0, d, r], method="lm", max_nfev=400, jac=lambda x: _jac("cylinder", x, P))
    d = _unit(s.x[3:6])
    p0 = s.x[:3]
    p0 = p0 + d * ((P - p0) @ d).mean()      # point de l'axe au milieu de la zone
    return Primitive("cylinder", p0, d, float(abs(s.x[6])))


def fit_cone(P, N, W=None, C=None):
    W = np.ones(len(N)) if W is None else W
    mu = np.average(N, axis=0, weights=W)
    cov = ((N - mu) * W[:, None]).T @ (N - mu)
    ev, evec = np.linalg.eigh(cov)
    d = evec[:, 0]
    s0 = float(np.average(N @ d, weights=W))      # = ± sin(demi-angle)
    if abs(s0) < 0.01 or abs(s0) > 0.995:
        return None                               # cylindre ou plan
    # sommet : tous les plans tangents (centre de triangle, normale) passent par lui
    C = P if C is None or len(C) != len(N) else C
    if len(C) != len(N):
        return None
    Cn = (C * N).sum(1)
    apex, *_ = np.linalg.lstsq(N * W[:, None], Cn * W, rcond=None)
    h = (P - apex) @ d
    if np.median(h) < 0:
        d = -d
        h = -h
    rho = np.linalg.norm((P - apex) - h[:, None] * d, axis=1)
    ang = float(np.arctan2((rho * h).sum(), (h * h).sum()))

    def f(x):
        return _res("cone", x[:3], _unit(x[3:6]), 0, x[6], P)
    s = least_squares(f, np.r_[apex, d, ang], method="lm", max_nfev=400, jac=lambda x: _jac("cone", x, P))
    d = _unit(s.x[3:6])
    ang = float(s.x[6])
    if ang < 0:
        d, ang = -d, -ang
    if not (np.radians(0.5) < ang < np.radians(89.0)):
        return None
    return Primitive("cone", s.x[:3], d, 0.0, ang)


def _torus_from_axis(P, a, d):
    """Axe connu (point a, direction d) : cercle ajusté dans le demi-plan (distance à l'axe, hauteur)."""
    w = P - a
    h = w @ d
    rho = np.linalg.norm(w - h[:, None] * d, axis=1)
    (R, h0), r = _circle2d(np.c_[rho, h])
    return a + h0 * d, float(R), float(r)


def fit_torus(P, N, W=None, C=None):
    """Tore (congé de révolution) : les normales coupent toutes l'axe → axe par coordonnées de Plücker
    (système linéaire), puis cercle du tube dans le demi-plan, puis moindres carrés géométriques."""
    if C is None or len(C) != len(N) or len(N) < 8:
        return None
    W = np.ones(len(N)) if W is None else W
    sw = np.sqrt(W / max(W.max(), 1e-300))[:, None]
    A = np.c_[np.cross(C, N), N] * sw          # droite (n, C × n) coupe l'axe (d, m) : d·(C×n) + m·n = 0
    _, sv, vt = np.linalg.svd(A, full_matrices=False)
    x = vt[-1]
    nd = np.linalg.norm(x[:3])
    if nd < 1e-9:
        return None
    d, m = x[:3] / nd, x[3:] / nd
    a = np.cross(d, m)                         # pied de l'axe (point le plus proche de l'origine)
    c, R, r = _torus_from_axis(P, a, d)
    if not (np.isfinite(R) and np.isfinite(r)) or r <= 0 or R <= 0:
        return None

    def f(x):
        return _res("torus", x[:3], _unit(x[3:6]), x[6], 0, P, x[7])
    s = least_squares(f, np.r_[c, d, R, r], method="lm", max_nfev=600, jac=lambda x: _jac("torus", x, P))
    d = _unit(s.x[3:6])
    R, r = float(abs(s.x[6])), float(abs(s.x[7]))
    if r <= 0 or R <= 0.05 * r:
        return None                            # dégénéré : c'est une sphère
    return Primitive("torus", s.x[:3], d, R, 0.0, minor=r)


# ================================================================= intention de conception
def _snap_axis(d, tol_deg=0.5):
    k = int(np.argmax(np.abs(d)))
    if abs(d[k]) >= np.cos(np.radians(tol_deg)):
        return _AXES[k] * np.sign(d[k])
    return d


def _snap_value(x, tol):
    for step in (1.0, 0.5, 0.1, 0.05, 0.01, 0.005, 0.001):
        y = round(x / step) * step
        if abs(y - x) <= tol and y > 0:
            return y
    return x


def snap(pr: Primitive, P: np.ndarray, tol: float) -> Primitive:
    """Axes sur X / Y / Z, rayons arrondis, si la forme reste dans la tolérance."""
    cand = Primitive(pr.kind, pr.point.copy(), pr.axis.copy(), pr.radius, pr.angle, minor=pr.minor)
    if pr.kind == "torus":
        cand.axis = _snap_axis(pr.axis)
        if not np.array_equal(cand.axis, pr.axis):
            cand.point, cand.radius, cand.minor = _torus_from_axis(P, pr.point, cand.axis)
        cand.radius = _snap_value(cand.radius, tol / 4)
        cand.minor = _snap_value(cand.minor, tol / 4)
    if pr.kind in ("plane", "cylinder", "cone"):
        cand.axis = _snap_axis(pr.axis)
    if cand.kind == "plane" and not np.array_equal(cand.axis, pr.axis):
        cand.point = pr.point.copy()
        cand.point = cand.point + cand.axis * float(((P - cand.point) @ cand.axis).mean())
    if cand.kind in ("cylinder", "sphere"):
        if cand.kind == "cylinder" and not np.array_equal(cand.axis, pr.axis):
            # axe redressé : on recale le point de l'axe et le rayon dans le plan perpendiculaire
            d = cand.axis
            u = _unit(np.cross(d, _AXES[np.argmin(np.abs(d))]))
            v = np.cross(d, u)
            c2, r = _circle2d(np.c_[P @ u, P @ v])
            cand.point = c2[0] * u + c2[1] * v + d * float((P @ d).mean())
            cand.radius = r
        cand.radius = _snap_value(cand.radius, tol / 4)
    if cand.kind == "cone":
        deg = _snap_value(np.degrees(cand.angle), 0.02)
        cand.angle = np.radians(deg)
    r = np.abs(cand.residuals(P))
    r0 = np.abs(pr.residuals(P))
    if np.percentile(r, 98) <= max(tol, np.percentile(r0, 98) * 1.05):
        return cand
    return pr


# ================================================================= meilleure forme
def fit_best(P: np.ndarray, N: np.ndarray, W: np.ndarray, tol: float, extent: float, C=None, kinds=None):
    """Forme la plus simple qui passe à moins de tol de 98 % des sommets, ou None.

    P : sommets (sur la surface pour un maillage issu de CAO) ; N, W, C : normale, aire, centre des triangles."""
    if len(P) < 3:
        return None
    Pall = P
    if len(P) > 4000:          # grosse zone : ajustement sur un échantillon, contrôle sur tous les points
        rng = np.random.default_rng(0)
        P = P[rng.choice(len(P), 4000, replace=False)]
        if len(N) > 4000:
            sel = rng.choice(len(N), 4000, replace=False)
            N, W = N[sel], W[sel]
            C = None if C is None else C[sel]      # C : un centre par triangle, comme N et W
    flat_dev = None
    for fit in (fit_plane, fit_cylinder, fit_cone, fit_sphere, fit_torus):
        if fit is not fit_plane and len(P) < 6:
            break
        if kinds is not None and fit is not fit_plane and fit.__name__[4:] not in kinds:
            continue
        try:
            pr = fit(P, N, W, C)
        except (np.linalg.LinAlgError, ValueError):
            pr = None
        if pr is None:
            continue
        if pr.kind in ("cylinder", "sphere", "torus") and not (1e-4 * extent < pr.radius < 50 * extent):
            continue
        if pr.kind == "torus" and not (1e-4 * extent < pr.minor < extent):
            continue
        r = np.abs(pr.residuals(P))
        if pr.kind == "plane":
            flat_dev = float(np.percentile(r, 98))
        elif flat_dev is not None and flat_dev < 3 * tol:
            return None     # presque plat : une courbure dans le bruit n'est pas une vraie forme
        if kinds is not None and pr.kind not in kinds:
            continue
        if np.percentile(r, 98) <= tol and r.max() <= 4 * tol and _normals_agree(pr, N, W, C):
            pr = snap(pr, P, tol)
            r = np.abs(pr.residuals(Pall))
            if np.percentile(r, 98) > tol or r.max() > 4 * tol:
                continue
            pr.rms, pr.max_err = float(np.sqrt((r * r).mean())), float(r.max())
            return pr
    return None


def _normals_agree(pr, N, W, C) -> bool:
    """Les triangles doivent être orientés comme la forme (évite qu'un disque en éventail, dont tous les
    sommets sont sur le bord d'une sphère, passe pour une sphère)."""
    if C is None or N is None or len(C) != len(N) or pr.kind == "plane":
        return True
    W = np.ones(len(N)) if W is None else W
    ok = np.abs((pr.normals(C) * N).sum(1)) >= np.cos(np.radians(15))
    return W[ok].sum() >= 0.9 * W.sum()


# ================================================================= segmentation
def _adjacency(mesh: Mesh):
    f = mesh.faces
    he = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    owner = np.tile(np.arange(len(f)), 3)
    key = np.minimum(he[:, 0], he[:, 1]).astype(np.int64) * (mesh.n_vertices + 1) + np.maximum(he[:, 0], he[:, 1])
    o = np.argsort(key, kind="stable")
    ks, fs = key[o], owner[o]
    same = ks[1:] == ks[:-1]
    a, b = fs[:-1][same], fs[1:][same]
    nbr = [[] for _ in range(len(f))]
    for x, y in zip(a.tolist(), b.tolist()):
        nbr[x].append(y)
        nbr[y].append(x)
    return nbr


def _components(faces, nbr):
    allowed = set(faces.tolist())
    seen, out = set(), []
    for s in faces.tolist():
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
        out.append(np.array(cur))
    return out


class OrganicShape(ValueError):
    """La pièce n'est pas faite de formes simples (surface organique, sculptée, scannée…)."""


def segment_primitives(mesh: Mesh, tol: float, sharp_deg: float = 30.0, progress=None, time_budget: float = 60.0,
                       max_zones: int | None = None):
    """Découpe la surface en zones, chacune reconnue comme forme exacte si possible.

    Renvoie (label par face, liste des Primitive ou None par label). time_budget (s) : au-delà, les zones
    restantes ne sont plus fusionnées (grosse forme organique : elles restent en B-spline).
    max_zones : au-delà de ce nombre de morceaux, OrganicShape est levée tout de suite (une pièce mécanique en
    compte quelques dizaines ; une surface organique se morcelle en milliers : inutile d'aller au bout)."""
    import time
    deadline = time.time() + time_budget
    v, f = mesh.vertices, mesh.faces
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    area = np.linalg.norm(n, axis=1) / 2
    fn = n / np.maximum(2 * area, 1e-300)[:, None]
    cent = v[f].mean(1)
    nbr = _adjacency(mesh)
    cs = np.cos(np.radians(sharp_deg))
    cs3 = np.cos(np.radians(sharp_deg / 3))     # arête vive : aussi visible sur les normales lissées
    extent = float(np.linalg.norm(np.ptp(v, axis=0)))

    def data(faces):
        vid = np.unique(f[faces].reshape(-1))
        return v[vid], fn[faces], area[faces], vid

    def try_fit(faces, kinds=None):
        P, N, W, _ = data(faces)
        return fit_best(P, N, W, tol, extent, cent[faces], kinds)

    cos_grow = np.cos(np.radians(30))     # la zone est déjà lisse : la normale ne sert qu'à écarter l'autre côté

    def grow(seed, pr, allowed):
        """Étend une forme reconnue aux triangles voisins qui sont dessus (sommets à moins de tol, normale
        d'accord) ; l'ajustement est refait à chaque doublement de la zone."""
        cur = set(seed.tolist())
        q = deque(cur)
        next_refit = 2 * len(cur)
        while q:
            x = q.popleft()
            for y in nbr[x]:
                if y in cur or y not in allowed:
                    continue
                if np.abs(pr.residuals(v[f[y]])).max() > 1.5 * tol:     # bruit : quelques sommets au-delà
                    continue
                if abs(pr.normals(cent[y][None])[0] @ fn[y]) < cos_grow:
                    continue
                cur.add(y)
                q.append(y)
                if len(cur) >= next_refit:
                    nxt = try_fit(np.fromiter(cur, np.int64), {pr.kind})
                    if nxt is not None and nxt.kind == pr.kind:
                        pr = nxt
                    next_refit = 2 * len(cur)
        return np.fromiter(cur, np.int64), pr

    def grow_split(comp):
        """Zone lisse mêlant plusieurs formes raccordées en tangence (alésage + congé torique + plan…) :
        germes (petits morceaux de normales proches) ajustés, puis étendus tant que les triangles restent
        sur la forme ; le reste en forme libre."""
        left = set(comp.tolist())
        # Germes ajustés d'abord, puis étendus du plus exact au moins exact : sur un maillage de CAO une vraie
        # face colle à 0,000 mm, alors qu'un germe à cheval sur un alésage et son congé n'est approché (fausse
        # sphère, faux cylindre…) qu'à la tolérance près. À exactitude égale (bruit d'un scan), le plus grand.
        cand = []
        for sc in _cone_split(comp, fn, area, nbr, 20.0):
            if time.time() > deadline:
                break
            if len(sc) < 4:          # 2-3 triangles s'ajustent toujours sur un plan : pas un germe fiable
                continue
            pr = try_fit(sc)
            if pr is not None:
                q = round(float(pr.max_err) / (0.25 * tol))
                cand.append((q, -float(area[sc].sum()), len(cand), sc, pr))
        import heapq
        heapq.heapify(cand)
        while cand:
            checkpoint()
            _, _, k0, sc0, pr = heapq.heappop(cand)
            sc = np.array([x for x in sc0.tolist() if x in left], np.int64)
            if len(sc) < 4:
                continue
            if len(sc) < len(sc0):
                # entamé par une croissance précédente : ré-ajusté sur ce qui lui reste et reclassé
                pr = try_fit(sc)
                if pr is not None:
                    heapq.heappush(cand, (round(float(pr.max_err) / (0.25 * tol)), -float(area[sc].sum()), k0, sc, pr))
                continue
            got, pr = grow(sc, pr, left)
            if _DEBUG:
                print("   germe", len(sc), pr.describe(), f"(max {pr.max_err:.4f})", "→", len(got), "triangles", flush=True)
            fin = try_fit(got, {pr.kind})
            if fin is None or fin.kind != pr.kind:
                got, fin = sc, pr
            assign(got, fin)
            left -= set(got.tolist())
        rest = np.fromiter(left, np.int64) if left else np.zeros(0, np.int64)
        for c in _components(rest, nbr) if len(rest) else []:
            assign(c, try_fit(c) if len(c) >= 2 else None)

    # paires de triangles voisins (une fois, vectorisé)
    ea = np.repeat(np.arange(len(f)), [len(n_) for n_ in nbr])
    eb = np.fromiter((y for n_ in nbr for y in n_), np.int64, count=len(ea))
    # normales lissées sur les voisins : le bruit d'un scan ne crée pas de fausses arêtes vives
    fs = fn * area[:, None]
    acc = fs.copy()
    np.add.at(acc, ea, fs[eb])
    fsm = acc / np.maximum(np.linalg.norm(acc, axis=1), 1e-300)[:, None]

    # 1) zones lisses : séparées par les arêtes vives (composantes connexes du graphe des arêtes douces)
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    soft = ((fn[ea] * fn[eb]).sum(1) >= cs) | ((fsm[ea] * fsm[eb]).sum(1) >= cs3)
    g = coo_matrix((np.ones(int(soft.sum())), (ea[soft], eb[soft])), shape=(len(f), len(f)))
    k, comp_lab = connected_components(g, directed=False)
    # numérotation : zone de plus grande aire d'abord (comme avant)
    za = np.bincount(comp_lab, weights=area, minlength=k)
    rank = np.empty(k, np.int64)
    rank[np.argsort(-za, kind="stable")] = np.arange(k)
    smooth = rank[comp_lab]

    label = -np.ones(len(f), np.int64)
    prims: list = []

    def assign(faces, pr):
        label[faces] = len(prims)
        prims.append(pr)
        if max_zones is not None and len(prims) > max_zones:
            raise OrganicShape(f"forme organique : plus de {max_zones} morceaux sans forme simple commune")

    # plans exacts : composantes connexes du graphe « voisins coplanaires » (normales à 0,5° près, centres sur
    # le même plan à tol près), calculées une fois pour toute la pièce ; chaque morceau est vérifié par un
    # ajustement avant d'être gardé (une dérive lente sur une surface courbe y échoue)
    cop = ((fn[ea] * fn[eb]).sum(1) >= np.cos(np.radians(0.5))) &         (np.abs(((cent[eb] - cent[ea]) * fn[ea]).sum(1)) <= tol)
    gp = coo_matrix((np.ones(int(cop.sum())), (ea[cop], eb[cop])), shape=(len(f), len(f)))
    _, plane_lab = connected_components(gp, directed=False)

    def planar_pieces(faces):
        """Plans exacts dans une zone lisse (raccordés tangentiellement à des congés, par ex.)."""
        o = faces[np.argsort(plane_lab[faces], kind="stable")]
        cuts = np.flatnonzero(np.diff(plane_lab[o])) + 1
        return sorted(np.split(o, cuts), key=lambda p: -area[p].sum())

    order = np.argsort(smooth, kind="stable")
    groups = np.split(order, np.flatnonzero(np.diff(smooth[order])) + 1)     # triangles de chaque zone lisse
    for i in range(k):
        checkpoint()
        if progress:
            progress(i, k)
        faces = groups[i]
        pr = try_fit(faces)
        if pr is not None:
            assign(faces, pr)
            continue
        # 2) la zone mélange plusieurs formes : plans d'abord, puis le reste par morceaux
        pieces = planar_pieces(faces)
        rest = []
        a_zone = float(area[faces].sum())
        for p in pieces:
            fr = area[p].sum() / a_zone
            # un rectangle de CAO = 2 grands triangles ; dans du bruit, 1-2 petits triangles plats ne font pas un plan
            if fr >= 0.01 and (len(p) >= 3 or np.sqrt(area[p].sum()) >= 100 * tol):
                pr = try_fit(p)
                if pr is not None and pr.kind == "plane":
                    assign(p, pr)
                    continue
            rest.append(p)
        rest = np.concatenate(rest) if rest else np.zeros(0, np.int64)
        for comp in _components(rest, nbr) if len(rest) else []:
            pr = try_fit(comp)
            if pr is not None:
                assign(comp, pr)
                continue
            # 3) formes raccordées en tangence : germes étendus ; le reste en forme libre
            if _DEBUG:
                print("zone mixte", len(comp), "triangles, centre", np.round(cent[comp].mean(0), 1), flush=True)
            grow_split(comp)
    def _peel():
        """Zone « compliquée » (sphère, tore, cône) à cheval sur une forme plus simple voisine (faux tore
        couvrant le bas d'un congé ET un bout d'alésage, à cause du bruit) : ses triangles qui sont sur la forme
        simple lui sont rendus, de proche en proche depuis la frontière ; le reste est ré-ajusté."""
        cos_n = np.cos(np.radians(10))
        for li, pr in enumerate(prims):
            if pr is None or _COMPLEXITY[pr.kind] < 2:
                continue
            mine = np.flatnonzero(label == li)
            if not len(mine):
                continue
            mine_set = set(mine.tolist())
            moved = False
            for _ in range(2):
                frontier = [(x, label[y]) for x in mine_set for y in nbr[x]
                            if label[y] != li and prims[label[y]] is not None
                            and _COMPLEXITY[prims[label[y]].kind] < _COMPLEXITY[pr.kind]]
                if not frontier:
                    break
                q = deque(frontier)
                while q:
                    x, lj = q.popleft()
                    if x not in mine_set:
                        continue
                    o = prims[lj]
                    if np.abs(o.residuals(v[f[x]])).max() > tol or abs(o.normals(cent[x][None])[0] @ fn[x]) < cos_n:
                        continue
                    label[x] = lj
                    mine_set.discard(x)
                    moved = True
                    q.extend((y, lj) for y in nbr[x] if y in mine_set)
            if not moved:
                continue
            rest = np.fromiter(mine_set, np.int64)
            if not len(rest):
                prims[li] = None
                continue
            # le reste doit rester une forme de même nature (un vrai congé dont on a rogné la tangence reste un
            # tore) ou devenir minuscule ; sinon on annule (la zone était juste, c'est la voisine qui débordait)
            nxt = try_fit(rest, {pr.kind}) if len(rest) >= 4 else None
            if nxt is not None and nxt.kind == pr.kind:
                prims[li] = nxt
            elif area[rest].sum() <= 0.1 * area[mine].sum():
                prims[li] = None     # forme libre, rattachée ensuite à une voisine si possible
            else:
                label[mine] = li

    # 4) morceaux libres voisins d'une forme exacte et compatibles avec elle : rattachés
    zones = _Zones(label, mesh)
    _absorb(zones, prims, mesh, tol)
    _merge_same(zones, prims, mesh, tol, extent, deadline)
    _refine_borders(label, prims, nbr, mesh)
    # 2e passe : une fois les bords rendus à la bonne forme, les fragments d'une même face (bruit d'un scan)
    # ne contiennent plus de triangles du congé voisin et se laissent réunir
    _peel()
    zones = _Zones(label, mesh)
    _absorb(zones, prims, mesh, tol, small=0.35)
    _merge_same(zones, prims, mesh, tol, extent, deadline)
    _refine_borders(label, prims, nbr, mesh)
    _connect(label, area, ea, eb)
    uniq, label = np.unique(label, return_inverse=True)
    return label.reshape(-1), [prims[u] for u in uniq.tolist()]


def _connect(label, area, ea, eb, passes: int = 4):
    """Chaque zone d'un seul tenant : les îlots détachés d'une zone (quelques triangles laissés de l'autre côté
    d'une voisine par les rattachements successifs) rejoignent la zone qui les entoure le plus. Une face STEP
    est un morceau connexe : un îlot en ferait une face minuscule, mal bordée, souvent refusée."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    n = len(label)
    for _ in range(passes):
        same = label[ea] == label[eb]
        g = coo_matrix((np.ones(int(same.sum())), (ea[same], eb[same])), shape=(n, n))
        _, comp = connected_components(g, directed=False)
        # composante principale de chaque zone = la plus grande aire
        ca = np.bincount(comp, weights=area)
        cl = np.full(len(ca), -1, np.int64)
        cl[comp] = label
        order = np.argsort(-ca, kind="stable")
        main = set()
        seen = set()
        for c in order.tolist():
            l = int(cl[c])
            if l not in seen:
                seen.add(l)
                main.add(c)
        isl = np.array([c not in main for c in range(len(ca))])
        if not isl.any():
            return
        # îlot → zone voisine la plus présente sur son pourtour
        cross = ~same & isl[comp[ea]]
        if not cross.any():
            return
        ci, lj = comp[ea[cross]], label[eb[cross]]
        key = ci * (int(label.max()) + 1) + lj
        u, cnt = np.unique(key, return_counts=True)
        o = np.lexsort((-cnt, u // (int(label.max()) + 1)))
        u, cnt = u[o], cnt[o]
        first = np.ones(len(u), bool)
        first[1:] = (u[1:] // (int(label.max()) + 1)) != (u[:-1] // (int(label.max()) + 1))
        tgt = np.full(len(ca), -1, np.int64)
        L = int(label.max()) + 1
        tgt[u[first] // L] = u[first] % L
        mv = tgt[comp] >= 0
        if not mv.any():
            return
        label[mv] = tgt[comp[mv]]


def _refine_borders(label, prims, nbr, mesh, passes: int = 3):
    """Triangles de bord rendus à la forme voisine qui les décrit nettement mieux (la première rangée d'un
    congé reste à moins de la tolérance du cylindre qu'il prolonge : elle revient au tore)."""
    v, f = mesh.vertices, mesh.faces
    count = np.bincount(label, minlength=len(prims))
    for _ in range(passes):
        border = [x for x in range(len(f)) if any(label[y] != label[x] for y in nbr[x])]             if len(f) < 50_000 else np.flatnonzero(_border_mask(label, mesh)).tolist()
        moved = 0
        for x in border:
            a = label[x]
            if count[a] <= 1:
                continue
            P = v[f[x]]
            ea = np.abs(prims[a].residuals(P)).max() if prims[a] is not None else np.inf
            best = None
            for y in nbr[x]:
                b = label[y]
                if b == a or prims[b] is None:
                    continue
                pb = prims[b]
                eb = np.abs(pb.residuals(P)).max()
                if eb <= pb.max_err * 1.5 + 1e-9 and eb < 0.5 * ea and (best is None or eb < best[0]):
                    best = (eb, b)
            if best is not None:
                label[x] = best[1]
                count[a] -= 1
                count[best[1]] += 1
                moved += 1
        if not moved:
            break


def _border_mask(label, mesh):
    f = mesh.faces
    he = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    owner = np.tile(np.arange(len(f)), 3)
    key = np.minimum(he[:, 0], he[:, 1]).astype(np.int64) * (mesh.n_vertices + 1) + np.maximum(he[:, 0], he[:, 1])
    o = np.argsort(key, kind="stable")
    same = key[o][1:] == key[o][:-1]
    a, b = owner[o][:-1][same], owner[o][1:][same]
    m = label[a] != label[b]
    out = np.zeros(len(f), bool)
    out[a[m]] = True
    out[b[m]] = True
    return out


def _cone_split(faces, fn, area, nbr, cone_deg):
    allowed = set(faces.tolist())
    lab = {}
    out = []
    cc = np.cos(np.radians(cone_deg))
    for s in faces[np.argsort(-area[faces])].tolist():
        if s in lab:
            continue
        lab[s] = len(out)
        cur, q, acc = [s], deque([s]), fn[s] * area[s]
        while q:
            x = q.popleft()
            for y in nbr[x]:
                if y in allowed and y not in lab and fn[y] @ _unit(acc) >= cc:
                    lab[y] = len(out)
                    acc = acc + fn[y] * area[y]
                    cur.append(y)
                    q.append(y)
        out.append(np.array(cur))
    return out


class _Zones:
    """Zones (étiquettes) : faces de chacune et voisinage entre zones, tenus à jour à chaque fusion."""

    def __init__(self, label, mesh):
        f = mesh.faces
        he = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
        owner = np.tile(np.arange(len(f)), 3)
        key = np.minimum(he[:, 0], he[:, 1]).astype(np.int64) * (mesh.n_vertices + 1) + np.maximum(he[:, 0], he[:, 1])
        o = np.argsort(key, kind="stable")
        same = key[o][1:] == key[o][:-1]
        self.fa, self.fb = owner[o][:-1][same], owner[o][1:][same]
        self.label = label
        order = np.argsort(label, kind="stable")
        cuts = np.flatnonzero(np.diff(label[order])) + 1
        self.members = {int(label[g[0]]): g for g in np.split(order, cuts) if len(g)}
        la, lb = label[self.fa], label[self.fb]
        m = la != lb
        pairs = np.unique(np.sort(np.stack([la[m], lb[m]], 1), 1), axis=0)
        self.adj = {k: set() for k in self.members}
        for a, b in pairs.tolist():
            self.adj[a].add(b)
            self.adj[b].add(a)

    def merge(self, a, b):
        """b rejoint a."""
        self.label[self.members[b]] = a
        self.members[a] = np.concatenate([self.members[a], self.members.pop(b)])
        for n in self.adj.pop(b):
            self.adj[n].discard(b)
            if n != a:
                self.adj[n].add(a)
                self.adj[a].add(n)
        self.adj[a].discard(b)
        self.adj[a].discard(a)


_COMPLEXITY = {"plane": 0, "cylinder": 1, "cone": 2, "sphere": 3, "torus": 4}


def _absorb(zones, prims, mesh, tol, small: float = 0.0):
    """Morceaux libres (ou minuscules) rattachés à une forme voisine compatible.

    small > 0 : une zone reconnue mais d'aire inférieure à `small` × celle d'une voisine est aussi rattachée à
    celle-ci si ses sommets sont sur la forme de la voisine (fragment d'une grande face, faussement reconnu
    comme sphère ou tore à cause du bruit). La forme de la voisine, ajustée sur une grande surface, n'est pas
    ré-ajustée : c'est elle la référence."""
    v, f = mesh.vertices, mesh.faces
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    ar = np.linalg.norm(fn, axis=1)
    fn = fn / np.maximum(ar, 1e-300)[:, None]
    cent = v[f].mean(1)
    changed = True
    while changed:
        changed = False
        for li in list(zones.members):
            checkpoint()
            if li not in zones.members:
                continue
            faces = zones.members[li]
            tiny = prims[li] is None or len(faces) <= 2
            if not tiny and small <= 0:
                continue
            a_li = ar[faces].sum()
            P = v[np.unique(f[faces].reshape(-1))]
            for lj in sorted(zones.adj[li], key=lambda j: -len(zones.members[j])):
                q = prims[lj]
                if q is None:
                    continue
                # plus petite que la voisine, ou plus compliquée qu'elle (un « tore » que le cylindre voisin
                # décrit aussi bien n'est qu'un morceau de ce cylindre)
                simpler = _COMPLEXITY[q.kind] < _COMPLEXITY[prims[li].kind] if not tiny else True
                if not tiny and not simpler and a_li > small * ar[zones.members[lj]].sum():
                    continue
                # miette (< 3 % de la voisine) : tolérance doublée, le bruit pèse plus sur quelques triangles
                crumb = small > 0 and a_li <= 0.03 * ar[zones.members[lj]].sum()
                if np.percentile(np.abs(q.residuals(P)), 98) <= (2 * tol if crumb else tol) and                         (tiny or crumb or _normals_agree(q, fn[faces], ar[faces], cent[faces])):
                    zones.merge(lj, li)
                    prims[li] = None
                    changed = True
                    break


def _merge_same(zones, prims, mesh, tol, extent, deadline=None):
    """Zones voisines réunies si UNE forme ajustée sur l'ensemble reste dans la tolérance (plan coupé par du
    bruit, cylindre ou cône en morceaux…). Deux formes libres ne sont essayées que si elles sont petites."""
    import heapq
    import time
    v, f = mesh.vertices, mesh.faces
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    ar = np.linalg.norm(fn, axis=1)
    fn = fn / np.maximum(ar, 1e-300)[:, None]
    cent = v[f].mean(1)
    heap = [(-(len(zones.members[a]) + len(zones.members[b])), a, b)
            for a in zones.adj for b in zones.adj[a] if a < b]
    heapq.heapify(heap)
    failed = set()
    while heap:
        checkpoint()
        if deadline is not None and time.time() > deadline:
            break
        _, a, b = heapq.heappop(heap)
        if a not in zones.members or b not in zones.members or b not in zones.adj[a] or (a, b) in failed:
            continue
        pa, pb = prims[a], prims[b]
        kinds = None if pa is None and pb is None else {(pa or pb).kind}
        if pa is not None and pb is not None and (pa.kind != pb.kind or (pa.kind == "plane" and
                                                                         abs(pa.axis @ pb.axis) < np.cos(np.radians(10)))):
            # deux formes différentes : en général deux vraies faces (alésage / congé…). Exception : un petit
            # fragment (bruit d'un scan) qui n'est qu'un morceau de la grande forme voisine mal ajusté seul
            # (faux tore à grand rayon sur un alésage…) ; on n'essaie alors QUE la forme de la grande zone
            sa, sb = ar[zones.members[a]].sum(), ar[zones.members[b]].sum()
            big = pa if sa >= sb else pb
            if min(sa, sb) > 0.35 * max(sa, sb) or (big.kind == "plane" and min(sa, sb) > 0.05 * max(sa, sb)):
                continue
            kinds = {big.kind}
        if pa is None and pb is None and len(zones.members[a]) + len(zones.members[b]) > 3000:
            continue          # forme libre : on ne cherche pas plus loin sur les grosses zones
        faces = np.concatenate([zones.members[a], zones.members[b]])
        P = v[np.unique(f[faces].reshape(-1))]
        pr = fit_best(P, fn[faces], ar[faces] / 2, tol, extent, cent[faces], kinds)
        if pr is not None and (kinds is None or pr.kind in kinds):
            zones.merge(a, b)
            prims[a], prims[b] = pr, None
            failed = {q for q in failed if a not in q and b not in q}
            for n in zones.adj[a]:
                x, y = min(a, n), max(a, n)
                heapq.heappush(heap, (-(len(zones.members[x]) + len(zones.members[y])), x, y))
        else:
            failed.add((a, b))


def summary(prims, label, area=None) -> str:
    """« 4 cylindres (Ø 6.000 ×2, Ø 20.000 ×2), 12 plans, 1 cône, 3 formes libres »."""
    from collections import Counter
    present = np.unique(label)
    cnt = Counter()
    dia = Counter()
    free = 0
    for li in present.tolist():
        pr = prims[li]
        if pr is None:
            free += 1
            continue
        cnt[pr.kind] += 1
        if pr.kind in ("cylinder", "sphere"):
            dia[(pr.kind, round(2 * pr.radius, 3))] += 1
        elif pr.kind == "torus":            # congé : son rayon (petit rayon du tore)
            dia[(pr.kind, round(pr.minor, 3))] += 1
    parts = []
    plural = {"plane": "plans", "cylinder": "cylindres", "cone": "cônes", "sphere": "sphères", "torus": "tores"}
    for kind in ("plane", "cylinder", "cone", "sphere", "torus"):
        if cnt[kind]:
            txt = f"{cnt[kind]} {plural[kind] if cnt[kind] > 1 else KINDS[kind]}"
            ds = sorted((d, c) for (k, d), c in dia.items() if k == kind)
            if ds:
                sym = "r" if kind == "torus" else "Ø"
                txt += " (" + ", ".join(f"{sym} {d:.3f}" + (f" ×{c}" if c > 1 else "") for d, c in ds[:6]) + \
                       (", …" if len(ds) > 6 else "") + ")"
            parts.append(txt)
    if free:
        parts.append(f"{free} forme(s) libre(s)")
    return ", ".join(parts) or "aucune zone"
