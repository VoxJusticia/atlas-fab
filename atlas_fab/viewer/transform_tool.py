"""Outils Déplacer / Tourner à la souris (clic gauche glissé sur un objet) et modes d'affichage du maillage.

Déplacer : l'objet suit la souris dans le plan de la vue (ou le long d'un axe X / Y / Z imposé), avec un pas
d'aimantation optionnel. Tourner : glisser horizontalement fait tourner l'objet autour de son centre, autour de
l'axe de la vue ou d'un axe X / Y / Z ; Ctrl aimante par pas de 15°. Une seule annulation par geste.
"""
from __future__ import annotations

import numpy as np

AXES = {"X": np.array([1.0, 0, 0]), "Y": np.array([0, 1.0, 0]), "Z": np.array([0, 0, 1.0])}
DISPLAY_MODES = [("solid", "Solide"), ("edges", "Solide + arêtes du maillage"), ("wire", "Fil de fer"),
                 ("xray", "Rayons X (transparent)")]


def rotation_matrix(axis, angle_deg) -> np.ndarray:
    a = np.asarray(axis, float)
    a = a / max(np.linalg.norm(a), 1e-30)
    t = np.radians(angle_deg)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(t) * K + (1 - np.cos(t)) * K @ K


class TransformMixin:
    def _xf_init(self):
        self.move_axis = "Libre"         # Libre | X | Y | Z
        self.move_snap = 0.0             # mm (0 = aucun)
        self.rotate_axis = "Vue"         # Vue | X | Y | Z
        self.rotate_snap = 15.0          # degrés, avec Ctrl
        self._xf = None
        self.display_mode = "solid"
        self.transformChangedCallbacks = []

    # ------------------------------------------------------------ affichage du maillage
    def set_display_mode(self, mode: str):
        self.display_mode = mode
        for obj in self.doc.objects:
            if obj.id in self.obj_actors:
                self._apply_display(obj)
        self.render()

    def _apply_display(self, obj):
        a = self.obj_actors.get(obj.id)
        if a is None:
            return
        mode = self.display_mode
        p = a.prop
        p.style = "wireframe" if mode == "wire" else "surface"
        editing = self.tool == "edit" and obj is self.doc.active
        p.show_edges = mode == "edges" or editing
        p.edge_color = "#2A2540"
        p.line_width = 1
        op = obj.opacity if mode != "xray" else min(obj.opacity, 0.3)
        p.opacity = op
        a.backface_prop.opacity = op

    # ------------------------------------------------------------ souris
    def _xf_press(self, style, _ev):
        obj, cell, point = self._pick_any()
        if obj is None or cell < 0:
            return
        if obj is not self.doc.active:
            self.doc.set_active(obj)
        self.doc.push_transform_undo(obj)
        x, y = self.iren.get_event_position()
        z = self._proj_display(point[None])[0, 2]
        self._xf = dict(obj=obj, x=x, y=y, z=z, p0=point, t0=obj.translation.copy(), r0=obj.rotation.copy())

    def _xf_move(self, style, _ev):
        if self._xf is None or style.GetState() != 0:
            style.OnMouseMove()
            return
        xf = self._xf
        obj = xf["obj"]
        x, y = self.iren.get_event_position()
        if self.tool == "move":
            a = self._display_to_world(xf["x"], xf["y"], xf["z"])
            b = self._display_to_world(x, y, xf["z"])
            d = b - a
            if self.move_axis in AXES:
                ax = AXES[self.move_axis]
                # le long d'un axe : point de l'axe le plus proche du rayon de la souris
                cam = np.array(self.camera.GetDirectionOfProjection())
                n = np.cross(ax, np.cross(cam, ax))
                if np.linalg.norm(n) > 1e-6:
                    n /= np.linalg.norm(n)
                    near = self._display_to_world(x, y, 0.0)
                    far = self._display_to_world(x, y, 1.0)
                    ray = far - near
                    den = ray @ n
                    if abs(den) > 1e-12:
                        hit = near + ray * ((xf["p0"] - near) @ n) / den
                        d = ax * ((hit - xf["p0"]) @ ax)
                else:
                    d = ax * (d @ ax)
            if self.move_snap > 0:
                d = np.round(d / self.move_snap) * self.move_snap
            obj.translation = xf["t0"] + d
            info = f"Déplacement : ({d[0]:.2f}, {d[1]:.2f}, {d[2]:.2f}) mm · |d| = {np.linalg.norm(d):.2f} mm"
        else:
            ang = (x - xf["x"]) * 0.5
            if self.iren.interactor.GetControlKey() and self.rotate_snap > 0:
                ang = round(ang / self.rotate_snap) * self.rotate_snap
            ax = AXES.get(self.rotate_axis)
            if ax is None:
                ax = -np.array(self.camera.GetDirectionOfProjection())
            obj.rotation = rotation_matrix(ax, ang) @ xf["r0"]
            info = f"Rotation : {ang:.1f}° autour de {self.rotate_axis if self.rotate_axis in AXES else "l'axe de la vue"}"
        self.doc.notify(obj)
        self.measured.emit(info)

    def _xf_release(self, style, _ev):
        if self._xf is not None:
            obj = self._xf["obj"]
            self._xf = None
            self.doc.notify(obj)
            for cb in self.transformChangedCallbacks:
                cb(obj)
