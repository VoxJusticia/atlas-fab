"""Maillage triangulaire de base : tableaux numpy, conversions vers les bibliothèques natives."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Mesh:
    vertices: np.ndarray  # (N, 3) float64, en mm
    faces: np.ndarray     # (M, 3) int64, indices de sommets, orientation CCW vers l'extérieur

    def __post_init__(self):
        self.vertices = np.ascontiguousarray(self.vertices, dtype=np.float64).reshape(-1, 3)
        self.faces = np.ascontiguousarray(self.faces, dtype=np.int64).reshape(-1, 3)
        # les vues renvoyées par les bibliothèques natives peuvent être en lecture seule
        if not self.vertices.flags.writeable:
            self.vertices = self.vertices.copy()
        if not self.faces.flags.writeable:
            self.faces = self.faces.copy()

    # ------------------------------------------------------------------ infos
    @property
    def n_vertices(self) -> int:
        return len(self.vertices)

    @property
    def n_faces(self) -> int:
        return len(self.faces)

    def copy(self) -> "Mesh":
        return Mesh(self.vertices.copy(), self.faces.copy())

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        if self.n_vertices == 0:
            z = np.zeros(3)
            return z, z
        return self.vertices.min(axis=0), self.vertices.max(axis=0)

    def center(self) -> np.ndarray:
        lo, hi = self.bounds()
        return (lo + hi) / 2

    def stl_size_bytes(self) -> int:
        """Taille d'un STL binaire : 84 octets d'en-tête + 50 par triangle."""
        return 84 + 50 * self.n_faces

    def edge_lengths(self) -> np.ndarray:
        v, f = self.vertices, self.faces
        e = np.concatenate([v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 1]], v[f[:, 0]] - v[f[:, 2]]])
        return np.linalg.norm(e, axis=1)

    def volume(self) -> float:
        v, f = self.vertices, self.faces
        if len(f) == 0:
            return 0.0
        a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
        return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)

    def area(self) -> float:
        v, f = self.vertices, self.faces
        if len(f) == 0:
            return 0.0
        return float(np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1).sum() / 2)

    def boundary_edge_count(self) -> int:
        """Nombre d'arêtes de bord (0 = maillage fermé)."""
        f = self.faces
        if len(f) == 0:
            return 0
        e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1).astype(np.int64)
        key = np.sort(e[:, 0] * (int(e.max()) + 1) + e[:, 1])     # 1 entier par arête : 10× plus rapide qu'un unique 2D
        starts = np.flatnonzero(np.r_[True, key[1:] != key[:-1], True])
        return int((np.diff(starts) == 1).sum())

    def _fingerprint(self):
        v, f = self.vertices, self.faces
        return (v.__array_interface__["data"][0], v.shape, f.__array_interface__["data"][0], f.shape,
                float(v[::97].sum()), int(f[::97].sum()))

    def stats(self, scale=(1.0, 1.0, 1.0)) -> dict:
        """Infos coûteuses (arêtes de bord, volume, longueurs d'arêtes), mises en cache : un simple déplacement ou une
        rotation ne les recalcule pas. `scale` : échelle de l'objet (repère local)."""
        key = (self._fingerprint(), tuple(np.round(np.asarray(scale, float), 12)))
        cache = self.__dict__.setdefault("_stats_cache", {})
        hit = cache.get(key)
        if hit is None:
            m = self if np.allclose(scale, 1.0) else Mesh(self.vertices * np.asarray(scale, float), self.faces)
            e = m.edge_lengths()
            hit = dict(holes=self.boundary_edge_count(), volume=m.volume(),
                       emean=float(e.mean()) if len(e) else 0.0, emax=float(e.max()) if len(e) else 0.0)
            if len(cache) > 8:
                cache.clear()
            cache[key] = hit
        return hit

    # ------------------------------------------------------------ géométrie
    def transformed(self, matrix: np.ndarray) -> "Mesh":
        m = np.asarray(matrix, dtype=np.float64)
        v = self.vertices @ m[:3, :3].T + m[:3, 3]
        f = self.faces
        if np.linalg.det(m[:3, :3]) < 0:  # miroir : on garde les normales vers l'extérieur
            f = f[:, [0, 2, 1]]
        return Mesh(v, f.copy())

    # --------------------------------------------------------- conversions
    def to_pyvista(self):
        import pyvista as pv
        if self.n_faces == 0:
            return pv.PolyData()
        return pv.PolyData.from_regular_faces(self.vertices, self.faces)

    def to_trimesh(self, process: bool = False):
        import trimesh
        return trimesh.Trimesh(self.vertices, self.faces, process=process)

    def to_meshlab(self):
        import pymeshlab
        ms = pymeshlab.MeshSet()
        ms.add_mesh(pymeshlab.Mesh(vertex_matrix=self.vertices, face_matrix=self.faces.astype(np.int32)))
        return ms

    @staticmethod
    def from_meshlab(ms) -> "Mesh":
        m = ms.current_mesh()
        return Mesh(m.vertex_matrix(), m.face_matrix())

    def to_manifold(self):
        import manifold3d as m3
        mesh = m3.Mesh64(vert_properties=self.vertices, tri_verts=self.faces.astype(np.uint64)) \
            if hasattr(m3, "Mesh64") else \
            m3.Mesh(vert_properties=self.vertices.astype(np.float32), tri_verts=self.faces.astype(np.uint32))
        man = m3.Manifold(mesh)
        if man.status() != m3.Error.NoError:
            raise ValueError(
                f"Le maillage n'est pas un solide fermé valide ({man.status().name}). "
                "Lancez d'abord « Réparer » puis « Remplir les trous »."
            )
        return man

    @staticmethod
    def from_manifold(man) -> "Mesh":
        m = man.to_mesh64() if hasattr(man, "to_mesh64") else man.to_mesh()
        return Mesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts))
