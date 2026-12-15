"""Formats OBJ / PLY / 3MF : aller-retour (objets, couleurs, volumes), 3MF de trancheur, unités."""
import zipfile

import numpy as np
import pytest

from atlas_fab.core import io
from atlas_fab.core.formats import Part, guess_unit
from atlas_fab.core.mesh import Mesh


@pytest.fixture
def parts():
    import trimesh
    b = trimesh.creation.box((10, 20, 30))
    s = trimesh.creation.icosphere(subdivisions=2, radius=5)
    s.apply_translation((30, 0, 0))
    return [Part("boîte", Mesh(b.vertices, b.faces), "#C83232"), Part("boule", Mesh(s.vertices, s.faces), "#3264C8")]


@pytest.mark.parametrize("ext", [".3mf", ".obj"])
def test_multi_object_roundtrip(tmp_path, parts, ext):
    p = tmp_path / f"t{ext}"
    io.save_parts(p, parts)
    back = io.load_parts(p)
    assert [q.name for q in back] == ["boîte", "boule"]
    assert [q.color for q in back] == ["#C83232", "#3264C8"]
    for a, b in zip(parts, back):
        assert b.mesh.boundary_edge_count() == 0
        assert abs(b.mesh.volume()) == pytest.approx(abs(a.mesh.volume()), rel=1e-5)
    assert back[0].unit == ("mm" if ext == ".3mf" else None)


@pytest.mark.parametrize("ext", [".ply", ".stl"])
def test_merged_roundtrip(tmp_path, parts, ext):
    p = tmp_path / f"t{ext}"
    io.save_parts(p, parts)
    back = io.load_parts(p)
    assert len(back) == 1
    assert back[0].mesh.n_faces == sum(q.mesh.n_faces for q in parts)


def test_slicer_3mf(tmp_path, parts):
    """Objet rangé dans un fichier séparé, assemblé par composant, transformations et unité en cm."""
    b = parts[0].mesh
    obj = ('<?xml version="1.0"?><model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/'
           'core/2015/02"><resources><object id="1" type="model"><mesh><vertices>' +
           "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in b.vertices.tolist()) +
           "</vertices><triangles>" +
           "".join(f'<triangle v1="{x}" v2="{y}" v3="{z}"/>' for x, y, z in b.faces.tolist()) +
           "</triangles></mesh></object></resources><build/></model>")
    main = ('<?xml version="1.0"?><model unit="centimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/'
            'core/2015/02" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"><resources>'
            '<object id="2" name="Pièce" type="model"><components><component p:path="/3D/Objects/o.model" '
            'objectid="1" transform="1 0 0 0 1 0 0 0 1 5 0 0"/></components></object></resources><build>'
            '<item objectid="2" transform="1 0 0 0 1 0 0 0 1 0 0 10"/></build></model>')
    p = tmp_path / "slicer.3mf"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("3D/3dmodel.model", main)
        z.writestr("3D/Objects/o.model", obj)
    (q,) = io.load_parts(p)
    assert q.name == "Pièce" and q.unit == "cm"
    lo, hi = q.mesh.bounds()
    assert np.allclose(lo, [0, -10, -5]) and np.allclose(hi, [10, 10, 25])


def test_guess_unit(parts):
    m = parts[0].mesh
    assert guess_unit(m) is None                                     # 30 mm : plausible
    assert guess_unit(Mesh(m.vertices / 1000, m.faces)) == "m"       # 0,03 : des mètres
    assert guess_unit(Mesh(m.vertices * 1000, m.faces)) == "µm"


def test_app_import_converts_units(qt_app, tmp_path, parts):
    """Un 3MF en cm est converti en mm à l'import ; « Convertir les unités » corrige après coup."""
    from atlas_fab.app import MainWindow
    from atlas_fab.core.formats import save_3mf
    p = tmp_path / "cm.3mf"
    save_3mf(p, parts[:1])
    with zipfile.ZipFile(p) as z:
        files = {n: z.read(n) for n in z.namelist()}
    files["3D/3dmodel.model"] = files["3D/3dmodel.model"].replace(b'unit="millimeter"', b'unit="centimeter"')
    with zipfile.ZipFile(p, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    w = MainWindow()
    parts2 = io.load_parts(p)
    unit, _ = w._import_unit(str(p), parts2)
    assert unit == "cm"
    w.tasks.run = lambda title, fn, done, err: done(fn(), 0.0)      # import synchrone pour le test
    w.import_files([str(p)])
    obj = w.doc.active
    assert obj.color == "#C83232"
    assert np.ptp(obj.mesh.vertices, axis=0).max() == pytest.approx(300.0)
    w.doc.modified = False
    w.close()
