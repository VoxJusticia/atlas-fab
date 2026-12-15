"""Import / export STL et STEP (OpenCASCADE pour le STEP)."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from ..native import weld_vertices
from .mesh import Mesh

MESH_FILTER = ("Modèles 3D (*.stl *.step *.stp *.obj *.ply *.3mf);;STL (*.stl);;STEP (*.step *.stp);;"
               "OBJ (*.obj);;PLY (*.ply);;3MF (*.3mf)")
MODEL_EXT = (".stl", ".step", ".stp", ".obj", ".ply", ".3mf")


def _static(cls, name):
    """OCP expose les méthodes statiques avec ou sans suffixe `_s` selon la version."""
    return getattr(cls, name + "_s", None) or getattr(cls, name)


# =================================================================== import
def load(path: str | Path) -> tuple[Mesh, object]:
    """Renvoie (maillage, B-rep ou None)."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".stl":
        return load_stl(path), None
    if ext in (".step", ".stp"):
        return load_step(path)
    raise ValueError(f"Format non supporté : {ext}")


def load_parts(path: str | Path) -> list:
    """Tous les objets du fichier : liste de formats.Part (+ attribut brep pour le STEP).
    STEP : en mm (OpenCASCADE convertit) ; 3MF : unité du fichier ; STL / OBJ / PLY : unité inconnue."""
    from .formats import READERS, Part
    path = Path(path)
    ext = path.suffix.lower()
    if ext in READERS:
        parts = READERS[ext](path)
        for p in parts:
            p.brep = None
        return parts
    mesh, brep = load(path)
    p = Part(path.stem, mesh, None, "mm" if ext in (".step", ".stp") else None)
    p.brep = brep
    return [p]


def load_stl(path: Path) -> Mesh:
    import trimesh
    tm = trimesh.load(str(path), file_type="stl", force="mesh", process=False)
    v, f = weld_vertices(np.asarray(tm.vertices, dtype=np.float64), np.asarray(tm.faces, dtype=np.int64), 1e-6)
    return Mesh(v, f)


def load_step(path: Path) -> tuple[Mesh, object]:
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise IOError(f"Lecture STEP impossible : {path.name}")
    reader.TransferRoots()
    shape = reader.OneShape()
    return tessellate(shape), shape


def tessellate(shape, rel_deflection: float = 5e-4, angular: float = 0.25) -> Mesh:
    from OCP.BRep import BRep_Tool
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.Bnd import Bnd_Box
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    box = Bnd_Box()
    _static(BRepBndLib, "Add")(shape, box)
    lo, hi = box.CornerMin(), box.CornerMax()
    diag = float(np.linalg.norm([hi.X() - lo.X(), hi.Y() - lo.Y(), hi.Z() - lo.Z()])) or 1.0
    BRepMesh_IncrementalMesh(shape, max(diag * rel_deflection, 1e-3), False, angular, True)

    to_face = _static(TopoDS, "Face")
    get_tri = _static(BRep_Tool, "Triangulation")
    verts, faces, offset = [], [], 0
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face = to_face(exp.Current())
        loc = TopLoc_Location()
        tri = get_tri(face, loc)
        if tri is not None:
            trsf = loc.Transformation()
            n = tri.NbNodes()
            pts = np.empty((n, 3))
            for i in range(n):
                p = tri.Node(i + 1).Transformed(trsf)
                pts[i] = (p.X(), p.Y(), p.Z())
            m = tri.NbTriangles()
            t = np.empty((m, 3), dtype=np.int64)
            for j in range(m):
                tj = tri.Triangle(j + 1)
                t[j] = (tj.Value(1), tj.Value(2), tj.Value(3))
            t -= 1
            if face.Orientation() == TopAbs_REVERSED:
                t = t[:, [0, 2, 1]]
            verts.append(pts)
            faces.append(t + offset)
            offset += n
        exp.Next()
    if not verts:
        raise ValueError("Le fichier STEP ne contient aucune surface.")
    v, f = weld_vertices(np.concatenate(verts), np.concatenate(faces), diag * 1e-7)
    return Mesh(v, f)


# =================================================================== export
def save(path: str | Path, mesh: Mesh, brep=None):
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".stl":
        save_stl(path, mesh)
    elif ext in (".step", ".stp"):
        save_step(path, mesh, brep)
    else:
        raise ValueError(f"Format non supporté : {ext}")


def save_parts(path: str | Path, parts: list):
    """Écrit plusieurs objets dans un seul fichier (STL fusionné, OBJ, PLY fusionné, 3MF)."""
    from .formats import WRITERS
    path = Path(path)
    ext = path.suffix.lower()
    if ext in WRITERS:
        WRITERS[ext](path, parts)
    elif ext == ".stl":
        v = np.vstack([p.mesh.vertices for p in parts])
        off = np.cumsum([0] + [p.mesh.n_vertices for p in parts[:-1]])
        save_stl(path, Mesh(v, np.vstack([p.mesh.faces + o for p, o in zip(parts, off)])))
    else:
        raise ValueError(f"Format non supporté : {ext}")


def save_stl(path: Path, mesh: Mesh):
    mesh.to_trimesh().export(str(path), file_type="stl")


def save_step(path: Path, mesh: Mesh, brep=None):
    """B-rep d'origine si disponible (précision exacte), sinon coque de facettes depuis le maillage."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    shape = brep if brep is not None else mesh_to_shape(mesh)
    writer = STEPControl_Writer()
    writer.Transfer(shape, STEPControl_AsIs)
    if writer.Write(str(path)) != IFSelect_RetDone:
        raise IOError(f"Écriture STEP impossible : {path}")


def mesh_to_shape(mesh: Mesh):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeShapeOnMesh
    from OCP.gp import gp_Pnt
    from OCP.Poly import Poly_Triangle, Poly_Triangulation

    tri = Poly_Triangulation(mesh.n_vertices, mesh.n_faces, False)
    for i, (x, y, z) in enumerate(mesh.vertices.tolist(), start=1):
        tri.SetNode(i, gp_Pnt(x, y, z))
    for j, (a, b, c) in enumerate((mesh.faces + 1).tolist(), start=1):
        tri.SetTriangle(j, Poly_Triangle(a, b, c))
    builder = BRepBuilderAPI_MakeShapeOnMesh(tri)
    builder.Build()
    return builder.Shape()


def transform_brep(shape, matrix: np.ndarray):
    """Applique une matrice 4x4 à une B-rep (similitude exacte, sinon transformation générale)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_GTransform, BRepBuilderAPI_Transform
    from OCP.gp import gp_GTrsf, gp_Mat, gp_Trsf, gp_XYZ

    m = np.asarray(matrix, dtype=float)
    lin = m[:3, :3]
    norms = np.linalg.norm(lin, axis=0)
    if np.allclose(norms, norms[0], rtol=1e-9) and np.linalg.det(lin) > 0:
        t = gp_Trsf()
        t.SetValues(*m[0, :4], *m[1, :4], *m[2, :4])
        return BRepBuilderAPI_Transform(shape, t, True).Shape()
    g = gp_GTrsf()
    g.SetVectorialPart(gp_Mat(*lin.reshape(-1)))
    g.SetTranslationPart(gp_XYZ(*m[:3, 3]))
    return BRepBuilderAPI_GTransform(shape, g, True).Shape()
