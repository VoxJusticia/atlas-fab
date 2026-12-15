"""Épaisseur variable avec raccord : la zone à une épaisseur, le reste à une autre, transition sans marche."""
import numpy as np
import pytest
import pyvista as pv

from atlas_fab.core.mesh import Mesh
from atlas_fab.ops.region_ops import blend_profile, BLEND_PROFILES, surface_distance, variable_thickness


def _sleeve():
    """Manchon ouvert : cylindre de rayon 30, hauteur 80, sans fonds, triangles réguliers (~1,5 mm)."""
    nt, nz = 126, 54
    th = np.linspace(0, 2 * np.pi, nt, endpoint=False)
    z = np.linspace(-40, 40, nz)
    T, Z = np.meshgrid(th, z, indexing="ij")
    V = np.c_[30 * np.cos(T.ravel()), 30 * np.sin(T.ravel()), Z.ravel()]
    i, j = np.meshgrid(np.arange(nt), np.arange(nz - 1), indexing="ij")
    a, b = (i * nz + j).ravel(), (((i + 1) % nt) * nz + j).ravel()
    F = np.r_[np.c_[a, b, b + 1], np.c_[a, b + 1, a + 1]]     # normales vers l'extérieur
    return Mesh(V, F)


def _outer_radius(m: Mesh, z: float) -> float:
    v = m.vertices
    s = v[np.abs(v[:, 2] - z) < 1.0]
    return float(np.linalg.norm(s[:, :2], axis=1).max())         # paroi extérieure


def test_profiles_end_points():
    u = np.array([0.0, 1.0, 2.0])
    for k in BLEND_PROFILES:
        p = blend_profile(u, k)
        assert p[0] == pytest.approx(1) and p[1] == pytest.approx(0) and p[2] == pytest.approx(0)


def test_surface_distance_follows_surface():
    m = _sleeve()
    src = m.vertices[:, 2] > 39
    d = surface_distance(m, src, 1e9)
    far = np.argmin(m.vertices[:, 2])
    assert d[far] == pytest.approx(80, rel=0.05)          # le long de la paroi, pas à travers


def test_variable_thickness_ramp():
    m = _sleeve()
    zone = m.vertices[m.faces].mean(1)[:, 2] > 0
    # cylindre de PyVista : normales vers l'extérieur ; Extérieur = matière au-delà du rayon 30
    out = variable_thickness(m, zone, t_zone=6.0, t_rest=2.0, mode="Longueur", length=20.0,
                             profile=BLEND_PROFILES[0], voxel=0.5)
    tm = out.to_trimesh()
    assert tm.is_watertight
    r_zone, r_mid, r_rest = _outer_radius(out, 20), _outer_radius(out, -10), _outer_radius(out, -30)
    assert r_zone == pytest.approx(36, abs=0.6)
    assert r_mid == pytest.approx(34, abs=0.8)             # moitié du raccord droit : 6 → 2 sur 20 mm
    assert r_rest == pytest.approx(32, abs=0.6)


def test_needs_selection():
    m = _sleeve()
    with pytest.raises(ValueError):
        variable_thickness(m, None)


def _stepped_shell():
    """Coque fermée avec une marche : tube épais (rayon 30 → 36) en haut, tube fin (30 → 32) en bas, réunis."""
    import manifold3d as m3d

    def tube(r_in, r_out, z0, z1):
        o = m3d.Manifold.cylinder(z1 - z0, r_out, r_out, 96).translate([0, 0, z0])
        i = m3d.Manifold.cylinder(z1 - z0 + 2, r_in, r_in, 96).translate([0, 0, z0 - 1])
        return o - i
    return Mesh.from_manifold(tube(30, 36, 0, 40) + tube(30, 32, -40, 0.5))


def test_detect_and_smooth_step_on_shell():
    from atlas_fab.ops.region_ops import detect_step
    m = _stepped_shell()
    st = detect_step(m)
    assert st is not None
    assert st["t_zone"] == pytest.approx(6, abs=0.3) and st["t_rest"] == pytest.approx(2, abs=0.3)
    out = variable_thickness(m, None, t_zone=6.0, t_rest=2.0, length=12.0)
    tm = out.to_trimesh()
    assert tm.is_watertight and len(tm.split(only_watertight=False)) == 1
    assert tm.volume > m.to_trimesh().volume                       # matière ajoutée au pied de la marche
    import trimesh

    def radii(z):
        seg = trimesh.intersections.mesh_plane(tm, [0, 0, 1], [0, 0, z]).reshape(-1, 3)
        r = np.linalg.norm(seg[:, :2], axis=1)
        return r.min(), r.max()
    assert radii(-2)[1] > 33.0                                     # arrondi sous la marche
    assert radii(-30)[1] == pytest.approx(32, abs=0.3)             # plus bas : paroi fine intacte
    assert radii(20)[0] == pytest.approx(30, abs=0.3)              # creux intact
    assert radii(-2)[0] == pytest.approx(30, abs=0.3)
