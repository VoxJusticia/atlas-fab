"""Contrôle de cohérence d'un moule de manchon fait avec exemples/moule_manchon.py (et, en option, comparaison
avec le moule de Silicast pour les mêmes réglages).

Usage : python exemples/verifier_moule.py <dossier_atlas> [<dossier_silicast>]
Chaque contrôle dit ce qu'il vérifie, la valeur mesurée et OK / ÉCHEC. Code de sortie 1 si un contrôle échoue.
"""
import json
import sys
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

D = Path(sys.argv[1])
REF = Path(sys.argv[2]) if len(sys.argv) > 2 else None
rep = json.loads((D / "rapport_atlas.json").read_text(encoding="utf-8"))
K = rep["controle"]
H, LINER, SHELL, PLATE = K["H"], K["liner"], K["shell"], K["plateT"]
TOL = 0.15          # tolérance des épaisseurs : voxel 0,5 du décalage → écart de quelques dixièmes au plus


def load(d, name):
    return trimesh.load(d / f"{name}.stl", force="mesh", process=True)


core, A, B, liner = (load(D, n) for n in ("moule_moignon", "moule_final_A", "moule_final_B", "liner"))
fails = []


def man(m):
    import manifold3d as m3d
    return m3d.Manifold(m3d.Mesh(vert_properties=np.asarray(m.vertices, np.float32),
                                 tri_verts=np.asarray(m.faces, np.uint32)))




def check(label, ok, detail):
    print(f"[{'OK' if ok else 'ÉCHEC':5}] {label} : {detail}", flush=True)
    if not ok:
        fails.append(label)


def dist(m, P):
    """Distance de chaque point à la surface (projection exacte sur les triangles)."""
    from atlas_fab.core.curves import SurfaceProjector
    from atlas_fab.core.mesh import Mesh
    q, _f, _n = SurfaceProjector(Mesh(np.asarray(m.vertices, float), np.asarray(m.faces))).project(np.asarray(P, float))
    return np.linalg.norm(np.asarray(P) - q, axis=1)


def inside(m, P):
    import pyvista as pv
    P = np.atleast_2d(np.asarray(P, float))
    surf = pv.wrap(m)
    r = pv.PolyData(P).select_enclosed_points(surf, tolerance=1e-6, check_surface=False)
    return np.asarray(r.point_data["SelectedPoints"], bool)


def inter_vol(a, b):
    return (man(a) ^ man(b)).volume() / 1000.0


# 1. pièces fermées, d'un seul tenant
for n, m in dict(noyau=core, demi_A=A, demi_B=B, liner=liner).items():
    comps = [q.volume() for q in man(m).decompose()]
    parts = sum(v > 1.0 for v in comps)                            # éclats < 1 mm³ ignorés
    voids = sum(v < -1.0 for v in comps)                           # coque intérieure = vide caché dans la pièce
    check(f"{n} sans vide caché à l'intérieur", voids == 0, f"{voids} vide(s)")
    check(f"{n} solide valide d'un seul tenant", man(m).status().name == "NoError" and parts == 1,
          f"morceaux={parts}, volume {m.volume / 1000:.1f} cm³")

# 2. aucune interpénétration
for a_, b_, la in ((core, A, "noyau ∩ demi A"), (core, B, "noyau ∩ demi B"), (liner, A, "liner ∩ demi A"),
                   (liner, B, "liner ∩ demi B"), (liner, core, "liner ∩ noyau"), (A, B, "demi A ∩ demi B")):
    v = inter_vol(a_, b_)
    check(f"pas de chevauchement {la}", v < 0.02, f"{v:.3f} cm³")

# 3. le moule fermé + noyau + liner forme un bloc plein (pas de vide oublié entre cavité et liner)
import manifold3d as m3d  # noqa: E402
U = man(A) + man(B) + man(core) + man(liner)
sumv = (A.volume + B.volume + core.volume + liner.volume) / 1000
check("cavité entièrement remplie par le liner (pas de vide parasite)", abs(U.volume() / 1000 - sumv) < 0.05,
      f"union {U.volume() / 1000:.2f} cm³ vs somme {sumv:.2f} cm³")

# 4. silicone ≥ consigne : distance de la peau du noyau (au-dessus de la coupe) au moule
mold = trimesh.util.concatenate([A, B])
pk = core.vertices[core.vertices[:, 2] > H + LINER + 0.5]   # au ras de la coupe : marche du logement (voulue)
pk = pk[np.random.default_rng(0).choice(len(pk), min(20000, len(pk)), replace=False)]
dsk = dist(mold, pk)
check(f"silicone ≥ {LINER} mm partout au-dessus de la coupe", dsk.min() >= LINER - TOL,
      f"min {dsk.min():.3f}, médiane {np.median(dsk):.3f}, max {dsk.max():.3f} mm")

# 5. coque ≥ consigne : de la surface de la cavité (face extérieure du liner) à l'extérieur du corps plein
outer = load(D, "corps_plein")
pl = liner.vertices
pl = pl[dist(core, pl) > 0.5]                                  # face extérieure du liner = paroi de la cavité
pl = pl[(pl[:, 2] > H + K["rin"] + 1) & (np.abs(pl[:, 0]) > PLATE + K["rin"] + 1)]
pl = pl[np.random.default_rng(1).choice(len(pl), min(20000, len(pl)), replace=False)]
dsh = dist(outer, pl)
check(f"coque ≥ {SHELL} mm (hors plaque de joint)", dsh.min() >= SHELL - TOL,
      f"min {dsh.min():.3f}, médiane {np.median(dsh):.3f} mm")

# 6. démoulage : chaque demi-moule s'écarte selon ±X sans accrocher les ergots (poches prolongées au plan de joint).
# Le reste du noyau (section du support, contre-dépouilles du moignon) dépend de la forme du scan : mesuré et
# comparé à Silicast plus bas.
erg = load(D, "ergots")
STEPS = (0.2, 0.5, 1, 2, 3, 5, 8, 12, 20, 30, 45, 60)


def demold(halfA, halfB, solid):
    w = 0.0
    for m, s in ((halfA, 1), (halfB, -1)):
        for t in STEPS:
            mm = m.copy()
            mm.apply_translation([s * t, 0, 0])
            w = max(w, inter_vol(solid, mm))
    return w


we = demold(A, B, erg)
check("démoulage selon ±X sans accrocher les ergots", we < 0.005, f"chevauchement max {we * 1000:.2f} mm³")
wc = demold(A, B, core)
print(f"[info ] démoulage, noyau entier (forme du scan) : chevauchement max {wc:.3f} cm³", flush=True)

# 7. perçages débouchants : un fin cylindre (rayon 0,3 mm) posé sur l'axe de chaque trou, croisé avec le moule
#    (intersection de volumes exacte) ; matière autour : tube creux juste à l'extérieur du trou
MOLD = man(A) + man(B)


def rod(p0, p1, r=0.3, seg=16):
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    d = p1 - p0
    L = float(np.linalg.norm(d))
    c = m3d.Manifold.cylinder(L, r, r, seg)                      # le long de +Z depuis l'origine
    z = d / L
    x = np.cross(z, [0, 0, 1.0]) if abs(z[2]) < 0.9 else np.cross(z, [1.0, 0, 0])
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    M = np.c_[x, y, z, p0]                                       # 3 × 4
    return c.transform(M.tolist())


def sleeve(p0, p1, r_in, r_out):
    return rod(p0, p1, r_out, 48) - rod(np.asarray(p0) - (np.asarray(p1) - p0) * 0.01,
                                         np.asarray(p1) + (np.asarray(p1) - p0) * 0.01, r_in, 48)


def frac_in(solid, tool):
    v = tool.volume()
    return (solid ^ tool).volume() / v if v > 0 else 0.0


q, xEnd = np.array(K["injection"]), K["xEnd"]
end = np.array([xEnd + np.sign(xEnd) * 1.0, q[1], q[2]])
r_bore = rod(q, end)
check("alésage : relie la cavité au bout du tube sans obstacle",
      frac_in(MOLD, r_bore) < 1e-4 and frac_in(man(liner), r_bore) > 0.01,
      f"{frac_in(MOLD, r_bore) * 100:.3f} % de l'axe dans le moule, {frac_in(man(liner), r_bore) * 100:.1f} % dans la cavité")
x_wall0 = np.array([q[0] + np.sign(xEnd) * 25, q[1], q[2]])          # hors de la cavité et de la coque
fw = frac_in(MOLD, sleeve(x_wall0, [xEnd - np.sign(xEnd) * 2, q[1], q[2]], K["tubeID"] / 2 + 0.05,
                          K["tubeID"] / 2 + 0.8))
check("tube : paroi pleine autour de l'alésage", fw > 0.97, f"{fw * 100:.1f} % de matière")
if K.get("air_yz"):
    y, z = K["air_yz"]
    lo, hi = mold.bounds
    r_air = rod([lo[0] - 1, y, z], [hi[0] + 1, y, z])
    check("trou d'air : libre de part en part et passant par la cavité",
          frac_in(MOLD, r_air) < 1e-4 and frac_in(man(liner), r_air) > 0.01,
          f"{frac_in(MOLD, r_air) * 100:.3f} % dans le moule, {frac_in(man(liner), r_air) * 100:.1f} % dans la cavité")
vis = np.array(K["vis_yz"])
ok_through, ok_wall = 0, 0
for y, z in vis:
    ok_through += frac_in(MOLD, rod([-PLATE - 0.5, y, z], [PLATE + 0.5, y, z])) < 1e-4
    ok_wall += frac_in(MOLD, sleeve([-PLATE + 1.2, y, z], [PLATE - 1.2, y, z], K["boltD"] / 2 + 0.05,
                                    K["boltD"] / 2 + 1.5)) > 0.97
check("trous de vis traversants", ok_through == len(vis), f"{ok_through}/{len(vis)}")
check("trous de vis entourés de matière (ne mordent pas une paroi)", ok_wall == len(vis), f"{ok_wall}/{len(vis)}")

# 8. comparaison avec Silicast
if REF is not None:
    print("\nComparaison avec Silicast (" + str(REF.name) + ") :")
    rs = json.loads((REF / "rapport.json").read_text(encoding="utf-8"))
    wcs = demold(load(REF, "moule_final_A"), load(REF, "moule_final_B"), load(REF, "moule_moignon"))
    check("démoulage du noyau entier pas plus gêné que dans Silicast", wc <= wcs * 1.1 + 0.02,
          f"{wc:.3f} vs {wcs:.3f} cm³")
    for n in ("moule_moignon", "moule_final_A", "moule_final_B", "liner"):
        a, b = load(D, n), load(REF, n)
        pa = a.sample(15000, seed=0)
        pb = b.sample(15000, seed=1)
        if n.startswith("moule_final"):
            # trous de vis : même pas le long du même contour, mais point de départ propre à chaque outil
            # -> la plaque de joint (|X| < épaisseur + 1,2) est laissée hors de la comparaison des formes
            pa, pb = pa[np.abs(pa[:, 0]) > PLATE + 1.2], pb[np.abs(pb[:, 0]) > PLATE + 1.2]
        d1 = dist(b, pa)
        d2 = dist(a, pb)
        d = np.r_[d1, d2]
        dv = (a.volume - b.volume) / b.volume * 100
        check(f"{n} ≈ Silicast", np.median(d) < 0.1 and np.percentile(d, 99) < 1.5 and abs(dv) < 2,
              f"écart médian {np.median(d):.3f}, p99 {np.percentile(d, 99):.3f}, max {d.max():.2f} mm ; "
              f"volume {a.volume / 1000:.1f} vs {b.volume / 1000:.1f} cm³ ({dv:+.2f} %)")
    da, ds = np.array(rep["dimensions"]), np.array(rs["dimensions_mm"])
    check("dimensions ≈ Silicast", np.abs(da - ds).max() < 1.0, f"{da.round(1).tolist()} vs {np.round(ds, 1).tolist()}")
    check("même nombre de vis", rep["vis"] == rs["vis"], f"{rep['vis']} vs {rs['vis']}")
    check("silicone ≈ Silicast", abs(rep["silicone_cm3"] - rs["silicone_cm3"]) / rs["silicone_cm3"] < 0.02,
          f"{rep['silicone_cm3']:.1f} vs {rs['silicone_cm3']:.1f} cm³")

print(f"\n{len(fails)} échec(s)" + (" : " + ", ".join(fails) if fails else ""))
sys.exit(1 if fails else 0)
