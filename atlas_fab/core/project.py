"""Fichier de projet Atlas-Fab (.atlas).

Archive ZIP lisible par n'importe quel outil :
    project.json          liste des objets, propriétés, réglages de vue
    meshes/<n>.npz        sommets, faces, sélection (tableaux numpy binaires, chargement instantané)
    breps/<n>.brep        géométrie exacte OpenCASCADE des objets venus d'un STEP non modifiés
L'enregistrement passe par un fichier temporaire : un projet n'est jamais laissé à moitié écrit.
"""
from __future__ import annotations

import io as _io
import json
import os
import tempfile
import zipfile
from pathlib import Path

import numpy as np

from .curves import Curve
from .document import SceneObject
from .mesh import Mesh

EXTENSION = ".atlas"
FILE_FILTER = "Projet Atlas-Fab (*.atlas)"
FORMAT = "atlas-project"
VERSION = 1


def _npz_bytes(**arrays) -> bytes:
    buf = _io.BytesIO()
    np.savez(buf, **arrays)
    return buf.getvalue()


def _brep_bytes(shape) -> bytes:
    from OCP.BRepTools import BRepTools
    fd, tmp = tempfile.mkstemp(suffix=".brep")
    os.close(fd)
    try:
        (getattr(BRepTools, "Write_s", None) or BRepTools.Write)(shape, tmp)
        return Path(tmp).read_bytes()
    finally:
        os.remove(tmp)


def _brep_from_bytes(data: bytes):
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape
    fd, tmp = tempfile.mkstemp(suffix=".brep")
    os.close(fd)
    try:
        Path(tmp).write_bytes(data)
        shape = TopoDS_Shape()
        (getattr(BRepTools, "Read_s", None) or BRepTools.Read)(shape, tmp, BRep_Builder())
        return shape
    finally:
        os.remove(tmp)


def _jsonable(x):
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, np.ndarray):
        return x.tolist()
    if isinstance(x, np.generic):
        return x.item()
    return x


def save(path: str | Path, objects: list[SceneObject], active: SceneObject | None, view: dict):
    path = Path(path)
    if path.suffix.lower() != EXTENSION:
        path = path.with_suffix(EXTENSION)
    entries = []
    tmp = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for i, o in enumerate(objects):
            faces = o.mesh.faces
            if faces.size and faces.max() < 2**31:
                faces = faces.astype(np.int32)
            arrays = dict(vertices=o.mesh.vertices, faces=faces)
            if o.selection is not None:
                arrays["selection"] = np.packbits(o.selection)
            if getattr(o, "mask", None) is not None and len(o.mask) == o.mesh.n_vertices:
                arrays["mask"] = np.packbits(o.mask)
            mesh_name = f"meshes/{i}.npz"
            z.writestr(mesh_name, _npz_bytes(**arrays))
            brep_name = None
            if o.source_brep is not None:
                brep_name = f"breps/{i}.brep"
                z.writestr(brep_name, _brep_bytes(o.source_brep))
            cad_entry = None
            if getattr(o, "cad", None) is not None:
                base_name = None
                if o.cad.get("base") is not None:
                    base_name = f"breps/{i}_base.brep"
                    z.writestr(base_name, _brep_bytes(o.cad["base"]))
                cad_entry = dict(features=_jsonable(o.cad.get("features", [])), base=base_name)
            entries.append(dict(cad=cad_entry,
                name=o.name, color=o.color, opacity=o.opacity, visible=o.visible,
                scale=o.scale.tolist(), translation=o.translation.tolist(), rotation=o.rotation.tolist(),
                pivot=np.asarray(o.pivot).tolist(), mesh=mesh_name, brep=brep_name,
                curves=[dict(name=c.name, closed=c.closed, points=c.points.tolist()) for c in o.curves],
                dims=list(getattr(o, "dims", [])), material=getattr(o, "material", None),
                group=getattr(o, "group", None),
                active=o is active))
        z.writestr("project.json", json.dumps(
            dict(format=FORMAT, version=VERSION, view=view, objects=entries), indent=1, ensure_ascii=False))
    os.replace(tmp, path)
    return path


def load(path: str | Path) -> tuple[list[SceneObject], int | None, dict]:
    """Renvoie (objets, index de l'objet actif, réglages de vue)."""
    with zipfile.ZipFile(path) as z:
        meta = json.loads(z.read("project.json").decode("utf-8"))
        if meta.get("format") != FORMAT:
            raise ValueError("Ce fichier n'est pas un projet Atlas-Fab.")
        if meta.get("version", 0) > VERSION:
            raise ValueError("Projet créé par une version plus récente d'Atlas-Fab.")
        objects, active = [], None
        for i, e in enumerate(meta["objects"]):
            data = np.load(_io.BytesIO(z.read(e["mesh"])))
            mesh = Mesh(data["vertices"], data["faces"])
            o = SceneObject(name=e["name"], mesh=mesh, color=e["color"], opacity=e["opacity"],
                            visible=e["visible"])
            o.scale = np.array(e["scale"], dtype=float)
            o.translation = np.array(e["translation"], dtype=float)
            o.rotation = np.array(e["rotation"], dtype=float)
            o.pivot = np.array(e["pivot"], dtype=float)
            o.material = e.get("material")
            o.group = e.get("group")
            if "selection" in data:
                o.selection = np.unpackbits(data["selection"], count=mesh.n_faces).astype(bool)
            if "mask" in data:
                o.mask = np.unpackbits(data["mask"], count=mesh.n_vertices).astype(bool)
            o.dims = [dict(d) for d in e.get("dims", [])]
            o.curves = [Curve(c["name"], np.array(c["points"], dtype=float).reshape(-1, 3), c["closed"])
                        for c in e.get("curves", [])]
            if e.get("brep"):
                o.source_brep = _brep_from_bytes(z.read(e["brep"]))
            if e.get("cad"):
                c = e["cad"]
                o.cad = dict(features=[dict(f) for f in c.get("features", [])],
                             base=_brep_from_bytes(z.read(c["base"])) if c.get("base") else None)
            if e.get("active"):
                active = i
            objects.append(o)
    return objects, active, meta.get("view", {})
