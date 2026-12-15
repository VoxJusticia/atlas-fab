"""Assemblage simple : contraintes entre pièces (une pièce de référence, une pièce déplacée), nomenclature et
export STEP de l'ensemble.

Contraintes (doc.mates) : {id, type, a, b, offset, flip}
- « plaquer » : la face b vient contre la face a (normales opposées), à `offset` mm ;
- « aligner » : faces parallèles, même sens, à `offset` mm ;
- « axe »     : axes de deux cylindres (trous, arbres) confondus ; flip inverse le sens.
Une référence (a / b) = {obj (id), kind: plane | axis, p, n | d, r} en coordonnées LOCALES de la pièce :
elle suit la pièce quand on la déplace, et reste valable après un recalcul de son arbre."""
from __future__ import annotations

import re
import uuid

import numpy as np

TYPES = {"plaquer": "Plaquer (face contre face)", "aligner": "Aligner (faces dans le même sens)",
         "axe": "Axes confondus (trou / arbre)"}


# ====================================================================== références
def ref_from_pick(obj, world_point, cell: int | None = None) -> dict:
    """Face cliquée -> plan ou axe (repère local de la pièce)."""
    M = obj.matrix()
    q = (np.linalg.inv(M) @ np.append(world_point, 1.0))[:3]
    if obj.source_brep is not None:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane
        from . import cadsolid as CS
        face, _d = CS.nearest(obj.source_brep, q, "face")
        if face is not None:
            sa = BRepAdaptor_Surface(face)
            t = sa.GetType()
            if t in (GeomAbs_Cylinder, GeomAbs_Cone):
                ax = (sa.Cylinder() if t == GeomAbs_Cylinder else sa.Cone()).Axis()
                o, d = ax.Location(), ax.Direction()
                r = sa.Cylinder().Radius() if t == GeomAbs_Cylinder else 0.0
                return dict(obj=obj.id, kind="axis", p=[o.X(), o.Y(), o.Z()], d=[d.X(), d.Y(), d.Z()], r=r)
            pt, n = CS.face_point_normal(face, q)
            if t == GeomAbs_Plane or np.linalg.norm(n) > 0:
                return dict(obj=obj.id, kind="plane", p=pt.tolist(), n=(n / np.linalg.norm(n)).tolist())
    # maillage (STL, scan) : plan moyen de la zone plane autour du triangle cliqué, ou de la sélection au pinceau
    # si le clic tombe dedans (un triangle seul est souvent un peu de travers -> pièce assemblée pas droite)
    mesh = obj.mesh
    if cell is None or cell < 0 or cell >= mesh.n_faces:
        c = mesh.vertices[mesh.faces].mean(axis=1)
        cell = int(np.argmin(np.linalg.norm(c - q, axis=1)))
    sel = obj.selection
    if sel is not None and len(sel) == mesh.n_faces and sel[cell]:
        return ref_from_faces(obj, np.nonzero(sel)[0])
    from .layflat import flat_region
    return ref_from_faces(obj, np.nonzero(flat_region(mesh, cell))[0])


def ref_from_faces(obj, faces) -> dict:
    """Plan moyen (repère local) d'un groupe de faces du maillage : normale pondérée par l'aire, centre."""
    from .layflat import plane_of
    mesh = obj.mesh
    faces = np.asarray(faces, np.int64)
    if len(faces) == 0:
        raise ValueError("aucune face")
    n = plane_of(mesh, faces)
    v = mesh.vertices[mesh.faces[faces]]
    area = 0.5 * np.linalg.norm(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), axis=1)
    p = (v.mean(1) * area[:, None]).sum(0) / max(area.sum(), 1e-30)
    return dict(obj=obj.id, kind="plane", p=p.tolist(), n=n.tolist(), faces=int(len(faces)))


def world_ref(obj, ref) -> dict:
    M = obj.matrix()
    L = M[:3, :3]
    p = M[:3, :3] @ np.asarray(ref["p"], float) + M[:3, 3]
    if ref["kind"] == "plane":
        n = np.linalg.inv(L).T @ np.asarray(ref["n"], float)
        return dict(kind="plane", p=p, n=n / np.linalg.norm(n))
    d = L @ np.asarray(ref["d"], float)
    return dict(kind="axis", p=p, d=d / np.linalg.norm(d))


def describe_ref(ref) -> str:
    if ref["kind"] == "axis":
        return f"axe Ø{2 * ref.get('r', 0):.2f}".replace(".", ",") if ref.get("r") else "axe"
    return "face plane"


# ====================================================================== résolution
def _rot_between(a, b):
    """Rotation minimale qui amène le vecteur unitaire a sur b."""
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(a @ b)
    if np.linalg.norm(v) < 1e-12:
        if c > 0:
            return np.eye(3)
        perp = np.cross(a, [1, 0, 0]) if abs(a[0]) < 0.9 else np.cross(a, [0, 1, 0])
        perp /= np.linalg.norm(perp)
        return 2 * np.outer(perp, perp) - np.eye(3)            # demi-tour autour d'un axe perpendiculaire
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K * (1 / (1 + c))


def mate_motion(mate, A, B) -> np.ndarray:
    """Déplacement rigide (4×4, monde) de la pièce B qui satisfait la contrainte."""
    ra, rb = world_ref(A, mate["a"]), world_ref(B, mate["b"])
    off = float(mate.get("offset", 0.0))
    typ = mate["type"]
    if typ in ("plaquer", "aligner"):
        if ra["kind"] != "plane" or rb["kind"] != "plane":
            raise ValueError("« plaquer » et « aligner » relient deux faces planes")
        target = -ra["n"] if typ == "plaquer" else ra["n"]
        if mate.get("flip"):
            target = -target
        R = _rot_between(rb["n"], target)
        pb = rb["p"]
        t = ((ra["p"] + off * ra["n"]) - pb) @ ra["n"] * ra["n"]
    elif typ == "axe":
        if ra["kind"] != "axis" or rb["kind"] != "axis":
            raise ValueError("« axes confondus » relie deux faces cylindriques (trou, arbre)")
        da, db = ra["d"], rb["d"]
        target = da if (db @ da >= 0) != bool(mate.get("flip")) else -da
        R = _rot_between(db, target)
        pb = rb["p"]
        w = ra["p"] - pb
        t = w - (w @ da) * da + off * da
    else:
        raise ValueError(f"contrainte inconnue : {typ}")
    G = np.eye(4)
    G[:3, :3] = R
    G[:3, 3] = pb - R @ pb + t
    return G


def apply_motion(obj, G):
    """Applique le déplacement monde G à l'objet (rotation et position ; l'échelle ne change pas)."""
    Rg, tg = G[:3, :3], G[:3, 3]
    piv = np.asarray(obj.pivot, float)
    obj.translation = Rg @ (obj.translation + piv) + tg - piv
    obj.rotation = Rg @ obj.rotation


def mate_error(mate, A, B) -> float:
    G = mate_motion(mate, A, B)
    ang = np.degrees(np.arccos(np.clip((np.trace(G[:3, :3]) - 1) / 2, -1, 1)))
    return float(np.linalg.norm(G[:3, 3]) + ang)


def solve(doc, mates, passes: int = 12, tol: float = 1e-6) -> list:
    """Applique les contraintes (passes successives). Renvoie les erreurs [(contrainte, message)]."""
    errors = []
    by_id = {o.id: o for o in doc.objects}
    active = [m for m in mates if not m.get("suppressed")]
    for _ in range(passes):
        worst = 0.0
        errors = []
        for m in active:
            A, B = by_id.get(m["a"]["obj"]), by_id.get(m["b"]["obj"])
            if A is None or B is None:
                errors.append((m, "pièce supprimée"))
                continue
            try:
                G = mate_motion(m, A, B)
            except ValueError as exc:
                errors.append((m, str(exc)))
                continue
            ang = np.degrees(np.arccos(np.clip((np.trace(G[:3, :3]) - 1) / 2, -1, 1)))
            worst = max(worst, float(np.linalg.norm(G[:3, 3])) + ang)
            if np.linalg.norm(G - np.eye(4)) > 1e-12:
                apply_motion(B, G)
        if worst < tol:
            break
    else:
        if worst > 1e-3:
            errors.append((None, f"contraintes incompatibles (écart restant {worst:.3f})"))
    return errors


def new_mate(typ, a, b, offset=0.0, flip=False) -> dict:
    return dict(id=uuid.uuid4().hex[:10], type=typ, a=dict(a), b=dict(b), offset=float(offset), flip=bool(flip))


# ====================================================================== nomenclature
def base_name(name: str) -> str:
    return re.sub(r"\s*\(\d+\)$", "", name).strip()


def bom(objects) -> list:
    """Nomenclature : [(repère, désignation, quantité, matière, masse unitaire g, masse totale g)]."""
    from .massprops import material_of, of_object
    groups = {}
    for o in objects:
        mat, rho = material_of(o)
        try:
            mass = of_object(o, rho).mass
        except Exception:  # noqa: BLE001
            mass = float("nan")
        key = (base_name(o.name), mat, round(mass, 1))
        groups.setdefault(key, []).append(mass)
    rows = []
    for i, ((name, mat, _m), masses) in enumerate(sorted(groups.items(), key=lambda t: t[0][0].lower()), 1):
        rows.append((i, name, len(masses), mat, masses[0], sum(masses)))
    return rows


# ====================================================================== export STEP de l'ensemble
def export_step(path, objects) -> list:
    """Un fichier STEP avec une pièce nommée par objet (positions comprises). Renvoie des remarques."""
    from OCP.IFSelect import IFSelect_RetDone
    from .cadsolid import transform
    from .io import mesh_to_shape
    notes = []
    shapes = []
    for o in objects:
        if o.source_brep is not None:
            shp = transform(o.source_brep, o.matrix() if o.has_transform() else None)
        else:
            wm = o.world_mesh()
            if wm.n_faces > 200_000:
                notes.append(f"« {o.name} » ignoré (maillage trop lourd pour le STEP : simplifiez-le)")
                continue
            shp = mesh_to_shape(wm)
            notes.append(f"« {o.name} » exporté en facettes (maillage)")
        shapes.append((o.name, shp))
    if not shapes:
        raise ValueError("rien à exporter")
    try:
        from OCP.STEPCAFControl import STEPCAFControl_Writer
        from OCP.STEPControl import STEPControl_AsIs
        from OCP.TCollection import TCollection_ExtendedString
        from OCP.TDataStd import TDataStd_Name
        from OCP.TDocStd import TDocStd_Document
        from OCP.XCAFDoc import XCAFDoc_DocumentTool
        from .io import _static
        doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
        tool = _static(XCAFDoc_DocumentTool, "ShapeTool")(doc.Main())
        for name, shp in shapes:
            lab = tool.AddShape(shp, False)
            _static(TDataStd_Name, "Set")(lab, TCollection_ExtendedString(name))
        w = STEPCAFControl_Writer()
        w.SetNameMode(True)
        if not w.Transfer(doc, STEPControl_AsIs):
            raise RuntimeError("transfert XCAF")
        if w.Write(str(path)) != IFSelect_RetDone:
            raise IOError("écriture")
    except Exception:  # noqa: BLE001  -- repli : composé sans noms
        from OCP.BRep import BRep_Builder
        from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
        from OCP.TopoDS import TopoDS_Compound
        comp = TopoDS_Compound()
        bb = BRep_Builder()
        bb.MakeCompound(comp)
        for _n, shp in shapes:
            bb.Add(comp, shp)
        w = STEPControl_Writer()
        w.Transfer(comp, STEPControl_AsIs)
        if w.Write(str(path)) != IFSelect_RetDone:
            raise IOError(f"écriture STEP impossible : {path}")
        notes.append("noms des pièces non conservés (export simple)")
    return notes
