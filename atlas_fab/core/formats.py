"""Formats maillage en plus du STL : OBJ, PLY, 3MF — lecture (plusieurs objets, couleur, unité) et écriture.

Le 3MF et l'OBJ sont lus / écrits ici directement (pas de dépendance) : le 3MF des trancheurs range souvent
les objets dans plusieurs fichiers internes (extension « production ») et les assemble par composants ;
tout est résolu, transformations comprises. Le PLY passe par trimesh.
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np

from .mesh import Mesh

# facteur vers le millimètre
UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "µm": 0.001, "ft": 304.8}
UNIT_NAMES = {"mm": "millimètres", "cm": "centimètres", "m": "mètres", "in": "pouces", "µm": "microns",
              "ft": "pieds"}
_3MF_UNITS = {"millimeter": "mm", "centimeter": "cm", "meter": "m", "inch": "in", "micron": "µm", "foot": "ft"}


@dataclass
class Part:
    name: str
    mesh: Mesh
    color: str | None = None        # "#rrggbb"
    unit: str | None = None         # unité déclarée par le fichier (None : inconnue)


def _weld(v, f) -> Mesh:
    from ..native import weld_vertices
    v, f = weld_vertices(np.asarray(v, dtype=np.float64), np.asarray(f, dtype=np.int64), 1e-6)
    return Mesh(v, f)


def _hex(rgb) -> str:
    r, g, b = (int(round(max(0.0, min(1.0, float(c))) * 255)) for c in rgb[:3])
    return f"#{r:02X}{g:02X}{b:02X}"


# =================================================================== 3MF
_NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
_PROD = "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}"


def _matrix(s: str | None) -> np.ndarray:
    m = np.eye(4)
    if s:
        a = [float(x) for x in s.split()]
        if len(a) == 12:
            m[:3, :3] = np.array(a[:9]).reshape(3, 3).T   # 3MF : vecteurs-lignes (x' = x·M)
            m[:3, 3] = a[9:12]
    return m


def load_3mf(path: Path) -> list[Part]:
    with zipfile.ZipFile(path) as z:
        models = {n: ET.fromstring(z.read(n)) for n in z.namelist() if n.lower().endswith(".model")}
    if not models:
        raise IOError("3MF sans modèle 3D")
    root_name = next((n for n in models if n.lower().endswith("3d/3dmodel.model")), next(iter(models)))
    root = models[root_name]
    unit = _3MF_UNITS.get(root.get("unit", "millimeter"), "mm")

    colors: dict[tuple, str] = {}             # (fichier, id groupe, index) -> couleur
    objects: dict[tuple, ET.Element] = {}
    for fname, m in models.items():
        res = m.find(f"{_NS}resources")
        if res is None:
            continue
        for bm in res.findall(f"{_NS}basematerials"):
            for i, b in enumerate(bm.findall(f"{_NS}base")):
                c = b.get("displaycolor", "")
                if c.startswith("#") and len(c) >= 7:
                    colors[(fname, bm.get("id"), i)] = c[:7].upper()
        for cg in res.iter():
            if cg.tag.endswith("colorgroup"):
                for i, c in enumerate(cg):
                    v = c.get("color", "")
                    if v.startswith("#") and len(v) >= 7:
                        colors[(fname, cg.get("id"), i)] = v[:7].upper()
        for o in res.findall(f"{_NS}object"):
            objects[(fname, o.get("id"))] = o

    def norm(p: str | None, here: str) -> str:
        if not p:
            return here
        p = p.lstrip("/")
        return next((n for n in models if n.lower() == p.lower()), p)

    def geometry(key, mat, depth=0):
        """Liste de (sommets, faces, couleur) de l'objet `key`, transformés par `mat`."""
        o = objects.get(key)
        if o is None or depth > 16:
            return []
        fname = key[0]
        out = []
        mesh = o.find(f"{_NS}mesh")
        if mesh is not None:
            vs = mesh.find(f"{_NS}vertices")
            ts = mesh.find(f"{_NS}triangles")
            if vs is not None and ts is not None:
                v = np.array([(float(e.get("x")), float(e.get("y")), float(e.get("z"))) for e in vs], dtype=float)
                tri = list(ts)
                f = np.array([(int(t.get("v1")), int(t.get("v2")), int(t.get("v3"))) for t in tri], dtype=np.int64)
                if len(v) and len(f):
                    v = v @ mat[:3, :3].T + mat[:3, 3]
                    pid = o.get("pid") or (tri[0].get("pid") if tri else None)
                    pidx = o.get("pindex") or (tri[0].get("p1") if tri else None) or 0
                    col = colors.get((fname, pid, int(pidx))) if pid is not None else None
                    out.append((v, f, col))
        comps = o.find(f"{_NS}components")
        if comps is not None:
            for c in comps.findall(f"{_NS}component"):
                sub = (norm(c.get(f"{_PROD}path"), fname), c.get("objectid"))
                out += geometry(sub, mat @ _matrix(c.get("transform")), depth + 1)
        return out

    parts = []
    build = root.find(f"{_NS}build")
    items = build.findall(f"{_NS}item") if build is not None else []
    if not items:      # pas de « build » : tous les objets du modèle principal
        items = [ET.Element("item", objectid=k[1]) for k in objects if k[0] == root_name]
    for n, it in enumerate(items, 1):
        key = (norm(it.get(f"{_PROD}path"), root_name), it.get("objectid"))
        geo = geometry(key, _matrix(it.get("transform")))
        if not geo:
            continue
        o = objects.get(key)
        name = (o.get("name") if o is not None else None) or f"objet {n}"
        off, vv, ff = 0, [], []
        for v, f, _ in geo:
            vv.append(v)
            ff.append(f + off)
            off += len(v)
        col = next((c for _, _, c in geo if c), None)
        parts.append(Part(name, _weld(np.vstack(vv), np.vstack(ff)), col, unit))
    if not parts:
        raise IOError("3MF : aucun objet à importer")
    return parts


def save_3mf(path: Path, parts: list[Part]):
    """3MF en millimètres, un objet par pièce, avec sa couleur."""
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<model unit="millimeter" xml:lang="fr-FR" '
           'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">',
           '<metadata name="Application">Atlas-Fab</metadata>', "<resources>"]
    cols = [p.color or "#7768D0" for p in parts]
    out.append('<basematerials id="1">' + "".join(
        f'<base name="couleur {i + 1}" displaycolor="{c.upper()}FF"/>' for i, c in enumerate(cols)) + "</basematerials>")
    for i, p in enumerate(parts):
        v, f = p.mesh.vertices, p.mesh.faces
        name = (p.name or f"objet {i + 1}").replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
        out.append(f'<object id="{i + 2}" name="{name}" type="model" pid="1" pindex="{i}"><mesh><vertices>')
        out.append("".join(f'<vertex x="{a:.6g}" y="{b:.6g}" z="{c:.6g}"/>' for a, b, c in v.tolist()))
        out.append("</vertices><triangles>")
        out.append("".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in f.tolist()))
        out.append("</triangles></mesh></object>")
    out.append("</resources><build>")
    out.append("".join(f'<item objectid="{i + 2}"/>' for i in range(len(parts))))
    out.append("</build></model>")
    ctypes = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/'
              '2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
              'relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.'
              '3dmanufacturing-3dmodel+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/'
            '2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.'
            'microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ctypes)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", "\n".join(out))


# =================================================================== OBJ
def load_obj(path: Path) -> list[Part]:
    """OBJ : un objet par « o » (ou « g » s'il n'y a pas de « o »), polygones triangulés en éventail,
    indices négatifs acceptés, couleur diffuse (Kd) du matériau s'il y a un .mtl."""
    text = path.read_text(encoding="utf-8", errors="replace")
    mtl_colors: dict[str, str] = {}
    for lib in re.findall(r"^mtllib\s+(.+)$", text, re.M):
        p = path.parent / lib.strip()
        if p.exists():
            cur = None
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                s = line.split()
                if not s:
                    continue
                if s[0] == "newmtl" and len(s) > 1:
                    cur = " ".join(s[1:])
                elif s[0] == "Kd" and cur and len(s) >= 4:
                    mtl_colors[cur] = _hex([float(x) for x in s[1:4]])
    has_o = re.search(r"^o\s", text, re.M) is not None
    verts = []
    groups: list[list] = []          # [nom, faces, couleur]
    cur = None
    mat = None

    def start(name):
        nonlocal cur
        cur = [name, [], mtl_colors.get(mat) if mat else None]
        groups.append(cur)

    for line in text.splitlines():
        if not line or line[0] == "#":
            continue
        s = line.split()
        if not s:
            continue
        k = s[0]
        if k == "v":
            verts.append((float(s[1]), float(s[2]), float(s[3])))
        elif k == "f":
            if cur is None:
                start(path.stem)
            n = len(verts)
            idx = []
            for t in s[1:]:
                i = int(t.split("/")[0])
                idx.append(i - 1 if i > 0 else n + i)
            for j in range(1, len(idx) - 1):
                cur[1].append((idx[0], idx[j], idx[j + 1]))
            if cur[2] is None and mat:
                cur[2] = mtl_colors.get(mat)
        elif k == "o" or (k == "g" and not has_o):
            start(" ".join(s[1:]) or path.stem)
        elif k == "usemtl":
            mat = " ".join(s[1:])
            if cur is not None and not cur[1]:        # matériau déclaré juste après « o » : c'est le sien
                cur[2] = mtl_colors.get(mat)
    v = np.array(verts, dtype=float).reshape(-1, 3)
    parts = []
    for name, faces, col in groups:
        if not faces:
            continue
        f = np.array(faces, dtype=np.int64)
        used, inv = np.unique(f, return_inverse=True)
        parts.append(Part(name, _weld(v[used], inv.reshape(-1, 3)), col, None))
    if not parts:
        raise IOError("OBJ sans face")
    return parts


def save_obj(path: Path, parts: list[Part]):
    """OBJ + .mtl (une couleur par objet). Les OBJ n'ont pas d'unité : les coordonnées sont en mm."""
    mtl = path.with_suffix(".mtl")
    lines = [f"# Atlas-Fab — unités : millimètres", f"mtllib {mtl.name}"]
    mlines = []
    off = 1
    for i, p in enumerate(parts):
        c = (p.color or "#7768D0").lstrip("#")
        rgb = [int(c[j:j + 2], 16) / 255 for j in (0, 2, 4)]
        mlines += [f"newmtl couleur_{i + 1}", "Kd " + " ".join(f"{x:.4f}" for x in rgb), ""]
        lines.append(f"o {p.name or f'objet {i + 1}'}")
        lines.append(f"usemtl couleur_{i + 1}")
        lines.append("\n".join(f"v {a:.6g} {b:.6g} {c_:.6g}" for a, b, c_ in p.mesh.vertices.tolist()))
        lines.append("\n".join(f"f {a + off} {b + off} {c_ + off}" for a, b, c_ in p.mesh.faces.tolist()))
        off += p.mesh.n_vertices
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    mtl.write_text("\n".join(mlines), encoding="utf-8")


# =================================================================== PLY
def load_ply(path: Path) -> list[Part]:
    import trimesh
    tm = trimesh.load(str(path), file_type="ply", force="mesh", process=False)
    col = None
    try:
        if tm.visual.kind in ("vertex", "face"):     # couleurs présentes dans le fichier
            vc = np.asarray(tm.visual.vertex_colors if tm.visual.kind == "vertex" else tm.visual.face_colors)
            col = _hex(vc[:, :3].mean(axis=0) / 255)
    except Exception:  # noqa: BLE001 — couleur facultative
        col = None
    return [Part(path.stem, _weld(tm.vertices, tm.faces), col, None)]


def save_ply(path: Path, parts: list[Part]):
    import trimesh
    v = np.vstack([p.mesh.vertices for p in parts])
    off = np.cumsum([0] + [p.mesh.n_vertices for p in parts[:-1]])
    f = np.vstack([p.mesh.faces + o for p, o in zip(parts, off)])
    trimesh.Trimesh(v, f, process=False).export(str(path), file_type="ply", encoding="binary")


READERS = {".3mf": load_3mf, ".obj": load_obj, ".ply": load_ply}
WRITERS = {".3mf": save_3mf, ".obj": save_obj, ".ply": save_ply}


def guess_unit(mesh: Mesh) -> str | None:
    """Unité probable d'un fichier sans unité, d'après la taille : None si des mm sont plausibles."""
    if mesh.n_vertices == 0:
        return None
    size = float(np.ptp(mesh.vertices, axis=0).max())
    if size < 0.5:          # une pièce de moins d'un demi-millimètre : très probablement en mètres
        return "m"
    if size > 20000:        # plus de 20 m : probablement en microns
        return "µm"
    return None
