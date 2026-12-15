"""Outil Édition (Tab) de la vue 3D : sélection de sommets / arêtes / faces et déplacement interactif.

Clic : sélectionner (Ctrl ou Maj : ajouter, re-clic : retirer ; Alt : retirer) · glisser dans le vide : sélection par
rectangle (éléments visibles seulement) · clic droit : tourner la vue.
G : déplacer à la souris ; pendant le déplacement X / Y / Z = axe, chiffres = valeur exacte (mm),
clic ou Entrée = valider, Échap ou clic droit = annuler.
"""
from __future__ import annotations

import numpy as np
import pyvista as pv
import vtk
from PySide6.QtCore import QEvent, QObject, Qt

from ..core import editmesh as em
from ..core.mesh import Mesh

EDIT_COLOR = "#FFA040"
AXES = {"x": np.array([1.0, 0, 0]), "y": np.array([0, 1.0, 0]), "z": np.array([0, 0, 1.0])}


class _GrabKeys(QObject):
    """Filtre d'application pendant un déplacement : toutes les touches vont à l'outil (pas aux raccourcis)."""

    def __init__(self, vp):
        super().__init__()
        self.vp = vp

    def eventFilter(self, obj, e):
        t = e.type()
        if t == QEvent.ShortcutOverride:
            e.accept()
            return True
        if t == QEvent.KeyPress:
            self.vp._grab_key(e)
            return True
        return False


class EditMixin:
    # ---------------------------------------------------------- état
    def _edit_init(self):
        self.edit_mode = "vertex"          # vertex | edge | face
        self.edit_sel: dict[int, np.ndarray] = {}
        self.edit_radius = 0.0             # influence douce (0 = aucune)
        self._grab = None
        self._grab_filter = None
        self._band = None                  # rectangle de sélection
        self._edit_press_pos = None
        self.editChangedCallbacks = []     # fonctions appelées quand la sélection d'édition change
        self._edit_syncing = False
        self.doc.selectionChanged.connect(self._face_selection_changed)

    def _face_selection_changed(self, obj):
        """Sélection de faces faite ailleurs (pinceau, zone, Tout…) : l'outil Édition la reprend."""
        if self._edit_syncing or obj is None:
            return
        self.edit_sel.pop(obj.id, None)
        if getattr(self, "tool", None) == "edit":
            self._draw_edit()
        for cb in self.editChangedCallbacks:
            cb()

    def edit_selection(self, obj=None):
        obj = obj or self.doc.active
        if obj is None:
            return np.zeros(0, np.int64)
        s = self.edit_sel.get(obj.id)
        if s is None and obj.selection is not None and len(obj.selection) == obj.mesh.n_faces \
                and obj.selection.any():
            faces = np.nonzero(obj.selection)[0]
            return faces if self.edit_mode == "face" else \
                np.asarray(em.convert(self.world_mesh_cached(obj), "face", faces, self.edit_mode), np.int64)
        if s is None:
            return np.zeros((0, 2) if self.edit_mode == "edge" else 0, np.int64)
        # maillage changé depuis (annuler, opération) : on oublie les éléments qui n'existent plus
        lim = obj.mesh.n_faces if self.edit_mode == "face" else obj.mesh.n_vertices
        if len(s) and (s.max() >= lim or s.min() < 0):
            ok = (s < lim).all(1) if s.ndim == 2 else (s < lim)
            s = s[ok]
            if self.edit_mode == "edge" and len(s):
                e = em.unique_edges(obj.mesh.faces)
                key = lambda a: a[:, 0] * lim + a[:, 1]  # noqa: E731
                s = s[np.isin(key(s), key(e))]
            self.edit_sel[obj.id] = s
        return s

    def set_edit_selection(self, obj, sel, render=True):
        if obj is None:
            return
        sel = np.asarray(sel, np.int64)
        if self.edit_mode == "edge":
            sel = np.unique(np.sort(sel.reshape(-1, 2), axis=1), axis=0) if len(sel) else np.zeros((0, 2), np.int64)
        else:
            sel = np.unique(sel)
        self.edit_sel[obj.id] = sel
        if self.edit_mode == "face":   # partagée avec la sélection de faces des autres opérations
            mask = np.zeros(obj.mesh.n_faces, bool)
            mask[sel] = True
            self._edit_syncing = True
            try:
                self.doc.set_selection(obj, mask if mask.any() else None)
            finally:
                self._edit_syncing = False
        self._draw_edit(render)
        for cb in self.editChangedCallbacks:
            cb()

    def set_edit_mode(self, mode: str):
        obj = self.doc.active
        if obj is not None and len(self.edit_selection(obj)) and mode != self.edit_mode:
            wm = self.world_mesh_cached(obj)
            new = em.convert(wm, self.edit_mode, self.edit_selection(obj), mode)
            if self.edit_mode == "face" and mode != "face":
                self._edit_syncing = True
                try:
                    self.doc.set_selection(obj, None)
                finally:
                    self._edit_syncing = False
            self.edit_mode = mode
            self.set_edit_selection(obj, new)
        else:
            self.edit_mode = mode
            self._draw_edit()

    def edit_vertex_mask(self, obj=None):
        obj = obj or self.doc.active
        return em.vertex_mask(self.world_mesh_cached(obj), self.edit_mode, self.edit_selection(obj))

    def edit_face_mask(self, obj=None):
        obj = obj or self.doc.active
        return em.faces_of(self.world_mesh_cached(obj), self.edit_mode, self.edit_selection(obj))

    # ---------------------------------------------------------- affichage
    def _edit_enter(self):
        obj = self.doc.active
        for o in self.doc.objects:
            a = self.obj_actors.get(o.id)
            if a is not None:
                a.prop.show_edges = o is obj
                a.prop.edge_color = "#2A2540"
                a.prop.line_width = 1
        self._draw_edit()

    def _edit_leave(self):
        self.edit_add_vertex = False
        self.grab_cancel()
        for o in self.doc.objects:
            a = self.obj_actors.get(o.id)
            if a is not None:
                a.prop.show_edges = False
        self.clear_overlay("edit")

    def _draw_edit(self, render=True):
        if self.tool != "edit":
            return
        obj = self.doc.active
        actors = []
        if obj is not None and obj.visible:
            wm = self.world_mesh_cached(obj)
            if self.edit_mode == "face" and obj.id not in self.edit_sel and obj.selection is not None \
                    and len(obj.selection) == wm.n_faces:     # ex. après Annuler : reprend la sélection de faces
                self.edit_sel[obj.id] = np.nonzero(obj.selection)[0]
            s = self.edit_selection(obj)
            lift = 1e-4 * float(np.linalg.norm(np.subtract(*wm.bounds()))) + 1e-6
            vn = em.vertex_normals(wm.vertices, wm.faces)
            vv = wm.vertices + vn * lift
            if wm.n_vertices <= 150_000 and self.edit_mode == "vertex":
                actors.append(self._m_add(pv.PolyData(vv), color="#1B1830", point_size=4,
                                          render_points_as_spheres=True))
            if len(s):
                if self.edit_mode == "vertex":
                    actors.append(self._m_add(pv.PolyData(vv[s]), color=EDIT_COLOR, point_size=10,
                                              render_points_as_spheres=True))
                elif self.edit_mode == "edge":
                    lines = np.column_stack([np.full(len(s), 2), s]).ravel()
                    actors.append(self._m_add(pv.PolyData(vv, lines=lines), color=EDIT_COLOR, line_width=4))
        for a in actors:
            a.GetMapper().SetResolveCoincidentTopologyToPolygonOffset()
        self._overlays["edit"] = self._overlays.get("edit", [])
        self.clear_overlay("edit", render=False)
        self._overlays["edit"] = actors
        for o in self.doc.objects:
            a = self.obj_actors.get(o.id)
            if a is not None:
                a.prop.show_edges = o is obj
        if render:
            self.render()

    # ---------------------------------------------------------- projection écran
    def _proj_display(self, pts: np.ndarray) -> np.ndarray:
        """Monde -> (x, y, z_buffer) en pixels (vectorisé)."""
        ren = self.renderer
        w, h = ren.GetSize()
        cam = ren.GetActiveCamera()
        m = cam.GetCompositeProjectionTransformMatrix(w / max(h, 1), -1, 1)
        M = np.array([[m.GetElement(i, j) for j in range(4)] for i in range(4)])
        p = np.column_stack([pts, np.ones(len(pts))]) @ M.T
        p = p[:, :3] / p[:, 3:4]
        ox, oy = ren.GetOrigin()
        return np.column_stack([(p[:, 0] + 1) / 2 * w + ox, (p[:, 1] + 1) / 2 * h + oy, (p[:, 2] + 1) / 2])

    def _display_to_world(self, x, y, z):
        ren = self.renderer
        ren.SetDisplayPoint(x, y, z)
        ren.DisplayToWorld()
        p = ren.GetWorldPoint()
        return np.array(p[:3]) / p[3]

    # ---------------------------------------------------------- souris
    def _edit_press(self, style, _ev):
        if self._grab is not None:
            self.grab_confirm()
            return
        self._edit_press_pos = self.iren.get_event_position()

    def _edit_move(self, style, _ev):
        if self._grab is not None:
            self._grab_update()
            return
        if style.GetState() != 0:
            style.OnMouseMove()
            return
        if self._edit_press_pos is not None:
            x, y = self.iren.get_event_position()
            px, py = self._edit_press_pos
            if abs(x - px) + abs(y - py) > 4:
                self._show_band(px, py, x, y)
                return
        style.OnMouseMove()

    def _edit_release(self, style, _ev):
        if self._edit_press_pos is None:
            return
        x, y = self.iren.get_event_position()
        px, py = self._edit_press_pos
        self._edit_press_pos = None
        self._hide_band()
        # Ctrl ou Maj : ajouter (un clic sur un élément déjà choisi le retire) · Alt : retirer
        it = self.iren.interactor
        remove = bool(it.GetAltKey())
        add = not remove and bool(it.GetShiftKey() or it.GetControlKey())
        if getattr(self, "edit_add_vertex", False) and abs(x - px) + abs(y - py) <= 4:
            self.edit_add_vertex = False
            obj, cell, point = self._pick()
            cb = getattr(self, "on_add_vertex", None)
            if obj is not None and cell >= 0 and cb is not None:
                cb(obj, cell, point)
            return
        if abs(x - px) + abs(y - py) > 4:
            self._box_select(min(x, px), min(y, py), max(x, px), max(y, py), add, remove)
        else:
            self._click_select(add, remove)

    def _click_select(self, add: bool, remove: bool):
        obj, cell, point = self._pick()
        cur = self.edit_selection(obj) if obj is not None else None
        if obj is None or cell < 0:
            if not (add or remove) and obj is not None:
                self.set_edit_selection(obj, cur[:0])
            return
        wm = self.world_mesh_cached(obj)
        tri = wm.faces[cell]
        if self.edit_mode == "vertex":
            el = np.array([tri[np.argmin(np.linalg.norm(wm.vertices[tri] - point, axis=1))]])
            same = np.isin(cur, el)
        elif self.edit_mode == "edge":
            pairs = np.array([[tri[0], tri[1]], [tri[1], tri[2]], [tri[2], tri[0]]])
            a, b = wm.vertices[pairs[:, 0]], wm.vertices[pairs[:, 1]]
            ab = b - a
            t = np.clip(((point - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-30), 0, 1)
            el = np.sort(pairs[[np.argmin(np.linalg.norm(a + t[:, None] * ab - point, axis=1))]], axis=1)
            same = (cur == el[0]).all(1) if len(cur) else np.zeros(0, bool)
        else:
            el = np.array([cell])
            same = np.isin(cur, el)
        if remove or (add and same.any()):
            new = cur[~same]
        elif add:
            new = np.concatenate([cur, el]) if len(cur) else el
        else:
            new = el
        self.set_edit_selection(obj, new)

    def _box_select(self, x0, y0, x1, y1, add, remove):
        obj = self.doc.active
        if obj is None:
            return
        wm = self.world_mesh_cached(obj)
        d = self._proj_display(wm.vertices)
        inside = (d[:, 0] >= x0) & (d[:, 0] <= x1) & (d[:, 1] >= y0) & (d[:, 1] <= y1)
        # visibles seulement : profondeur du sommet comparée au tampon de profondeur de la vue
        idx = np.nonzero(inside)[0]
        if len(idx):
            zb, ix, iy, w, h = self._depth_buffer(x0, y0, x1, y1)
            if zb is not None:
                cx = np.clip(np.round(d[idx, 0]).astype(int) - ix, 0, w - 1)
                cy = np.clip(np.round(d[idx, 1]).astype(int) - iy, 0, h - 1)
                # min sur un voisinage 3×3 : un sommet sur une arête vive reste visible
                zmax = zb.copy()
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        zmax = np.maximum(zmax, np.roll(np.roll(zb, dy, 0), dx, 1))
                span = float(np.ptp(d[:, 2])) if len(d) > 1 else 0.0
                vis = d[idx, 2] <= zmax[cy, cx] + max(1e-4, span * 0.01)
                inside[idx[~vis]] = False
        if self.edit_mode == "vertex":
            el = np.nonzero(inside)[0]
        elif self.edit_mode == "edge":
            e = em.unique_edges(wm.faces)
            el = e[inside[e].all(1)]
        else:
            el = np.nonzero(inside[wm.faces].all(1))[0]
        cur = self.edit_selection(obj)
        if remove:
            if self.edit_mode == "edge":
                key = lambda a: a[:, 0] * wm.n_vertices + a[:, 1]  # noqa: E731
                new = cur[~np.isin(key(cur), key(el))] if len(cur) else cur
            else:
                new = cur[~np.isin(cur, el)]
        elif add:
            new = np.concatenate([cur, el]) if len(cur) else el
        else:
            new = el
        self.set_edit_selection(obj, new)

    def _depth_buffer(self, x0, y0, x1, y1):
        """Tampon de profondeur (0 = près) du rectangle. L'anticrénelage SSAA rend dans un tampon séparé :
        on le coupe le temps d'un rendu pour lire une profondeur valable."""
        ix, iy = int(max(np.floor(x0), 0)), int(max(np.floor(y0), 0))
        W, H = self.ren_win.GetSize()
        x1, y1 = int(min(np.ceil(x1), W - 1)), int(min(np.ceil(y1), H - 1))
        w, h = x1 - ix + 1, y1 - iy + 1
        if w <= 0 or h <= 0:
            return None, ix, iy, 1, 1
        hidden = [a for key, acts in self._overlays.items() for a in acts]
        for a in hidden:
            a.SetVisibility(False)
        try:
            self.disable_anti_aliasing()
            self.ren_win.Render()
            z = vtk.vtkFloatArray()
            self.ren_win.GetZbufferData(ix, iy, x1, y1, z)
            from vtkmodules.util.numpy_support import vtk_to_numpy
            zb = vtk_to_numpy(z).reshape(h, w).astype(float) if z.GetNumberOfTuples() == w * h else None
        finally:
            for a in hidden:
                a.SetVisibility(True)
            self.enable_anti_aliasing("ssaa")
            self.render()
        if zb is not None and np.ptp(zb) == 0 and zb.flat[0] in (0.0, 1.0) and zb.flat[0] == 0.0:
            return None, ix, iy, w, h
        return zb, ix, iy, w, h

    def _show_band(self, x0, y0, x1, y1):
        if self._band is None:
            pts = vtk.vtkPoints()
            pts.SetNumberOfPoints(5)
            poly = vtk.vtkPolyData()
            poly.SetPoints(pts)
            line = vtk.vtkPolyLine()
            line.GetPointIds().SetNumberOfIds(5)
            for i in range(5):
                line.GetPointIds().SetId(i, i)
            cells = vtk.vtkCellArray()
            cells.InsertNextCell(line)
            poly.SetLines(cells)
            mapper = vtk.vtkPolyDataMapper2D()
            mapper.SetInputData(poly)
            actor = vtk.vtkActor2D()
            actor.SetMapper(mapper)
            actor.GetProperty().SetColor(1.0, 0.63, 0.25)
            actor.GetProperty().SetLineWidth(1.5)
            self.renderer.AddActor2D(actor)
            self._band = (actor, poly, pts)
        actor, poly, pts = self._band
        for i, (x, y) in enumerate([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]):
            pts.SetPoint(i, x, y, 0)
        pts.Modified()
        poly.Modified()
        actor.SetVisibility(True)
        self.render()

    def _hide_band(self):
        if self._band is not None:
            self._band[0].SetVisibility(False)
            self.render()

    # ---------------------------------------------------------- déplacement interactif (G)
    @property
    def grabbing(self) -> bool:
        return self._grab is not None

    def start_grab(self, base: Mesh | None = None, vm: np.ndarray | None = None, axis=None, label="déplacé",
                   new_sel=None, new_mode=None):
        """base / vm : maillage monde de départ et sommets à déplacer (défaut : objet actif + sélection).
        axis : contrainte initiale (vecteur). new_sel / new_mode : sélection d'édition après validation."""
        obj = self.doc.active
        if obj is None or self.tool != "edit":
            return False
        base = base if base is not None else self.world_mesh_cached(obj)
        vm = vm if vm is not None else self.edit_vertex_mask(obj)
        if not vm.any():
            return False
        w = em.weights(base.vertices, vm, self.edit_radius)
        center = base.vertices[vm].mean(0)
        x, y = self.iren.get_event_position()
        zc = self._proj_display(center[None])[0, 2]
        actor = self.obj_actors[obj.id]
        poly = base.to_pyvista()
        actor.mapper.dataset = poly
        actor.user_matrix = np.eye(4)
        self.clear_overlay("edit", render=False)
        self._grab = dict(obj=obj, base=base, w=w, center=center, start=(x, y), zc=zc, poly=poly,
                          axis=None if axis is None else np.asarray(axis, float) / np.linalg.norm(axis),
                          custom_axis=axis is not None, typed="", delta=np.zeros(3), label=label,
                          new_sel=new_sel, new_mode=new_mode)
        self._grab_filter = _GrabKeys(self)
        from PySide6.QtWidgets import QApplication
        QApplication.instance().installEventFilter(self._grab_filter)
        self.setFocus()
        self._grab_update()
        return True

    def _grab_update(self):
        g = self._grab
        if g is None:
            return
        if g["typed"] not in ("", "-", ".", "-."):
            val = float(g["typed"])
            ax = g["axis"] if g["axis"] is not None else np.array(self.camera.GetViewUp()) * 0 + \
                np.cross(np.array(self.camera.GetViewUp()), np.array(self.camera.GetDirectionOfProjection()))
            delta = val * ax / np.linalg.norm(ax)
        else:
            x, y = self.iren.get_event_position()
            p0 = self._display_to_world(*g["start"], g["zc"])
            p1 = self._display_to_world(x, y, g["zc"])
            delta = p1 - p0
            if g["axis"] is not None:
                delta = (delta @ g["axis"]) * g["axis"]
        g["delta"] = delta
        g["poly"].points = g["base"].vertices + g["w"][:, None] * delta
        ax_txt = "" if g["axis"] is None else (" · axe " + next((k.upper() for k, a in AXES.items()
                                                                  if np.allclose(np.abs(a), np.abs(g["axis"]))),
                                                                 "normale"))
        self.measured.emit(f"Déplacement {np.linalg.norm(delta):.3f} mm (ΔX {delta[0]:.3f} · ΔY {delta[1]:.3f} · "
                           f"ΔZ {delta[2]:.3f}){ax_txt}" + (f" · saisie {g['typed']}" if g["typed"] else ""))
        self.render()

    def _grab_key(self, e):
        g = self._grab
        if g is None:
            return
        k, t = e.key(), e.text().lower()
        if k in (Qt.Key_Return, Qt.Key_Enter):
            self.grab_confirm()
        elif k == Qt.Key_Escape:
            self.grab_cancel()
        elif t in AXES:
            a = AXES[t]
            g["axis"] = None if (g["axis"] is not None and np.allclose(g["axis"], a)) else a
            self._grab_update()
        elif t == "n" and g["custom_axis"] is False:
            obj_mesh = g["base"]
            n = em.vertex_normals(obj_mesh.vertices, obj_mesh.faces)[g["w"] >= 1].mean(0)
            if np.linalg.norm(n) > 1e-9:
                g["axis"] = n / np.linalg.norm(n)
                self._grab_update()
        elif k == Qt.Key_Backspace:
            g["typed"] = g["typed"][:-1]
            self._grab_update()
        elif t and (t.isdigit() or t in ".,-"):
            g["typed"] += "." if t == "," else t
            self._grab_update()

    def _grab_end(self):
        from PySide6.QtWidgets import QApplication
        if self._grab_filter is not None:
            QApplication.instance().removeEventFilter(self._grab_filter)
            self._grab_filter = None
        g, self._grab = self._grab, None
        return g

    def grab_confirm(self):
        g = self._grab_end()
        if g is None:
            return
        obj = g["obj"]
        if np.linalg.norm(g["delta"]) < 1e-12:
            self._restore_after_grab(obj)
            return
        res = Mesh(g["base"].vertices + g["w"][:, None] * g["delta"], g["base"].faces.copy())
        self.editApplied.emit(obj, res, g["label"], g["new_sel"], g["new_mode"])

    def grab_cancel(self):
        g = self._grab_end()
        if g is None:
            return
        self._restore_after_grab(g["obj"])
        self.measured.emit("Déplacement annulé")

    def _restore_after_grab(self, obj):
        keep = self.edit_sel.get(obj.id)
        self._on_changed(obj, True)          # remet le maillage et la transformation de l'objet
        if keep is not None:
            self.edit_sel[obj.id] = keep
        self._draw_edit()
