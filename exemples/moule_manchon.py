"""Recréation du moule de manchon (paramètres par défaut, cas de test) UNIQUEMENT avec les fonctions d'Atlas-Fab.

Chaque étape appelle la fonction exacte qu'appelle le bouton / dialogue d'Atlas-Fab, avec des valeurs tapées.
Rien n'est visé à l'écran. La colonne « GUI » dit où cliquer.
Usage : python exemples/moule_manchon.py <moignon.step> <dossier_sortie>

Suit le générateur de Silicast (moule.py, mode « facettes ») étape par étape : mêmes valeurs par défaut que son cas
de référence (coupe Z = -263,2, angle de joint 0,689°, un tube d'injection, trous d'air). Les contrôles de cohérence
(démoulage, perçages débouchants, épaisseurs, comparaison avec Silicast) sont dans exemples/verifier_moule.py.
Non repris ici : casings EMG et zones de silicone épaissi (options de Silicast, absentes du cas de référence).
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from atlas_fab.core import io                                                   # noqa: E402
from atlas_fab.core.cad import SketchObject, RESULTS, apply_feature, feature_solid, contour_polygon  # noqa: E402
from atlas_fab.core.mesh import Mesh                                            # noqa: E402
from atlas_fab.core import selection as SEL                                     # noqa: E402
from atlas_fab.core.sketch import EXTRUDE_DIRS, preset_plane                    # noqa: E402
from atlas_fab.ops import REGISTRY as OPS                                       # noqa: E402
from atlas_fab.ops.fillet_ops import METHODS                                    # noqa: E402
from atlas_fab.ops.precise_ops import section_centroid                          # noqa: E402
from atlas_fab.ui.sketch_ref import SOURCES, object_contours, _largest          # noqa: E402

SRC, OUT = sys.argv[1], Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
# ---- paramètres (DEFAULTS de moule_manchon + cas de test t_moule.py)
zCut, partAngle, H = -263.2, 0.689, 30.0
erg = dict(angles=(-16, 142, -107), W=20, depth=4.5, Hh=20, Z=5, clear=0.5, inward=3, foot=0.1)
baseClear, liner, shell, ringExtra = 0.3, 3.0, 3.0, 5.0
drain = dict(D=19.35, depth=5, angle=75)
plateT, frameWall, frameLip, frameGap, sideMargin, topMargin, bottomT = 3, 5, 10, 2, 18, 20, 5
boltD, boltPitch, boltOffset = 5, 25, 6.5
rin, rout = 3, 1
tubeID, tubeOD, tubeExt, tubeFree = 6.1, 8.5, 15, 15
airD = 4
a_ = np.radians(-0.689)
X_, Y_ = 20 + 8.924, -24.4 + 28.004
INJ = np.array([np.cos(a_) * X_ - np.sin(a_) * Y_, np.sin(a_) * X_ + np.cos(a_) * Y_, 73.1 - 185.719])

LOG, T0 = [], time.time()
objs: dict[str, Mesh] = {}


def step(gui, what, fn):
    t = time.time()
    r = fn()
    dt = time.time() - t
    nf = getattr(r, "n_faces", None)
    LOG.append(dict(gui=gui, what=what, s=round(dt, 1), **({"triangles": int(nf)} if nf is not None else {})))
    tri = f", {nf} triangles" if nf is not None else ""
    print(f"[{time.time() - T0:7.1f}s] {what}  ({dt:.1f} s{tri})\n            GUI : {gui}", flush=True)
    return r


def op(key, mesh, **p):
    return OPS[key].func(mesh, **p)


def bool_(kind, a, b):
    return OPS["bool_" + kind].func(a, b, cleanup=False, **({"margin": 0.0} if kind == "difference" else {}))


def feat(sk, kind, target, result, **p):
    return apply_feature(feature_solid(sk, kind, p), target, kind, result)


def sketch(name, preset, off):
    return SketchObject(name, preset_plane(preset, off))


def info(name, m):
    lo, hi = m.bounds()
    print(f"            -> {name}: {m.n_faces} tri, vol {m.volume() / 1000:.2f} cm³, "
          f"X {lo[0]:.2f}..{hi[0]:.2f}  Y {lo[1]:.2f}..{hi[1]:.2f}  Z {lo[2]:.2f}..{hi[2]:.2f}, "
          f"fermé={m.boundary_edge_count() == 0}", flush=True)


# =============================================================== 1. import, repère moule, coupe du support
src = step("Fichier › Ouvrir… (STEP)", "Import de Moule_moignon.step", lambda: io.load(SRC)[0])
src = getattr(src, "mesh", src)
info("source", src)
placed = step("Modifier › Transformer précisément… : recentrage « centre de la section à Z » Z = -263,2 ; "
              "rotation Z = -0,689° ; translation Z = +293,2",
              "Repère moule : centre de la section de coupe à l'origine, plan de joint = plan X = 0, coupe à Z = 30",
              lambda: op("transform_precise", src, ref="Centre de la section à la hauteur Z → origine (X, Y)",
                         ref_z=zCut, rz=-partAngle, dz=-(zCut - H)))
C0 = section_centroid(src, zCut)
skin = step("Modifier › Couper par un plan… : plan Z, position 30, garder côté +",
            "Coupe du support d'origine (on garde le moignon au-dessus de Z = 30)",
            lambda: op("plane_cut", placed, plane="Z", value=H, keep="Côté + (au-dessus / devant)"))
info("moignon", skin)

# =============================================================== 2. noyau : support extrudé + ergots + drain
def mk_core():
    sk = sketch("Support", "XY (dessus)", H)
    polys = object_contours(skin, sk.plane, SOURCES[0])
    c = sk.model.add_contour(_largest(polys), 0.0, False, "moignon · section")
    objs["contour_coupe"] = np.asarray(contour_polygon(c))
    return feat(sk, "extrude", skin, RESULTS[1], distance=H, direction=EXTRUDE_DIRS[1])
core0 = step("CAO › Nouvelle esquisse › Plan décalé XY, Z = 30 · « Contour d'un objet… » (moignon, section) · "
             "CAO › Extrusion 30 mm, sens opposé, « Ajouter à l'objet »",
             "Support du noyau : section de coupe extrudée de 30 mm vers le bas", mk_core)
info("noyau sans ergots", core0)
POLY = objs["contour_coupe"]


def mk_ergots(grow=0.0, construction=False):
    sk = sketch("Ergots", "XY (dessus)", erg["Z"] - grow)
    c = sk.model.add_contour(POLY, 0.0, True, "noyau · section")
    for a in erg["angles"]:
        sk.model.add_radial_rect(c["id"], a, erg["W"] + 2 * grow, erg["depth"] + grow, erg["inward"], 8.0)
    res = sk.model.solve()
    assert res["ok"] and res["dof"] == 0, res
    return feat(sk, "extrude", None, RESULTS[0], distance=erg["Hh"] + 2 * grow)
ergots = step("CAO › Nouvelle esquisse › Plan décalé XY, Z = 5 · « Contour d'un objet… » en construction · "
              "3 × « Rectangle posé sur le contour… » (angles -16 / 142 / -107, largeur 20, saillie 4,5, rentre 3) · "
              "CAO › Extrusion 20 mm, nouvel objet",
              "Ergots : 3 rectangles entièrement contraints, extrudés", mk_ergots)
ergots_f = step("Modifier › Congés… 1 mm, arêtes extérieures, par arête (exact)",
                "Congés externes des ergots (1 mm), pied laissé vif",
                lambda: op("fillet", ergots, radius=rout, mode="Arêtes extérieures (convexes)",
                           method="Par arête (exact, type CAO)"))
core_liner = step("Booléens › Union (noyau, ergots)", "Noyau + ergots", lambda: bool_("union", core0, ergots_f))
foot = SEL.near_object(core_liner, ergots_f, 0.3) & SEL.near_object(core_liner, core0, 0.3)
core_liner = step("Sélection › Près d'un objet… (ergots, 0,3 mm) puis Près d'un objet… (noyau, 0,3 mm, « garder "
                  "l'intersection » : Retirer de l'inverse) · Modifier › Congés… 0,1 mm, angles rentrants, par arête",
                  "Pied des ergots : petit congé (0,1 mm), comme Silicast", lambda: op(
                      "fillet", core_liner, radius=erg["foot"], mode="Angles rentrants (concaves)",
                      method="Par arête (exact, type CAO)", selection=foot))


def mk_drain():
    sk = sketch("Drain", "XY (dessus)", -1.0)
    m = sk.model
    c = m.add_contour(POLY, 0.0, True, "noyau · section")
    pid, ax = m.add_contour_frame(c["id"], drain["angle"], 8.0)
    P, Q = m.pts[pid], m.pts[ax["p2"]]
    n = (Q - P) / np.linalg.norm(Q - P)
    rd = drain["D"] / 2
    ci = m.add_circle(P + n * (rd - drain["depth"]), rd)
    m.add_con("on", [ci["c"], ax["id"]])
    m.add_con("distance", [pid, ci["c"]], rd - drain["depth"])
    m.add_con("diameter", [ci["id"]], drain["D"])
    res = m.solve()
    assert res["ok"] and res["dof"] == 0, res
    return feat(sk, "extrude", core_liner, RESULTS[2], distance=H + 2)
core = step("CAO › Esquisse XY, Z = -1 · contour en construction · « Repère sur le contour… » 75° · cercle "
            "Ø 19,35 : centre « point sur objet » (normale) + distance 4,675 mm au repère · Poche 32 mm",
            "Rainure de drain (cylindre exact, entièrement contraint)", mk_drain)
info("noyau (moule moignon)", core)

# =============================================================== 3. cavité et coque : vrai décalage
# comme Silicast : le décalage part de la peau + support SANS les ergots (sinon la coque fait une bosse de 1 mm au
# bord de coupe au-dessus de chaque ergot : haut d'ergot 25 + 6 > 30)
cav_full = step("Modifier › Décaler / coque… (objet « noyau sans ergots ») : 3 mm, Décaler, voxel 0,5",
                "Cavité = peau + support décalés de l'épaisseur de silicone",
                lambda: op("offset", core0, distance=liner, mode="Décaler", voxel=0.5))
outer_full = step("Modifier › Décaler / coque… (noyau sans ergots) : 6 mm, Décaler, voxel 0,5",
                  "Extérieur de la coque = peau + support décalés de silicone + coque",
                  lambda: op("offset", core0, distance=liner + shell, mode="Décaler", voxel=0.5))
cav = step("Modifier › Couper par un plan… Z = 30, côté +", "Cavité au-dessus de la coupe",
           lambda: op("plane_cut", cav_full, plane="Z", value=H, keep="Côté + (au-dessus / devant)"))
shell_o = step("Modifier › Couper par un plan… Z = 29,99, côté +", "Coque au-dessus de la coupe",
               lambda: op("plane_cut", outer_full, plane="Z", value=H - 0.01, keep="Côté + (au-dessus / devant)"))
info("cavité", cav)
info("coque (ext.)", shell_o)

# =============================================================== 4. logement, poches d'ergots, anneau
def mk_opening():
    sk = sketch("Logement", "XY (dessus)", -1.0)
    sk.model.add_contour(POLY, baseClear, False, "noyau · section")
    return feat(sk, "extrude", None, RESULTS[0], distance=H + 2)
opening = step("CAO › Esquisse XY, Z = -1 · contour décalé de 0,3 mm · Extrusion 32 mm, nouvel objet",
               "Logement du support (jeu 0,3 mm)", mk_opening)
pk_boxes = step("CAO › même esquisse que les ergots avec largeur 21, saillie 5, Z = 4,5 · Extrusion 21 mm",
                "Empreintes des ergots avec jeu 0,5 mm", lambda: mk_ergots(erg["clear"]))
pockets = step("Modifier › Prolonger jusqu'à un plan… : plan X, position 0",
               "Poches de démoulage : chaque empreinte prolongée jusqu'au plan de joint",
               lambda: op("extend_to_plane", pk_boxes, plane="X", value=0.0))
t_cut = liner
ring_t = baseClear + t_cut + shell + ringExtra


def mk_ring():
    # comme Silicast : contour décalé de ring_t (les empreintes des poches + coque, qu'il unit aussi, sont déjà
    # dedans : ring_t = 11,3 mm > saillie + jeu + coque = 8 mm) ; de bottomT / 2 (noyé dans le fond) à H + 0,3
    z0 = bottomT / 2
    sk = sketch("Anneau", "XY (dessus)", z0)
    sk.model.add_contour(POLY, ring_t, False, "noyau · section")
    return feat(sk, "extrude", None, RESULTS[0], distance=H + 0.3 - z0)
ring = step(f"CAO › Esquisse XY, Z = 2,5 · contour décalé de {ring_t:g} mm (0,3 + 3 + 3 + 5) · Extrusion jusqu'à "
            "Z = 30,3",
            "Paroi autour du support (anneau)", mk_ring)
info("anneau", ring)

# =============================================================== 5. encombrement -> cadre
lo_s, hi_s = shell_o.bounds()
lo_r, hi_r = ring.bounds()
lo3 = np.minimum(lo_s, [lo_r[0], lo_r[1], 0.0])
hi3 = np.maximum(hi_s, [hi_r[0], hi_r[1], H + 0.3])
Umax = max(abs(lo3[0]), abs(hi3[0])) + frameGap
print(f"            (lu dans le panneau Objet : boîtes de la coque et de l'anneau) Umax = {Umax:.3f}", flush=True)

# ---- tube d'injection (avant les vis : sa silhouette compte)
q = INJ.copy()
th = np.radians(partAngle)
d = INJ[:2] - C0
q = np.array([d @ [np.cos(th), np.sin(th)], d @ [-np.sin(th), np.cos(th)], INJ[2] - (zCut - H)])
s_ = 1 if q[0] >= 0 else -1
xEnd = s_ * (Umax + tubeExt)


def mk_tube():
    sk = sketch("Tube", "YZ (côté)", q[0])
    m = sk.model
    cc = m.add_point(q[1:])
    m.add_con("fix", [cc], at=q[1:].tolist())
    ci = m.add_circle(cc, tubeOD / 2)
    m.add_con("diameter", [ci["id"]], tubeOD)
    tube = feat(sk, "extrude", None, RESULTS[0], distance=abs(xEnd - q[0]),
                direction=EXTRUDE_DIRS[0] if s_ > 0 else EXTRUDE_DIRS[1])
    xg = xEnd - s_ * tubeFree
    run = (xg - q[0]) * s_
    sk2 = sketch("Renfort", "XZ (face)", q[1])
    m2 = sk2.model
    pts = [(q[0], q[2]), (xg, q[2]), (q[0], q[2] - run)]
    ids = [m2.add_point(p) for p in pts]
    for i in range(3):
        m2.add_line(ids[i], ids[(i + 1) % 3])
        m2.add_con("fix", [ids[i]], at=list(pts[i]))
    rib = feat(sk2, "extrude", None, RESULTS[0], distance=tubeOD, direction=EXTRUDE_DIRS[2])
    return bool_("union", tube, rib)
tube = step(f"CAO › Esquisse YZ décalée X = {q[0]:.3f} · cercle Ø 8,5 centre ({q[1]:.3f}, {q[2]:.3f}) · Extrusion "
            f"{abs(xEnd - q[0]):.3f} mm · Esquisse XZ Y = {q[1]:.3f} : triangle à 45° · Extrusion symétrique 8,5 · Union",
            "Tube d'injection + renfort à 45°", mk_tube)
tube = step("Modifier › Congés 3 mm rentrants puis 1 mm extérieurs (par arête)", "Congés du tube",
            lambda: op("fillet", op("fillet", tube, radius=rin, mode="Angles rentrants (concaves)"),
                       radius=rout, mode="Arêtes extérieures (convexes)"))


def mk_bore():
    sk = sketch("Alésage", "YZ (côté)", min(q[0], xEnd) - 1)
    cc = sk.model.add_point(q[1:])
    sk.model.add_con("fix", [cc], at=q[1:].tolist())
    ci = sk.model.add_circle(cc, tubeID / 2)
    sk.model.add_con("diameter", [ci["id"]], tubeID)
    return feat(sk, "extrude", None, RESULTS[0], distance=abs(xEnd - q[0]) + 2)
bore = step("CAO › Esquisse YZ · cercle Ø 6,1 au même centre · Extrusion (nouvel objet, outil)", "Alésage du tube",
            mk_bore)


# ---- vis : silhouette (vue selon X) de coque + anneau + tube, décalée de 6,5 + 2,5
sil_src = step("Booléens › Union (coque, anneau, tube) en nouvel objet", "Objet « encombrement » pour la silhouette",
               lambda: bool_("union", bool_("union", shell_o, ring), tube))
skb = sketch("Vis", "YZ (côté)", 0.0)
sil = _largest(object_contours(sil_src, skb.plane, SOURCES[1]))
cs = skb.model.add_contour(sil, boltOffset + boltD / 2, True, "encombrement · silhouette")
off_poly = contour_polygon(cs)
r_ = boltD / 2 + 1.5
oy0, oy1 = off_poly[:, 0].min(), off_poly[:, 0].max()
Y0 = min(lo3[1] - sideMargin, oy0 - r_ - frameLip)
Y1 = max(hi3[1] + sideMargin, oy1 + r_ + frameLip)
Ztop = hi3[2] + topMargin
zmin_b = bottomT + rin + r_
print(f"            cadre : Y0 = {Y0:.3f}, Y1 = {Y1:.3f}, Ztop = {Ztop:.3f}", flush=True)
bolts = step("CAO › Esquisse YZ · « Contour d'un objet » (encombrement, silhouette, décalage 9) · « Répartir des "
             f"cercles » Ø 5, pas 25, rectangle Y {Y0 + frameLip + r_:.2f}..{Y1 - frameLip - r_:.2f}, "
             f"Z {zmin_b:.2f}..{Ztop - r_:.2f}",
             "Trous de vis répartis le long de la silhouette décalée",
             lambda: skb.model.pattern_on_contour(cs["id"], boltD, pitch=boltPitch,
                                                  rect=(Y0 + frameLip + r_, zmin_b, Y1 - frameLip - r_, Ztop - r_)))
print(f"            {len(bolts)} vis", flush=True)


# ---- cadre en C + plaque + fond
def mk_frame():
    sk = sketch("Cadre", "XY (dessus)", 0.0)
    m = sk.model

    def rect(x0, y0, x1, y1):
        ids = [m.add_point(p) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        for i in range(4):
            m.add_line(ids[i], ids[(i + 1) % 4])
    # profil en C : 7 rectangles qui se chevauchent (réunis automatiquement) : plaque, 2 parois, 4 lèvres
    rect(-plateT, Y0, plateT, Y1)
    for s in (-1, 1):
        yw0 = Y1 - frameWall if s > 0 else Y0
        yl0 = Y1 - frameLip if s > 0 else Y0
        rect(-Umax, yw0, Umax, yw0 + frameWall)
        for u in (-1, 1):
            x0, x1 = (Umax - frameWall, Umax) if u > 0 else (-Umax, -Umax + frameWall)
            rect(x0, yl0, x1, yl0 + frameLip)
    frame = feat(sk, "extrude", None, RESULTS[0], distance=Ztop)
    sk2 = sketch("Fond", "XY (dessus)", 0.0)
    a = [sk2.model.add_point(p) for p in ((-Umax, Y0), (Umax, Y0), (Umax, Y1), (-Umax, Y1))]
    for i in range(4):
        sk2.model.add_line(a[i], a[(i + 1) % 4])
    return feat(sk2, "extrude", frame, RESULTS[1], distance=bottomT)
frame = step(f"CAO › Esquisse XY : profil en C (7 rectangles cotés : plaque ±3, parois 5, lèvres 10 ; X ±{Umax:.2f}, "
             f"Y {Y0:.2f}..{Y1:.2f}) · Extrusion {Ztop:.2f} · Esquisse fond (rectangle) · Extrusion 5, ajouter",
             "Cadre en C + plaque de joint + fond", mk_frame)
frame = step("Modifier › Congés 3 mm rentrants puis 1 mm extérieurs (par arête)", "Congés du cadre",
             lambda: op("fillet", op("fillet", frame, radius=rin, mode="Angles rentrants (concaves)"),
                        radius=rout, mode="Arêtes extérieures (convexes)"))
def hole_rims(m):
    """Faces des plaques qui touchent un trou de vis (sommet sur le cercle du trou)."""
    v, f = m.vertices, m.faces
    on_plate = np.abs(np.abs(v[:, 0]) - plateT) < 1e-3
    yz = v[:, 1:]
    near = np.zeros(len(v), bool)
    for c in BOLT_C:
        near |= np.hypot(*(yz - c).T) <= boltD / 2 + 1e-2
    return (on_plate & near)[f].any(1) & on_plate[f].all(1)


BOLT_C = np.array([skb.model.pts[c["c"]] for c in bolts])
Pq = step("Booléens › Union (cadre, tube)", "Cadre + tube", lambda: bool_("union", frame, tube))

# ---- trou d'air
cavTop = cav.bounds()[1][2]
az = (H + cavTop) / 2


def mk_air():
    from atlas_fab.core.analysis import section
    sec = section(cav.to_manifold(), 2, az)
    P = np.vstack(sec["contours"])
    yc = (P[:, 1].min() + P[:, 1].max()) / 2
    objs["air"] = [float(yc), float(az)]
    sk = sketch("Air", "YZ (côté)", 0.0)
    cc = sk.model.add_point((yc, az))
    sk.model.add_con("fix", [cc], at=[yc, az])
    ci = sk.model.add_circle(cc, airD / 2)
    sk.model.add_con("diameter", [ci["id"]], airD)
    return feat(sk, "extrude", None, RESULTS[0], distance=4 * Umax + 2 * tubeExt, direction=EXTRUDE_DIRS[2])
air = step(f"Analyse › Sections (cavité, Z = {az:.2f}) pour le milieu en Y · CAO › Esquisse YZ · cercle Ø 4 · "
           "Extrusion symétrique (outil)", "Trous d'air", mk_air)

# =============================================================== 6. partie organique : coque + anneau, congés
body = step("Booléens › Union (coque, anneau, cadre + tube)", "Corps du moule plein",
            lambda: bool_("union", bool_("union", shell_o, ring), Pq))
FIELD = METHODS[2]   # « Boule roulante : champ de distance (grandes pièces) »
body = step("Sélection › Tout sélectionner (Ctrl+A) · Modifier › Congés… 3 mm, angles rentrants, boule roulante "
            "(champ de distance), voxel 0,5 ; puis 1 mm, arêtes extérieures, voxel 0,4 (seules les arêtes vives changent)",
            "Congés coque / anneau / plaque / cadre / tube / bords des trous (comme le générateur : boule roulante)",
            lambda: (lambda b1: op("fillet", b1, radius=rout, mode="Arêtes extérieures (convexes)", method=FIELD,
                                   voxel=0.4, selection=np.ones(b1.n_faces, bool)))(
                op("fillet", body, radius=rin, mode="Angles rentrants (concaves)", method=FIELD, voxel=0.5,
                   selection=np.ones(body.n_faces, bool))))
info("corps", body)
objs["corps_plein"] = body       # extérieur du moule (contrôle de l'épaisseur de coque)
# Les congés à boule roulante (3 mm) referment tout trou de moins de 6 mm : vis (Ø 5), air (Ø 4) et alésage (Ø 6,1)
# sont donc percés APRÈS, comme dans Silicast (perçages faits sur les pièces finies, congés non touchés).
body = step("CAO › (esquisse « Vis ») Poche symétrique 2 × 4 mm sur le corps", "Perçage des vis à travers les plaques",
            lambda: feat(skb, "pocket", body, RESULTS[2], distance=2 * plateT + 2, direction=EXTRUDE_DIRS[2]))
body = step("Sélection : faces des plaques autour des trous (pinceau) · Modifier › Congés… 1 mm, arêtes extérieures, "
            "par arête", "Bords des trous de vis arrondis (1 mm), comme Silicast",
            lambda: op("fillet", body, radius=rout, mode="Arêtes extérieures (convexes)",
                       method="Par arête (exact, type CAO)", selection=hole_rims(body)))


def end_cap(m):
    c = m.vertices[m.faces].mean(1)
    n = np.cross(m.vertices[m.faces[:, 1]] - m.vertices[m.faces[:, 0]], m.vertices[m.faces[:, 2]] - m.vertices[m.faces[:, 0]])
    return (np.abs(c[:, 0] - xEnd) < 0.1) & (np.abs(n[:, 0]) > 0.95 * np.linalg.norm(n, axis=1))



def assemble():
    m = body
    for t in (cav, opening, pockets, bore, air):
        m = bool_("difference", m, t)
    return m
mold = step("Booléens › Différences successives (cavité, logement, poches, alésage, air)",
            "Assemblage du moule", assemble)
mold = step("Sélection : clic sur la face du bout du tube · Modifier › Congés… 1 mm, arêtes extérieures, par arête",
            "Bord de l'alésage côté extérieur arrondi (1 mm), comme Silicast",
            lambda: op("fillet", mold, radius=rout, mode="Arêtes extérieures (convexes)",
                       method="Par arête (exact, type CAO)", selection=end_cap(mold)))


def largest(m):
    """Garde le plus gros morceau (les booléens laissent parfois des éclats de volume nul)."""
    parts = m.to_manifold().decompose()
    return Mesh.from_manifold(max(parts, key=lambda q: q.volume())) if len(parts) > 1 else m


halves = step("Modifier › Couper par un plan… : plan X, position 0, « Les deux »", "Séparation des demi-moules",
              lambda: op("plane_cut", mold, plane="X", value=0.0, keep="Les deux (2 objets)"))
A, B = step("Sélection › Pièce liée (clic sur le demi-moule) · Inverser · Supprimer", "Éclats de volume nul retirés",
            lambda: [largest(m) for m in halves.meshes])
core = largest(core)
liner_m = step("Booléens › Différence (cavité, noyau sans drain)", "Liner (pièce en silicone)",
               lambda: bool_("difference", cav, core_liner))

res = {}
for name, m in dict(ergots=ergots_f, corps_plein=objs["corps_plein"], moule_moignon=core, moule_final_A=A, moule_final_B=B, liner=liner_m).items():
    io.save(OUT / f"{name}.stl", m)
    lo, hi = m.bounds()
    res[name] = dict(volume_cm3=m.volume() / 1000, ferme=m.boundary_edge_count() == 0,
                     bbox=[lo.round(2).tolist(), hi.round(2).tolist()], triangles=m.n_faces)
    info(name, m)
glo, ghi = mold.bounds()
controle = dict(H=H, liner=liner, shell=shell, plateT=plateT, boltD=boltD, airD=airD, tubeID=tubeID,
                injection=q.tolist(), xEnd=float(xEnd), vis_yz=BOLT_C.tolist(), air_yz=objs.get("air"),
                rin=rin, baseClear=baseClear, ergClear=erg["clear"])
summary = dict(controle=controle, dimensions=[2 * Umax, Y1 - Y0, Ztop], encombrement_avec_tube=(ghi - glo).round(2).tolist(), vis=len(bolts), Umax=Umax, Y0=Y0, Y1=Y1, Ztop=Ztop,
               airZ=az, cavTop=cavTop, silicone_cm3=liner_m.volume() / 1000, pieces=res, etapes=LOG,
               duree_s=round(time.time() - T0, 1))
(OUT / "rapport_atlas.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=float),
                                        encoding="utf-8")
print(json.dumps({k: v for k, v in summary.items() if k != "etapes"}, indent=1, default=float))
