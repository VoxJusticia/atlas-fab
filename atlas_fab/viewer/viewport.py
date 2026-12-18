"""Vue 3D (VTK via pyvistaqt) synchronisée avec le Document."""
from __future__ import annotations

from contextlib import contextmanager

import numpy as np
import pyvista as pv
import vtk
from PySide6.QtCore import QEvent, QTimer, Signal
from PySide6.QtGui import QColor
from pyvistaqt import QtInteractor

from ..core import curves as crv
from ..core import selection as sel
from ..core.document import DEFAULT_BACKGROUND, Document, SceneObject
from .edit_tool import EditMixin
from .transform_tool import TransformMixin

SELECTION_COLOR = "#FFA040"
MEASURE_COLOR = "#4DE1FF"
MASK_COLOR = "#7A7A80"
MEASURE_MODES = ["Distance", "Diamètre (3 points)", "Angle (3 points)", "Trou / cylindre (1 clic)"]


def _darker(hex_color: str, factor: int = 250) -> str:
    return QColor(hex_color).darker(factor).name()


class Viewport(EditMixin, TransformMixin, QtInteractor):
    objectPicked = Signal(object)  # SceneObject | None
    measured = Signal(str)         # texte du résultat de mesure
    sectionInfo = Signal(str)      # aires des sections en direct
    facePicked = Signal(object)
    alignPicked = Signal(object, int, object)
    pointPicked = Signal(object, int, object)    # outil « pick » : objet, face, point monde (clic unique)
    sculptApplied = Signal(object, object, str)
    editApplied = Signal(object, object, str, object, object)   # objet, maillage monde, libellé, sélection, mode

    def event(self, e):
        # Écran à une autre échelle (fenêtre réduite / déplacée entre écrans) : la taille logique ne change pas,
        # Qt n'appelle donc pas resizeGL et VTK garde l'ancienne taille en pixels -> cube et icônes décalés.
        if e.type() in (QEvent.DevicePixelRatioChange, QEvent.ScreenChangeInternal):
            QTimer.singleShot(0, self.resync_size)
        return super().event(e)

    def resync_size(self):
        """Recale la taille VTK (pixels physiques) sur celle du widget ; renvoie True si elle était fausse."""
        try:
            dpr = self.devicePixelRatioF()
            want = (max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr)))
            if tuple(self.ren_win.GetSize()) != want:
                self.ren_win.SetSize(*want)
                iren = self.ren_win.GetInteractor()
                if iren is not None:
                    iren.SetSize(*want)
                    iren.InvokeEvent("ConfigureEvent")
                self.ren_win.SetDPI(round(72 * dpr))
                self.update()
                self.render()
                return True
        except Exception:  # noqa: BLE001
            pass
        return False

    def __init__(self, document: Document, parent=None):
        super().__init__(parent)
        self.doc = document
        self.iren.interactor.AddObserver("MouseMoveEvent", self._cam_sync, 100.0)
        self.obj_actors: dict[int, pv.Actor] = {}
        self.bg_color = DEFAULT_BACKGROUND

        self.set_background(self.bg_color)
        self.renderer.SetNearClippingPlaneTolerance(2e-5)   # de très près, la surface ne disparaît pas
        self.enable_depth_peeling(number_of_peels=8)   # transparence correcte entre objets
        self.enable_anti_aliasing("ssaa")
        # cube de vue (comme Fusion 360) : faces / arêtes / coins cliquables, accueil, tout voir, roulis
        from .viewcube import ViewCube
        self.nav_gizmo = None
        from ..ui import theme
        self.viewcube = ViewCube(self, light=theme.current == "light")
        self._grid_actors: list = []
        self._grid_key = None
        self.grid_on = False
        self.bed = None                     # (x, y, z) du plateau affiché, ou None
        self._bed_actors: list = []
        self.dims_on = False                # cotes gardées affichées
        self._dims_actors: list = []
        self._lod: dict[int, tuple] = {}    # id objet -> (clé maillage, acteur allégé)
        self.lod_faces = 1_500_000          # au-delà : version allégée pendant les mouvements de vue
        self._lod_active = False
        self.ren_win.AddObserver("StartEvent", self._update_grid)

        # coupe
        self.section_plane = vtk.vtkPlane()
        self.section_enabled = False
        self.section_axis = 2
        self.section_ratio = 0.5
        self.section_flip = False

        # sélection par clic (sans déplacement de souris)
        self._press_pos = None
        self.iren.add_observer("LeftButtonPressEvent", self._on_press)
        self.iren.add_observer("LeftButtonReleaseEvent", self._on_release)

        document.objectAdded.connect(self._on_added)
        document.objectRemoved.connect(self._on_removed)
        document.objectChanged.connect(self._on_changed)
        document.activeChanged.connect(self._on_active_changed)
        document.selectionChanged.connect(self._apply_selection)
        document.curvesChanged.connect(self._refresh_curves)
        document.objectRemoved.connect(self._drop_curve_actors)
        document.activeChanged.connect(self._refresh_all_curves)   # seules les courbes de l'objet actif
        for sig in (document.objectChanged, document.objectAdded, document.objectRemoved):
            sig.connect(lambda *_: self.draw_dims() if self.dims_on else None)

        # courbes
        self._curve_actors: dict[int, list] = {}     # id objet -> acteurs
        self._world_cache: dict[int, tuple] = {}     # id objet -> (clé, maillage monde)
        self._drag = None                            # (objet, courbe, index du point)

        # outils de sélection de faces
        self.tool = "nav"            # nav | brush | region
        self.brush_radius = 3.0      # mm
        self.brush_type = "Sélection"
        self.brush_strength = 0.5
        self.brush_falloff = "Douce"
        self.sculpt_sym = "Aucune"       # symétrie du pinceau : Aucune | X | Y | Z
        self.sculpt_sym_center = "Centre de l'objet"   # ou « Origine »
        self._sculpt = None
        self.region_angle = 20.0     # degrés
        self._style_tags: list[tuple] = []
        self._painting = False
        self._stroke = None          # données monde de l'objet actif pendant un trait
        self._brush_actor = None

        # mesures
        self.measure_mode = MEASURE_MODES[0]
        self._measure_pts: list[np.ndarray] = []
        self._measure_actors: list = []
        self.last_measure: dict | None = None

        # analyses : cartes de distance par objet, tracés superposés, contours de coupe
        self._analysis: dict[int, tuple[np.ndarray, float]] = {}
        self._overlays: dict[str, list] = {}
        self._mf_cache: dict[int, tuple] = {}
        self._edit_init()
        self._xf_init()
        self.set_mouse_map()
        self._cam_state = None
        self.last_pick = None
        self.set_tool("nav")

    # ------------------------------------------------------------ objets
    def _on_added(self, obj: SceneObject):
        first = not self.obj_actors
        actor = self.add_mesh(obj.mesh.to_pyvista(), color=obj.color, opacity=obj.opacity,
                              smooth_shading=False, name=f"obj{obj.id}", reset_camera=False,
                              specular=0.25, specular_power=20)
        actor.backface_prop = pv.Property(color=_darker(obj.color))  # intérieur visible en coupe
        self.obj_actors[obj.id] = actor
        self._apply_props(obj)
        self._apply_selection(obj)
        self._apply_section_to(actor)
        if first:
            self.reset_camera()
        self._lod_schedule(obj)
        self.render()

    def _on_removed(self, obj_id: int):
        self._lod_drop(obj_id)
        self._analysis.pop(obj_id, None)
        self._mf_cache.pop(obj_id, None)
        actor = self.obj_actors.pop(obj_id, None)
        if actor is not None:
            self.remove_actor(actor, render=True)

    def _on_changed(self, obj: SceneObject, geometry: bool):
        if geometry and getattr(self, "_face_hl", None) and self.last_pick and self.last_pick.get("obj") is obj:
            self.highlight_face(None)          # la pièce a changé : l'ancienne face n'existe plus
        actor = self.obj_actors.get(obj.id)
        if actor is None:
            return
        if geometry:
            old = self._analysis.pop(obj.id, None)
            if old is not None and isinstance(old[0], str):
                self.clear_overlay("legend", render=False)     # légende de l'ancienne carte
            if self._grab is None:
                self.edit_sel.pop(obj.id, None)
            actor.mapper.dataset = obj.mesh.to_pyvista()
            self._lod_drop(obj.id)
            self._lod_schedule(obj)
            self._apply_selection(obj)
        self._apply_props(obj)
        self.update_section()
        self._refresh_curves(obj, render=False)
        self._draw_edit(render=False)
        self.render()

    def _apply_props(self, obj: SceneObject):
        actor = self.obj_actors[obj.id]
        actor.prop.color = obj.color
        actor.prop.opacity = obj.opacity
        actor.backface_prop.color = _darker(obj.color)
        actor.backface_prop.opacity = obj.opacity
        actor.visibility = obj.visible
        actor.user_matrix = obj.matrix()
        lut = actor.GetMapper().GetLookupTable()
        if lut is not None and lut.GetNumberOfTableValues() in (2, 3):
            c = QColor(obj.color)
            lut.SetTableValue(0, c.redF(), c.greenF(), c.blueF(), 1.0)
        self._highlight(obj, obj is self.doc.active)

    def _highlight(self, obj: SceneObject, active: bool):
        prop = self.obj_actors[obj.id].prop
        prop.ambient = 0.18 if active else 0.0
        self._apply_display(obj)

    def _refresh_highlight(self):
        for obj in self.doc.objects:
            if obj.id in self.obj_actors:
                self._highlight(obj, obj is self.doc.active)
        self.render()

    # ------------------------------------------------------------ affichage
    def set_background_color(self, color: str):
        self.bg_color = color
        self.set_background(color)

    def fit_all(self):
        self.reset_camera()
        self.render()

    def set_view(self, name: str, animate: bool = False):
        """Vues standard. Isométrique : avant-droite-dessus (comme la vue d'accueil du cube)."""
        dirs = {"xy": (0, 0, 1), "xz": (0, -1, 0), "yz": (1, 0, 0), "isometric": (1, -1, 1)}
        if animate and name in dirs:
            self.viewcube.look_from(np.array(dirs[name], float), fit=True)
            return
        if name == "isometric":
            cam = self.camera
            cam.SetFocalPoint(0, 0, 0)
            cam.SetPosition(1, -1, 1)
            cam.SetViewUp(0, 0, 1)
            self.camera_set = True
        else:
            getattr(self, f"view_{name}")()
        self.reset_camera()

    # ------------------------------------------------------------ gros maillages : affichage allégé
    def _lod_schedule(self, obj):
        if obj.mesh.n_faces > self.lod_faces:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, lambda o=obj: self._lod_build(o))

    def _lod_build(self, obj):
        """Version allégée (≈ 300 000 triangles, regroupement par cellules) affichée pendant qu'on tourne
        la vue ; les calculs utilisent toujours le maillage complet."""
        full = self.obj_actors.get(obj.id)
        if full is None or obj.mesh.n_faces <= self.lod_faces:
            return
        key = id(obj.mesh)
        if obj.id in self._lod and self._lod[obj.id][0] == key:
            return
        self._lod_drop(obj.id)
        qc = vtk.vtkQuadricClustering()
        qc.SetInputData(full.GetMapper().GetInput())
        n = int(np.clip(np.sqrt(300_000 / 2), 64, 1024))
        qc.SetNumberOfXDivisions(n)
        qc.SetNumberOfYDivisions(n)
        qc.SetNumberOfZDivisions(n)
        qc.UseInputPointsOn()
        qc.Update()
        lite = vtk.vtkPolyData()
        lite.ShallowCopy(qc.GetOutput())
        m = vtk.vtkPolyDataMapper()
        m.SetInputData(lite)
        m.ScalarVisibilityOff()
        a = vtk.vtkActor()
        a.SetMapper(m)
        a.SetProperty(full.GetProperty())
        a.SetBackfaceProperty(full.GetBackfaceProperty())
        a.PickableOff()
        a.SetVisibility(False)
        a.SetUseBounds(False)
        self.renderer.AddActor(a)
        self._lod[obj.id] = (key, a, lite.GetNumberOfCells())

    def _lod_drop(self, obj_id: int):
        old = self._lod.pop(obj_id, None)
        if old is not None:
            self.renderer.RemoveActor(old[1])

    def _lod_begin(self):
        if self._lod_active or not self._lod:
            return
        self._lod_active = True
        self._lod_swapped = []
        for oid, (_k, lite, _n) in self._lod.items():
            full = self.obj_actors.get(oid)
            if full is None or not full.GetVisibility():
                continue
            lite.SetUserMatrix(full.GetUserMatrix())
            lite.GetMapper().RemoveAllClippingPlanes()
            planes = full.GetMapper().GetClippingPlanes()
            if planes is not None:
                for i in range(planes.GetNumberOfItems()):
                    lite.GetMapper().AddClippingPlane(planes.GetItem(i))
            full.SetVisibility(False)
            lite.SetVisibility(True)
            self._lod_swapped.append((full, lite))

    def _lod_end(self):
        if not self._lod_active:
            return
        self._lod_active = False
        for full, lite in getattr(self, "_lod_swapped", []):
            lite.SetVisibility(False)
            full.SetVisibility(True)
        self._lod_swapped = []
        self.render()

    def _lod_wheel(self):
        from PySide6.QtCore import QTimer
        if not self._lod:
            return
        self._lod_begin()
        if not hasattr(self, "_lod_timer"):
            self._lod_timer = QTimer(self)
            self._lod_timer.setSingleShot(True)
            self._lod_timer.setInterval(350)
            self._lod_timer.timeout.connect(self._lod_end)
        self._lod_timer.start()

    # ------------------------------------------------------------ grille au sol, plateau
    def set_grid(self, on: bool):
        self.grid_on = bool(on)
        self._grid_key = None
        self._update_grid()
        self.render()

    def _grid_spacing(self) -> tuple[float, np.ndarray]:
        cam = self.renderer.GetActiveCamera()
        f = np.array(cam.GetFocalPoint())
        if cam.GetParallelProjection():
            h = 2 * cam.GetParallelScale()
        else:
            h = 2 * np.linalg.norm(np.array(cam.GetPosition()) - f) * np.tan(np.radians(cam.GetViewAngle() / 2))
        h = max(h, 1e-3)
        return float(10 ** np.floor(np.log10(h / 6))), f

    def _update_grid(self, *_):
        """Grille sur Z = 0 dont le pas suit le zoom (1, 10, 100 mm…), un trait plus marqué tous les 10."""
        if not self.grid_on:
            if self._grid_actors:
                for a in self._grid_actors:
                    self.renderer.RemoveActor(a)
                self._grid_actors = []
            return
        s, f = self._grid_spacing()
        big = 10 * s
        cx, cy = np.round(f[0] / big) * big, np.round(f[1] / big) * big
        key = (s, cx, cy)
        if key == self._grid_key and self._grid_actors:
            return
        self._grid_key = key
        for a in self._grid_actors:
            self.renderer.RemoveActor(a)
        self._grid_actors = []
        half = 6 * big
        ticks = np.arange(-half, half + s / 2, s)
        minor, major = [], []
        for t in ticks:
            k = int(round(t / s))
            (major if k % 10 == 0 else minor).append(t)
        light = QColor(self.bg_color).lightnessF() > 0.55

        def lines(vals, color, opacity, width):
            pts, conn = [], []
            for t in vals:
                for a, b in (((cx + t, cy - half), (cx + t, cy + half)), ((cx - half, cy + t), (cx + half, cy + t))):
                    conn.append([2, len(pts), len(pts) + 1])
                    pts += [(a[0], a[1], 0.0), (b[0], b[1], 0.0)]
            if not pts:
                return
            poly = pv.PolyData(np.array(pts, float), lines=np.array(conn).ravel())
            act = vtk.vtkActor()
            m = vtk.vtkPolyDataMapper()
            m.SetInputData(poly)
            m.SetResolveCoincidentTopologyToPolygonOffset()
            act.SetMapper(m)
            pr = act.GetProperty()
            pr.SetColor(*QColor(color).getRgbF()[:3])
            pr.SetOpacity(opacity)
            pr.SetLineWidth(width)
            pr.LightingOff()
            act.PickableOff()
            act.SetUseBounds(False)        # « tout voir » ne tient pas compte de la grille
            self.renderer.AddActor(act)
            self._grid_actors.append(act)

        base = "#000000" if light else "#FFFFFF"
        lines(minor, base, 0.13, 1)
        lines(major, base, 0.30, 1.5)
        # axes X (rouge) et Y (vert) passant par l'origine
        for p0, p1, col in (((cx - half, 0), (cx + half, 0), "#E05555"), ((0, cy - half), (0, cy + half), "#4FBF6A")):
            if (p0[1] == 0 and abs(cy) <= half) or (p0[0] == 0 and abs(cx) <= half):
                poly = pv.Line((p0[0], p0[1], 0), (p1[0], p1[1], 0))
                act = vtk.vtkActor()
                m = vtk.vtkPolyDataMapper()
                m.SetInputData(poly)
                act.SetMapper(m)
                act.GetProperty().SetColor(*QColor(col).getRgbF()[:3])
                act.GetProperty().SetLineWidth(2)
                act.GetProperty().SetOpacity(0.7)
                act.GetProperty().LightingOff()
                act.PickableOff()
                act.SetUseBounds(False)
                self.renderer.AddActor(act)
                self._grid_actors.append(act)

    @contextmanager
    def decorations_hidden(self):
        """Captures (rapport) : sans cube de vue, grille ni plateau."""
        cube, grid, bed = self.viewcube.visible, self.grid_on, self.bed
        self.viewcube.visible = False
        self.grid_on = False
        self._update_grid()
        for a in self._bed_actors:
            a.SetVisibility(False)
        try:
            yield
        finally:
            self.viewcube.visible = cube
            self.grid_on = grid
            self._grid_key = None
            for a in self._bed_actors:
                a.SetVisibility(True)

    def set_bed(self, size):
        """Plateau d'imprimante (x, y, z en mm) centré sur l'origine, ou None pour le masquer."""
        for a in self._bed_actors:
            self.renderer.RemoveActor(a)
        self._bed_actors = []
        self.bed = tuple(map(float, size)) if size else None
        if self.bed is not None:
            bx, by, bz = self.bed
            plate = pv.Plane(center=(0, 0, -0.05), direction=(0, 0, 1), i_size=bx, j_size=by)
            box = pv.Box(bounds=(-bx / 2, bx / 2, -by / 2, by / 2, 0, bz))
            for data, color, op, style in ((plate, "#7768D0", 0.18, "surface"),
                                           (box.extract_all_edges(), "#9d93e6", 0.55, "wireframe")):
                act = vtk.vtkActor()
                m = vtk.vtkPolyDataMapper()
                m.SetInputData(data)
                act.SetMapper(m)
                pr = act.GetProperty()
                pr.SetColor(*QColor(color).getRgbF()[:3])
                pr.SetOpacity(op)
                pr.LightingOff()
                if style == "wireframe":
                    pr.SetLineWidth(1.5)
                act.PickableOff()
                act.SetUseBounds(False)
                self.renderer.AddActor(act)
                self._bed_actors.append(act)
        self.render()

    # ------------------------------------------------------------ coupe
    def scene_bounds(self) -> tuple[np.ndarray, np.ndarray]:
        los, his = [], []
        for obj in self.doc.objects:
            if obj.visible and obj.mesh.n_faces:
                lo, hi = obj.world_mesh().bounds()
                los.append(lo)
                his.append(hi)
        if not los:
            return np.zeros(3), np.ones(3)
        return np.min(los, axis=0), np.max(his, axis=0)

    def set_section(self, enabled: bool, axis: int | None = None, ratio: float | None = None,
                    flip: bool | None = None):
        self.section_enabled = enabled
        if axis is not None:
            self.section_axis = axis
        if ratio is not None:
            self.section_ratio = ratio
        if flip is not None:
            self.section_flip = flip
        self.update_section()
        self.render()

    def section_position(self) -> float:
        lo, hi = self.scene_bounds()
        a = self.section_axis
        return float(lo[a] + (hi[a] - lo[a]) * self.section_ratio)

    def _section_manifold(self, obj, axis):
        from ..core import analysis as an
        key = (id(obj.mesh), obj.matrix().tobytes(), axis)
        hit = self._mf_cache.get(obj.id)
        if hit is None or hit[0] != key:
            try:
                mf = an.to_axis_z(obj.world_mesh().to_manifold(), axis)
            except ValueError:
                mf = None
            hit = (key, mf)
            self._mf_cache[obj.id] = hit
        return hit[1]

    def _update_section_contours(self):
        from ..core import analysis as an
        self.clear_overlay("section")
        if not self.section_enabled:
            self.sectionInfo.emit("")
            return
        pos = self.section_position()
        lines, info = [], []
        for obj in self.doc.objects:
            if not obj.visible or obj.id not in self.obj_actors:
                continue
            mf = self._section_manifold(obj, self.section_axis)
            if mf is None:
                info.append(f"{obj.name} : non fermé")
                continue
            r = an.section(mf, self.section_axis, pos)
            if r["area"] > 0:
                info.append(f"{obj.name} : {r['area']:.1f} mm²")
                lines += r["contours"]
        if lines:
            pts = np.vstack([np.vstack([c, c[:1]]) for c in lines])
            cells, k = [], 0
            for c in lines:
                n = len(c) + 1
                cells += [n] + list(range(k, k + n))
                k += n
            poly = pv.PolyData(pts, lines=np.array(cells))
            self.set_overlay("section", [self._m_add(poly, line_width=4, color="#FFE14D")])
        self.sectionInfo.emit(" · ".join(info))

    # ------------------------------------------------------------ analyses
    def set_overlay(self, key: str, actors: list):
        self.clear_overlay(key, render=False)
        self._overlays[key] = actors
        self.render()

    def draw_sketches(self, sketches):
        """Esquisses de l'atelier CAO dans la vue 3D : tracés sur leur plan (construction en pointillé bleu)."""
        actors = []
        for sk in sketches:
            if not sk.visible:
                continue
            m = sk.model
            full, constr = [], []
            for e in m.ents:
                if e["type"] == "point":
                    continue
                for pl in m.polylines(e):
                    (constr if e["construction"] else full).append(sk.plane.to_world(pl))
            for group, color, width in ((full, "#FFD84A", 3), (constr, "#5AA9FF", 1)):
                if not group:
                    continue
                pts, lines, k = [], [], 0
                for pl in group:
                    pts.append(pl)
                    lines.append(np.concatenate([[len(pl)], np.arange(k, k + len(pl))]))
                    k += len(pl)
                poly = pv.PolyData(np.vstack(pts))
                poly.lines = np.concatenate(lines)
                actors.append(self._m_add(poly, color=color, line_width=width))
            # cadre du plan (repère)
            if m.ents:
                lo, hi = m.bounds()
            else:
                lo, hi = np.array([-10.0, -10]), np.array([10.0, 10])
            pad = 0.1 * max(hi - lo) + 2
            lo, hi = lo - pad, hi + pad
            frame = sk.plane.to_world(np.array([lo, (hi[0], lo[1]), hi, (lo[0], hi[1]), lo]))
            actors.append(self._m_add(pv.lines_from_points(frame), color="#8a7fd6", line_width=1, opacity=0.6))
            o = sk.plane.origin
            axes = pv.PolyData(np.array([o, o + sk.plane.u * pad * 0.8, o, o + sk.plane.v * pad * 0.8]))
            axes.lines = np.array([2, 0, 1, 2, 2, 3])
            actors.append(self._m_add(axes, color="#c86a6a", line_width=2))
        self.set_overlay("sketches", actors)

    def draw_planes(self, items):
        """Plans de construction : [(nom, Plane, demi-taille)] -> carrés translucides violets + nom."""
        actors = []
        for name, pl, half in items:
            o, u, v = pl.origin, pl.u / np.linalg.norm(pl.u), pl.v / np.linalg.norm(pl.v)
            c = [o - half * u - half * v, o + half * u - half * v, o + half * u + half * v, o - half * u + half * v]
            quad = pv.PolyData(np.array(c), faces=np.array([4, 0, 1, 2, 3]))
            actors.append(self._m_add(quad, color="#8a7fd6", opacity=0.12))
            actors.append(self._m_add(pv.lines_from_points(np.array(c + [c[0]])), color="#a99bff", line_width=1.5,
                                      opacity=0.9))
            try:
                lab = self.add_point_labels([c[3]], [name], font_size=11, text_color="#cfc6ff", shape=None,
                                            show_points=False, always_visible=True, name=f"plane_label_{id(pl)}",
                                            reset_camera=False)
                actors.append(lab)
            except Exception:  # noqa: BLE001
                pass
        self.set_overlay("cad_planes", actors)

    def draw_lines(self, key: str, polylines, color="#ffb020", width=4):
        """Polylignes 3D en surimpression (arêtes choisies…)."""
        if not polylines:
            self.clear_overlay(key)
            return
        pts, lines, k = [], [], 0
        for pl in polylines:
            pl = np.asarray(pl, float)
            pts.append(pl)
            lines.append(np.concatenate([[len(pl)], np.arange(k, k + len(pl))]))
            k += len(pl)
        poly = pv.PolyData(np.vstack(pts))
        poly.lines = np.concatenate(lines)
        self.set_overlay(key, [self._m_add(poly, color=color, line_width=width)])

    def clear_overlay(self, key: str | None = None, render: bool = True):
        for k in ([key] if key else list(self._overlays)):
            for a in self._overlays.pop(k, []):
                self.remove_actor(a, render=False)
        if render:
            self.render()

    def show_distance_map(self, obj, values: np.ndarray, limit: float):
        self._analysis[obj.id] = (np.asarray(values, float), float(limit))
        self._apply_selection(obj)

    def show_thickness_map(self, obj, thickness: np.ndarray, t_min: float, t_max: float):
        """Couleur par triangle : rouge sous l'épaisseur mini, puis jaune → vert → bleu ; gris = rien en face."""
        lut = self._thickness_lut(t_min, t_max)
        self._analysis[obj.id] = ("thk", np.asarray(thickness, float), lut, (0.0, float(t_max)))
        self._apply_selection(obj)
        self._legend(lut, "Épaisseur (mm)")

    def show_compare_map(self, obj, d_face: np.ndarray, tol: float, lim: float):
        """Écarts à une référence : vert dans ±tolérance, jaune → rouge en trop, cyan → bleu manque."""
        from ..core.compare import colour
        lut = vtk.vtkLookupTable()
        n = 256
        lut.SetNumberOfTableValues(n)
        lut.SetTableRange(-lim, lim)
        for i in range(n):
            lut.SetTableValue(i, *colour(-lim + 2 * lim * (i + 0.5) / n, tol, lim), 1.0)
        lut.SetBelowRangeColor(*colour(-lim, tol, lim), 1.0)
        lut.SetAboveRangeColor(*colour(lim, tol, lim), 1.0)
        lut.UseBelowRangeColorOn()
        lut.UseAboveRangeColorOn()
        lut.Build()
        self._analysis[obj.id] = ("thk", np.clip(np.asarray(d_face, float), -lim, lim), lut, (-lim, lim))
        self._apply_selection(obj)
        self._legend(lut, "Écart (mm)")

    def show_category_map(self, obj, codes: np.ndarray, colors, names, title: str):
        """Couleur par triangle selon une catégorie (codes 0..n-1, -1 = aucune → gris), avec légende."""
        n = len(colors)
        lut = vtk.vtkLookupTable()
        lut.SetNumberOfTableValues(n)
        lut.SetTableRange(0, max(n - 1, 1))
        for i, c in enumerate(colors):
            lut.SetTableValue(i, *c, 1.0)
            lut.SetAnnotation(vtk.vtkVariant(i), names[i])
        lut.SetNanColor(0.55, 0.55, 0.58, 1.0)
        lut.IndexedLookupOn()
        lut.Build()
        vals = np.where(np.asarray(codes) < 0, np.nan, np.asarray(codes, float))
        self._analysis[obj.id] = ("cat", vals, lut, (0.0, float(max(n - 1, 1))))
        self._apply_selection(obj)
        self._legend(lut, title)

    def _legend(self, lut, title: str):
        bar = vtk.vtkScalarBarActor()
        bar.SetLookupTable(lut)
        bar.SetTitle(title)
        bar.SetNumberOfLabels(5)
        bar.SetLabelFormat("%.2f")
        bar.SetMaximumWidthInPixels(90)
        bar.SetMaximumHeightInPixels(320)
        bar.GetPositionCoordinate().SetValue(0.90, 0.10)
        bar.SetWidth(0.08)
        bar.SetHeight(0.6)
        for tp in (bar.GetTitleTextProperty(), bar.GetLabelTextProperty()):
            tp.SetColor(1, 1, 1)
            tp.SetFontSize(13)
            tp.ShadowOff()
            tp.BoldOff()
            tp.ItalicOff()
        bar.UnconstrainedFontSizeOn()
        self.clear_overlay("legend", render=False)
        self.renderer.AddViewProp(bar)
        self.set_overlay("legend", [bar])

    @staticmethod
    def _thickness_lut(t_min: float, t_max: float):
        lut = vtk.vtkLookupTable()
        n = 256
        lut.SetNumberOfTableValues(n)
        lut.SetTableRange(0.0, t_max)
        k = int(round(n * min(max(t_min / max(t_max, 1e-12), 0), 1)))
        red, orange = np.array([0.85, 0.10, 0.10]), np.array([1.0, 0.55, 0.15])
        stops = [(0.0, np.array([1.0, 0.92, 0.25])), (0.35, np.array([0.30, 0.80, 0.35])),
                 (1.0, np.array([0.20, 0.45, 0.95]))]
        for i in range(n):
            if i < k:
                c = red + (orange - red) * (i / max(k - 1, 1))
            else:
                u = (i - k) / max(n - k - 1, 1)
                for (u0, c0), (u1, c1) in zip(stops, stops[1:]):
                    if u <= u1:
                        c = c0 + (c1 - c0) * ((u - u0) / (u1 - u0))
                        break
            lut.SetTableValue(i, *c, 1.0)
        lut.SetNanColor(0.55, 0.55, 0.58, 1.0)
        lut.SetBelowRangeColor(*red, 1.0)
        lut.SetAboveRangeColor(0.20, 0.45, 0.95, 1.0)
        lut.UseAboveRangeColorOn()
        lut.Build()
        return lut

    def clear_analysis(self):
        ids = list(self._analysis)
        self._analysis.clear()
        for oid in ids:
            obj = self.doc.get(oid)
            if obj is not None:
                self._apply_selection(obj)
        self.clear_overlay()

    def update_section(self):
        normal = np.zeros(3)
        normal[self.section_axis] = 1.0 if self.section_flip else -1.0
        origin = np.zeros(3)
        origin[self.section_axis] = self.section_position()
        self.section_plane.SetNormal(*normal)
        self.section_plane.SetOrigin(*origin)
        for actor in self.obj_actors.values():
            self._apply_section_to(actor)
        self._update_section_contours()

    def _apply_section_to(self, actor):
        mapper = actor.GetMapper()
        mapper.RemoveAllClippingPlanes()
        if self.section_enabled:
            # VTK exprime les plans de coupe en coordonnées monde (user_matrix pris en compte)
            mapper.AddClippingPlane(self.section_plane)

    # ------------------------------------------------------------ sélection
    def _on_press(self, *_):
        self._press_pos = self.iren.get_event_position()

    def _on_release(self, *_):
        if self._press_pos is None or self.tool != "nav":
            self._press_pos = None
            return
        x, y = self.iren.get_event_position()
        px, py = self._press_pos
        self._press_pos = None
        if abs(x - px) + abs(y - py) > 3:
            return  # c'était une rotation de caméra
        picker = vtk.vtkCellPicker()
        picker.SetTolerance(0.0005)
        picker.Pick(x, y, 0, self.renderer)
        hit = picker.GetActor()
        for obj_id, actor in self.obj_actors.items():
            if hit is not None and actor.GetAddressAsString("vtkActor") == hit.GetAddressAsString("vtkActor"):
                obj = self.doc.get(obj_id)
                # face cliquée : référence possible pour une esquisse (plan tangent)
                self.last_pick = dict(obj=obj, cell=picker.GetCellId(), point=np.array(picker.GetPickPosition()),
                                      normal=np.array(picker.GetPickNormal()))
                self.objectPicked.emit(obj)
                self.facePicked.emit(self.last_pick)
                self.highlight_face(obj, picker.GetCellId())
                return
        self.last_pick = None
        self.highlight_face(None)
        self.facePicked.emit(None)

    # ------------------------------------------------------------ affichage de la sélection
    def _apply_selection(self, obj: SceneObject):
        actor = self.obj_actors.get(obj.id)
        if actor is None:
            return
        mapper = actor.GetMapper()
        poly = mapper.GetInput()
        amap = self._analysis.get(obj.id)
        if amap is not None and isinstance(amap[0], str) and len(amap[1]) == poly.GetNumberOfCells():
            _, vals, lut, rng = amap
            poly.cell_data["atlas_thk"] = vals
            mapper.SetLookupTable(lut)
            mapper.SetScalarRange(*rng)
            mapper.SetScalarModeToUseCellFieldData()
            mapper.SelectColorArray("atlas_thk")
            mapper.SetColorModeToMapScalars()
            mapper.ScalarVisibilityOn()
            poly.Modified()
            self.render()
            return
        if amap is not None and not isinstance(amap[0], str) and len(amap[0]) == poly.GetNumberOfPoints():
            poly.point_data["atlas_dist"] = amap[0]
            lut = pv.LookupTable(cmap="coolwarm_r")
            lut.scalar_range = (-amap[1], amap[1])
            mapper.SetLookupTable(lut)
            mapper.SetScalarRange(-amap[1], amap[1])
            mapper.SetScalarModeToUsePointFieldData()
            mapper.SelectColorArray("atlas_dist")
            mapper.SetColorModeToMapScalars()
            mapper.ScalarVisibilityOn()
            poly.Modified()
            self.render()
            return
        n_cells = poly.GetNumberOfCells()
        has_sel = obj.selection is not None and len(obj.selection) == n_cells
        has_mask = (obj.mask is not None and len(obj.mask) == obj.mesh.n_vertices and obj.mask.any()
                    and obj.mesh.n_faces == n_cells)
        if not has_sel and not has_mask:
            mapper.ScalarVisibilityOff()
        else:
            vals = obj.selection.astype(np.uint8) if has_sel else np.zeros(n_cells, np.uint8)
            if has_mask:                              # faces masquées (sculpture) en gris
                vals[obj.mask[obj.mesh.faces].any(axis=1)] = 2
            poly.cell_data["atlas_sel"] = vals
            lut = vtk.vtkLookupTable()
            lut.SetNumberOfTableValues(3)
            c, h, g = QColor(obj.color), QColor(SELECTION_COLOR), QColor(MASK_COLOR)
            lut.SetTableValue(0, c.redF(), c.greenF(), c.blueF(), 1.0)
            lut.SetTableValue(1, h.redF(), h.greenF(), h.blueF(), 1.0)
            lut.SetTableValue(2, g.redF(), g.greenF(), g.blueF(), 1.0)
            lut.Build()
            mapper.SetLookupTable(lut)
            mapper.SetScalarRange(0, 2)
            mapper.SetScalarModeToUseCellFieldData()
            mapper.SelectColorArray("atlas_sel")
            mapper.SetColorModeToMapScalars()
            mapper.ScalarVisibilityOn()
            poly.Modified()
        self.render()

    def _on_active_changed(self, _obj):
        self._refresh_highlight()
        if self.tool == "edit":
            self.grab_cancel()
            self._draw_edit()

    # ------------------------------------------------------------ outils de sélection
    # ------------------------------------------------------------ souris
    # Clic gauche : UNIQUEMENT sélection (objet, faces, points…). La caméra se pilote avec les autres boutons,
    # selon `mouse_map` (réglable dans Affichage > Contrôles de la souris).
    # Correspondance boutons -> caméra : voir mouse_map.py (réglable dans Affichage > Contrôles de la souris).
    _CAM_START = {"rotate": "StartRotate", "pan": "StartPan", "zoom": "StartDolly"}
    _CAM_END = {"rotate": "EndRotate", "pan": "EndPan", "zoom": "EndDolly"}

    def set_mouse_map(self, m: dict | None = None):
        from . import mouse_map as MM
        self.mouse_map = MM.normalized(m if m is not None else getattr(self, "mouse_map", None))

    def _cam_action(self) -> str | None:
        from . import mouse_map as MM
        it = self.iren.interactor
        g = MM.gesture_key(getattr(self, "_cam_buttons", set()), bool(it.GetShiftKey()),
                           bool(it.GetControlKey()), bool(it.GetAltKey()))
        return MM.action_for(self.mouse_map, g)

    def _cam_switch(self, style, act):
        cur = getattr(self, "_cam_state", None)
        if cur == act:
            return
        if cur:
            getattr(style, self._CAM_END[cur])()
        self._cam_state = act
        if act:
            getattr(style, self._CAM_START[act])()

    def _cam_press(self, style, button):
        x, y = self.iren.get_event_position()
        style.FindPokedRenderer(x, y)
        if not hasattr(self, "_cam_buttons"):
            self._cam_buttons = set()
        self._cam_buttons.add(button)
        act = self._cam_action()
        if act:
            self._lod_begin()
        self._cam_switch(style, act)

    def _cam_sync(self, *_):
        """Boutons réellement enfoncés (Qt) : un relâchement perdu (molette + clic droit relâchés ensemble, menu,
        autre fenêtre…) ne laisse plus la vue accrochée à la souris."""
        held = getattr(self, "_cam_buttons", None)
        if not held:
            return
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtWidgets import QApplication
        b = QApplication.mouseButtons()
        real = set()
        if b & _Qt.MiddleButton:
            real.add("middle")
        if b & _Qt.RightButton:
            real.add("right")
        if held <= real:
            return
        held &= real
        style = self.iren.interactor.GetInteractorStyle()
        if style is not None:
            self._cam_switch(style, self._cam_action() if held else None)
        if not held:
            self._lod_end()

    def _cam_release(self, style, ev=None):
        button = "middle" if ev == "MiddleButtonReleaseEvent" else "right"
        getattr(self, "_cam_buttons", set()).discard(button)
        # un bouton relâché au milieu d'une combinaison : le bouton encore enfoncé reprend son rôle
        self._cam_switch(style, self._cam_action() if self._cam_buttons else None)
        if not self._cam_buttons:
            self._lod_end()

    def _wheel(self, style, ev):
        """Zoom molette : sens, vitesse et centre (curseur ou centre de la vue) réglables."""
        m = self.mouse_map
        fwd = (ev == "MouseWheelForwardEvent") != bool(m["wheel_invert"])
        f = 1.0 + 0.15 * float(m["wheel_speed"])
        f = f if fwd else 1.0 / f
        self._lod_wheel()
        x, y = self.iren.get_event_position()
        style.FindPokedRenderer(x, y)
        ren = self.renderer
        cam = ren.GetActiveCamera()
        target = None
        if m["wheel_to_cursor"]:
            fp = np.array(cam.GetFocalPoint())
            ren.SetWorldPoint(*fp, 1.0)
            ren.WorldToDisplay()
            zd = ren.GetDisplayPoint()[2]
            ren.SetDisplayPoint(x, y, zd)
            ren.DisplayToWorld()
            w = np.array(ren.GetWorldPoint())
            if abs(w[3]) > 1e-12:
                target = w[:3] / w[3]
        surf = self._surface_under(x, y) if not cam.GetParallelProjection() else None
        if surf is not None:
            # perspective : on avance vers le point de la pièce sous le curseur (il reste sous le curseur) ; la
            # distance à la surface diminue à chaque cran sans plancher -> on peut zoomer aussi près qu'on veut
            pos = np.array(cam.GetPosition())
            dop = np.array(cam.GetDirectionOfProjection())
            new_pos = pos + (surf - pos) * (1 - 1 / f)
            depth = max(float((surf - new_pos) @ dop), 1e-6)
            cam.SetPosition(*new_pos)
            cam.SetFocalPoint(*(new_pos + dop * depth))     # pivot de rotation à la profondeur de la pièce
            ren.ResetCameraClippingRange()
            self.render()
            return
        if cam.GetParallelProjection():
            cam.SetParallelScale(cam.GetParallelScale() / f)
        else:
            cam.Dolly(f)
        if target is not None:          # le point sous le curseur reste sous le curseur
            d = (target - np.array(cam.GetFocalPoint())) * (1 - 1 / f)
            cam.SetFocalPoint(*(np.array(cam.GetFocalPoint()) + d))
            cam.SetPosition(*(np.array(cam.GetPosition()) + d))
        ren.ResetCameraClippingRange()
        self.render()

    def _surface_under(self, x, y):
        """Point 3D de la pièce sous le pixel (x, y) (lancer de rayon, localisateur mis en cache) ; None sur le fond.
        Le tampon de profondeur ne convient pas : avec la transparence multi-passes il ne donne pas la surface."""
        picker = vtk.vtkCellPicker()
        picker.SetTolerance(0.0)
        picker.PickFromListOn()
        cache = self.__dict__.setdefault("_zoom_locators", {})
        alive = set()
        for oid, actor in self.obj_actors.items():
            obj = self.doc.get(oid)
            if obj is None or not obj.visible or not actor.GetVisibility():
                continue
            ds = actor.GetMapper().GetInput()
            if ds is None or ds.GetNumberOfCells() == 0:
                continue
            key = ds.GetAddressAsString("vtkPolyData")
            alive.add(key)
            hit = cache.get(key)
            if hit is None or hit[1] != ds.GetMTime():
                loc = vtk.vtkStaticCellLocator()
                loc.SetDataSet(ds)
                loc.BuildLocator()
                hit = cache[key] = (loc, ds.GetMTime())
            picker.AddPickList(actor)
            picker.AddLocator(hit[0])
        for k in [k for k in cache if k not in alive]:
            del cache[k]
        if not alive or not picker.Pick(float(x), float(y), 0.0, self.renderer):
            return None
        return np.array(picker.GetPickPosition())

    def _align_press(self, style, _ev):
        obj, cell, point = self._pick_any()
        self.alignPicked.emit(obj, cell, point)

    def _nav_press(self, style, _ev):
        pass                                     # le clic (sans glisser) est traité au relâchement : sélection

    def _nav_move(self, style, _ev):
        style.OnMouseMove()

    def _right_press(self, style, _ev):
        if self.tool == "edit" and self._grab is not None:
            self.grab_cancel()
            return
        self._cam_press(style, "right")

    def set_tool(self, tool: str):
        """Change l'outil du clic gauche. Les autres boutons pilotent toujours la caméra."""
        style = self.iren.interactor.GetInteractorStyle()
        for st, tag in self._style_tags:
            st.RemoveObserver(tag)
        self._style_tags.clear()
        if self.tool == "edit" and tool != "edit":
            self._edit_leave()
        self.tool = tool
        if tool != "nav":
            self.highlight_face(None)
        for o in self.doc.objects:
            self._apply_display(o)
        self._show_brush(None)
        if tool != "measure":
            self.clear_measure()
        if style is None:
            return
        if tool == "edit":
            left = [(self._edit_press, self._edit_release, self._edit_move)]
        elif tool == "align":
            left = [(self._align_press, lambda *a: None, self._nav_move)]
        elif tool == "pick":
            left = [(lambda st, e: self.pointPicked.emit(*self._pick_any()), lambda *a: None, self._nav_move)]
        elif tool in ("move", "rotate"):
            left = [(self._xf_press, self._xf_release, self._xf_move)]
        elif tool == "nav":
            left = [(self._nav_press, lambda *a: None, self._nav_move)]
        else:
            press = {"curve": self._curve_press, "measure": self._measure_press}.get(tool, self._sel_press)
            left = [(press, self._sel_release, self._sel_move)]
        lp, lr, mv = left[0]
        evs = ["LeftButtonPressEvent", "LeftButtonReleaseEvent", "MouseMoveEvent", "RightButtonPressEvent",
               "RightButtonReleaseEvent", "MiddleButtonPressEvent", "MiddleButtonReleaseEvent",
               "MouseWheelForwardEvent", "MouseWheelBackwardEvent"]
        for ev in evs:                       # y compris ceux de pyvista (qui font tourner au clic gauche)
            style.RemoveObservers(ev)
        for ev, fn in [("LeftButtonPressEvent", lp), ("LeftButtonReleaseEvent", lr), ("MouseMoveEvent", mv),
                       ("RightButtonPressEvent", self._right_press),
                       ("RightButtonReleaseEvent", self._cam_release),
                       ("MiddleButtonPressEvent", lambda st, e: self._cam_press(st, "middle")),
                       ("MiddleButtonReleaseEvent", self._cam_release),
                       ("MouseWheelForwardEvent", self._wheel), ("MouseWheelBackwardEvent", self._wheel)]:
            self._style_tags.append((style, style.AddObserver(ev, fn)))
        if tool == "edit":
            self._edit_enter()

    def _pick(self):
        """(objet actif touché ?, id de face, point monde) sous la souris."""
        obj = self.doc.active
        if obj is None or obj.id not in self.obj_actors:
            return None, -1, None
        x, y = self.iren.get_event_position()
        picker = vtk.vtkCellPicker()
        picker.SetTolerance(0.0005)
        picker.PickFromListOn()
        picker.AddPickList(self.obj_actors[obj.id])
        if not picker.Pick(x, y, 0, self.renderer):
            return obj, -1, None
        return obj, picker.GetCellId(), np.array(picker.GetPickPosition())

    def _begin_stroke(self, obj: SceneObject):
        wm = obj.world_mesh()
        cen = sel.face_centroids(wm)
        self._stroke = dict(obj=obj, mesh=wm, normals=sel.face_normals(wm), centroids=cen,
                            reach=sel.face_reach(wm, cen),
                            mask=obj.selection.copy() if obj.selection is not None else np.zeros(obj.mesh.n_faces, bool),
                            remove=bool(self.iren.interactor.GetControlKey()))

    def _sel_press(self, style, _ev):
        obj, cell, point = self._pick()
        if obj is None or cell < 0:
            return
        if self.tool == "brush" and self.brush_type == "Masque":
            self._mask_begin(obj, point)
            return
        if self.tool == "brush" and self.brush_type != "Sélection":
            self._sculpt_begin(obj, point)
            return
        self._begin_stroke(obj)
        st = self._stroke
        if self.tool == "region":
            region = sel.smooth_region(st["mesh"], st["normals"], cell, self.region_angle)
            self._commit(region)
            self._stroke = None
        else:
            self._painting = True
            self._paint(point)

    def _sel_move(self, style, _ev):
        if style.GetState() != 0:  # rotation / zoom en cours
            style.OnMouseMove()
            return
        if self.tool == "measure":
            style.OnMouseMove()
            return
        if self.tool == "curve":
            if self._drag is not None:
                self._curve_drag()
            else:
                style.OnMouseMove()
            return
        if self.tool == "brush":
            _obj, cell, point = self._pick()
            self._show_brush(point if cell >= 0 else None)
            if getattr(self, "_masking", None) is not None and cell >= 0:
                self._mask_dab(point)
            elif self._sculpt is not None and cell >= 0:
                self._sculpt_dab(point)
            elif self._painting and cell >= 0:
                self._paint(point)
        style.OnMouseMove()

    def _sel_release(self, style, _ev):
        if getattr(self, "_masking", None) is not None:
            self._masking = None
            self.doc.set_modified(True)
        if self._sculpt is not None:
            self._sculpt_end()
        self._painting = False
        self._stroke = None
        self._drag = None

    # ------------------------------------------------------------ sculpture
    def _sym(self, obj):
        """(axe, centre du plan) de la symétrie du pinceau, ou None."""
        if self.sculpt_sym not in ("X", "Y", "Z"):
            return None
        k = "XYZ".index(self.sculpt_sym)
        if self.sculpt_sym_center == "Origine":
            return k, 0.0
        lo, hi = obj.world_mesh().bounds()
        return k, float((lo[k] + hi[k]) / 2)

    def _mask_begin(self, obj, point):
        wm = obj.world_mesh()
        if obj.mask is None or len(obj.mask) != wm.n_vertices:
            obj.mask = np.zeros(wm.n_vertices, bool)
        vn = np.zeros_like(wm.vertices)
        fn = sel.face_normals(wm)
        for k in range(3):
            np.add.at(vn, wm.faces[:, k], fn)
        vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-30)
        self._masking = dict(obj=obj, v=wm.vertices, n=vn, erase=bool(self.iren.interactor.GetControlKey()),
                             sym=self._sym(obj))
        self._mask_dab(point)

    def _mask_dab(self, point):
        from ..core.sculpt import mask_at, mirror
        mk = self._masking
        obj = mk["obj"]
        view = np.array(self.camera.GetDirectionOfProjection())
        hits = [mask_at(mk["v"], mk["n"], point, self.brush_radius, view)]
        if mk["sym"] is not None:
            ax, c = mk["sym"]
            hits.append(mask_at(mk["v"], mk["n"], mirror(point, ax, c), self.brush_radius, mirror(view, ax, None)))
        for h in hits:
            obj.mask[h] = not mk["erase"]
        self._apply_selection(obj)

    def _sculpt_begin(self, obj, point):
        from ..core.sculpt import SculptStroke
        wm = obj.world_mesh()
        actor = self.obj_actors[obj.id]
        self._sculpt = dict(obj=obj, stroke=SculptStroke(wm.vertices, wm.faces, obj.mask), actor=actor, last=None,
                            invert=bool(self.iren.interactor.GetControlKey()), sym=self._sym(obj))
        actor.user_matrix = np.eye(4)        # pendant le trait, l'acteur affiche directement le monde
        self._sculpt_dab(point)

    def _sculpt_dab(self, point):
        sc = self._sculpt
        last = sc["last"]
        spacing = self.brush_radius * 0.2
        pts = [point]
        if last is not None:                 # touches régulièrement espacées le long du geste
            dist = np.linalg.norm(point - last)
            if dist < spacing:
                return
            k = int(dist // spacing)
            pts = [last + (point - last) * (i / k) for i in range(1, k + 1)]
        view = np.array(self.camera.GetDirectionOfProjection())
        from ..core.sculpt import mirror
        for p in pts:
            sc["stroke"].dab(p, self.brush_radius, self.brush_strength, self.brush_type, self.brush_falloff,
                             sc["invert"], view)
            if sc["sym"] is not None:            # touche reflétée de l'autre côté du plan de symétrie
                ax, c = sc["sym"]
                sc["stroke"].dab(mirror(p, ax, c), self.brush_radius, self.brush_strength, self.brush_type,
                                 self.brush_falloff, sc["invert"], mirror(view, ax, None))
        sc["last"] = pts[-1]
        poly = sc["actor"].GetMapper().GetInput()
        poly.points = sc["stroke"].v
        poly.Modified()
        self.render()

    def _sculpt_end(self):
        sc, self._sculpt = self._sculpt, None
        from ..core.mesh import Mesh
        st = sc["stroke"]
        self.sculptApplied.emit(sc["obj"], Mesh(st.v.copy(), st.f.copy()), f"Sculpture ({self.brush_type.lower()})")

    def _paint(self, point):
        st = self._stroke
        if st is None:
            return
        view = np.array(self.camera.GetDirectionOfProjection())
        hit = sel.brush(st["centroids"], st["normals"], point, self.brush_radius, view, st["mesh"], st["reach"])
        self._commit(hit)

    def _commit(self, hit: np.ndarray):
        st = self._stroke
        if st["remove"]:
            st["mask"] &= ~hit
        else:
            st["mask"] |= hit
        self.doc.set_selection(st["obj"], st["mask"].copy())

    def _show_brush(self, point):
        if point is None or self.tool != "brush":
            if self._brush_actor is not None:
                self._brush_actor.visibility = False
                self.render()
            return
        if self._brush_actor is None:
            self._brush_actor = self.add_mesh(pv.Sphere(radius=1.0, theta_resolution=24, phi_resolution=16),
                                              color=SELECTION_COLOR, opacity=0.25, pickable=False,
                                              reset_camera=False, name="atlas_brush")
        m = np.eye(4) * self.brush_radius
        m[3, 3] = 1
        m[:3, 3] = point
        self._brush_actor.user_matrix = m
        self._brush_actor.visibility = True
        self.render()

    # ------------------------------------------------------------ courbes : affichage
    def world_mesh_cached(self, obj: SceneObject):
        key = (id(obj.mesh), obj.matrix().tobytes())
        hit = self._world_cache.get(obj.id)
        if hit is None or hit[0] != key:
            hit = (key, obj.world_mesh())
            self._world_cache[obj.id] = hit
        return hit[1]

    def curve_data(self, obj: SceneObject, curve) -> "crv.CurveData | None":
        if len(curve.points) < 2:
            return None
        m = obj.matrix()
        ctrl = curve.points @ m[:3, :3].T + m[:3, 3]
        return crv.evaluate(ctrl, curve.closed, self.world_mesh_cached(obj))

    def _drop_curve_actors(self, obj_id: int):
        for a in self._curve_actors.pop(obj_id, []):
            self.remove_actor(a, render=False)
        self._world_cache.pop(obj_id, None)

    def _refresh_all_curves(self, *_):
        for o in list(self.doc.objects):
            self._refresh_curves(o, render=False)
        self.render()

    def _refresh_curves(self, obj: SceneObject, render: bool = True):
        self._drop_curve_actors(obj.id)
        if obj not in self.doc.objects or not obj.visible or not obj.curves or obj is not self.doc.active:
            if render:
                self.render()
            return
        actors = []
        wm = self.world_mesh_cached(obj)
        lift = crv.default_spacing(wm) * 0.3  # léger décalage au-dessus de la surface : pas de scintillement
        m = obj.matrix()
        for c in obj.curves:
            active = c is self.doc.active_curve
            ctrl = c.points @ m[:3, :3].T + m[:3, 3] if len(c.points) else c.points
            cd = crv.evaluate(ctrl, c.closed, wm) if len(c.points) >= 2 else None
            if cd is not None:
                pts = cd.points + cd.normals * lift
                if cd.closed:
                    pts = np.vstack([pts, pts[:1]])
                line = pv.lines_from_points(pts)
                actors.append(self.add_mesh(line, color=crv.CURVE_COLOR if active else "#C9B25A",
                                            line_width=5 if active else 3, render_lines_as_tubes=True,
                                            pickable=False, reset_camera=False, lighting=False))
            if len(ctrl) and active:
                proj, _, nrm = crv.projector_for(wm).project(ctrl)
                cp = pv.PolyData(proj + nrm * lift)
                actors.append(self.add_mesh(cp, color="#FFFFFF", point_size=13, render_points_as_spheres=True,
                                            pickable=False, reset_camera=False, lighting=False))
                ends = pv.PolyData((proj + nrm * lift)[[0]])
                actors.append(self.add_mesh(ends, color="#FF6A3D", point_size=15, render_points_as_spheres=True,
                                            pickable=False, reset_camera=False, lighting=False))
        for a in actors:
            a.GetMapper().RemoveAllClippingPlanes()
        self._curve_actors[obj.id] = actors
        if render:
            self.render()

    # ------------------------------------------------------------ courbes : édition
    def _to_display(self, p):
        r = self.renderer
        r.SetWorldPoint(p[0], p[1], p[2], 1.0)
        r.WorldToDisplay()
        return np.array(r.GetDisplayPoint()[:2])

    def _control_under_mouse(self, obj, curve, px: int = 12) -> int:
        if curve is None or not len(curve.points):
            return -1
        m = obj.matrix()
        ctrl = curve.points @ m[:3, :3].T + m[:3, 3]
        proj, _, _ = crv.projector_for(self.world_mesh_cached(obj)).project(ctrl)
        mouse = np.array(self.iren.get_event_position(), dtype=float)
        d = np.array([np.linalg.norm(self._to_display(p) - mouse) for p in proj])
        i = int(d.argmin())
        return i if d[i] <= px else -1

    def _to_local(self, obj, p):
        inv = np.linalg.inv(obj.matrix())
        return inv[:3, :3] @ p + inv[:3, 3]

    def _curve_press(self, style, _ev):
        obj = self.doc.active
        if obj is None:
            return
        curve = self.doc.active_curve
        if curve is not None and self.doc.owner_of(curve) is not obj:
            curve = None
        ctrl_key = bool(self.iren.interactor.GetControlKey())
        shift_key = bool(self.iren.interactor.GetShiftKey())
        hit = self._control_under_mouse(obj, curve)
        if hit >= 0:
            self.doc.push_transform_undo(obj)
            if ctrl_key:  # Ctrl + clic sur un point : suppression
                curve.points = np.delete(curve.points, hit, axis=0)
                self.doc.curvesChanged.emit(obj)
            else:         # glisser le point
                self._drag = (obj, curve, hit)
            return
        _o, cell, point = self._pick()
        if cell < 0 or point is None:
            return
        if curve is None:
            curve = self.doc.new_curve(obj)
        else:
            self.doc.push_transform_undo(obj)
        local = self._to_local(obj, point)
        pts = curve.points
        if shift_key and len(pts) >= 2:  # insertion dans le segment le plus proche
            segs = list(range(len(pts) if curve.closed else len(pts) - 1))
            best, bestd = 0, np.inf
            for i in segs:
                a, b = pts[i], pts[(i + 1) % len(pts)]
                ab = b - a
                t = np.clip((local - a) @ ab / max(ab @ ab, 1e-30), 0, 1)
                d = np.linalg.norm(a + t * ab - local)
                if d < bestd:
                    best, bestd = i, d
            curve.points = np.insert(pts, best + 1, local, axis=0)
        else:
            curve.points = np.vstack([pts, local])
        self.doc.curvesChanged.emit(obj)

    def _curve_drag(self):
        obj, curve, i = self._drag
        _o, cell, point = self._pick()
        if cell < 0 or point is None:
            return
        curve.points[i] = self._to_local(obj, point)
        self.doc.curvesChanged.emit(obj)

    # ------------------------------------------------------------ visée au centre de la vue
    def pick_view_center(self, obj: SceneObject):
        """Point de l'objet au centre de l'écran (ou None), et direction de vue (monde)."""
        actor = self.obj_actors.get(obj.id)
        if actor is None:
            return None, None, None
        self.renderer.ResetCameraClippingRange()
        w, h = self.ren_win.GetSize()
        picker = vtk.vtkCellPicker()
        picker.SetTolerance(0.0005)
        picker.PickFromListOn()
        picker.AddPickList(actor)
        if not picker.Pick(w / 2, h / 2, 0, self.renderer):
            return None, None, None
        view = np.array(self.camera.GetDirectionOfProjection())
        return np.array(picker.GetPickPosition()), view, np.array(self.camera.GetViewUp())

    # ------------------------------------------------------------ mesures
    def _pick_any(self):
        """(objet, face, point monde) sous la souris, sur n'importe quel objet visible."""
        x, y = self.iren.get_event_position()
        self.renderer.ResetCameraClippingRange()
        picker = vtk.vtkCellPicker()
        picker.SetTolerance(0.0005)
        picker.PickFromListOn()
        ids = {}
        for oid, actor in self.obj_actors.items():
            obj = self.doc.get(oid)
            if obj is not None and obj.visible:
                picker.AddPickList(actor)
                ids[actor.GetAddressAsString("vtkActor")] = obj
        if not ids or not picker.Pick(x, y, 0, self.renderer):
            return None, -1, None
        obj = ids.get(picker.GetActor().GetAddressAsString("vtkActor")) if picker.GetActor() else None
        return obj, picker.GetCellId(), np.array(picker.GetPickPosition())

    def clear_measure(self):
        self.last_measure = None
        for a in self._measure_actors:
            self.remove_actor(a, render=False)
        self._measure_actors.clear()
        self._measure_pts.clear()
        self.render()

    def _measure_press(self, style, _ev):
        from ..core import align
        obj, cell, point = self._pick_any()
        if obj is None or cell < 0:
            return
        mode = self.measure_mode
        if mode == MEASURE_MODES[3]:
            self.clear_measure()
            wm = self.world_mesh_cached(obj)
            region = sel.smooth_region(wm, sel.face_normals(wm), cell, self.region_angle)
            try:
                cyl = align.fit_cylinder(wm, region)
            except Exception as exc:  # noqa: BLE001
                self.measured.emit(f"Mesure impossible : {exc}")
                return
            self.last_measure = dict(kind="cylinder", obj=obj, **cyl)
            c, ax, r = cyl["center"], cyl["axis"], cyl["radius"]
            u = np.cross(ax, [1, 0, 0]) if abs(ax[0]) < 0.9 else np.cross(ax, [0, 1, 0])
            u /= np.linalg.norm(u)
            v = np.cross(ax, u)
            t = np.linspace(0, 2 * np.pi, 97)
            ring = c + r * (np.outer(np.cos(t), u) + np.outer(np.sin(t), v))
            half = max(cyl["height"] / 2, r) * 1.3
            self._measure_actors += [
                self._m_add(pv.lines_from_points(ring), line_width=4),
                self._m_add(pv.lines_from_points(np.array([c - ax * half, c + ax * half])), line_width=2),
                self._m_add(pv.PolyData(c[None]), point_size=10, render_points_as_spheres=True)]
            kind = "Trou" if cyl["hole"] else "Cylindre"
            text = (f"{kind} Ø {2 * r:.3f} mm (r {r:.3f}) · hauteur {cyl['height']:.2f} · écart de forme "
                    f"{cyl['rms']:.3f} mm · centre ({c[0]:.2f}, {c[1]:.2f}, {c[2]:.2f}) · "
                    f"axe ({ax[0]:.3f}, {ax[1]:.3f}, {ax[2]:.3f})")
            self._m_label(c + u * r, f"Ø {2 * r:.3f}")
            self.measured.emit(text)
            self.render()
            return
        need = 2 if mode == MEASURE_MODES[0] else 3
        if len(self._measure_pts) >= need:
            self.clear_measure()
        if not self._measure_pts:
            self._measure_obj = obj              # la cote gardée sera rattachée au 1er objet cliqué
        self._measure_pts.append(point)
        pts = np.array(self._measure_pts)
        self._measure_actors.append(self._m_add(pv.PolyData(point[None]), point_size=11,
                                                render_points_as_spheres=True))
        if len(pts) >= 2:
            self._measure_actors.append(self._m_add(pv.lines_from_points(pts[-2:]), line_width=3))
        if len(pts) < need:
            self.measured.emit(f"{mode} : point {len(pts)} / {need} placé, cliquez le suivant")
            self.render()
            return
        if mode == MEASURE_MODES[0]:
            d = pts[1] - pts[0]
            text = (f"Distance {np.linalg.norm(d):.3f} mm · ΔX {d[0]:+.3f} · ΔY {d[1]:+.3f} · ΔZ {d[2]:+.3f}")
            self._m_label(pts.mean(0), f"{np.linalg.norm(d):.3f} mm")
            self.last_measure = dict(kind="distance", points=pts, value=float(np.linalg.norm(d)),
                                     obj=self._measure_obj)
        elif mode == MEASURE_MODES[1]:
            try:
                c, r, n = align.circle_3pts(*pts)
            except ValueError as exc:
                self.measured.emit(str(exc))
                self.clear_measure()
                return
            u = (pts[0] - c) / r
            v = np.cross(n, u)
            t = np.linspace(0, 2 * np.pi, 97)
            self._measure_actors.append(self._m_add(
                pv.lines_from_points(c + r * (np.outer(np.cos(t), u) + np.outer(np.sin(t), v))), line_width=2))
            text = f"Cercle Ø {2 * r:.3f} mm (r {r:.3f}) · centre ({c[0]:.2f}, {c[1]:.2f}, {c[2]:.2f})"
            self._m_label(c, f"Ø {2 * r:.3f}")
            self.last_measure = dict(kind="circle", center=c, radius=r, normal=n, points=pts,
                                     obj=self._measure_obj)
        else:
            ang = align.angle_3pts(*pts)
            text = f"Angle {ang:.2f}° (sommet = 2e point)"
            self._m_label(pts[1], f"{ang:.2f}°")
            self.last_measure = dict(kind="angle", value=ang, points=pts, obj=self._measure_obj)
        self.measured.emit(text)
        self.render()

    # ------------------------------------------------------------ cotes gardées
    def draw_dims(self, render: bool = True):
        """Cotes gardées des objets visibles (si l'affichage des cotes est activé)."""
        from ..core import dims as D
        for a in self._dims_actors:
            self.remove_actor(a, render=False)
        self._dims_actors = []
        if self.dims_on:
            pts, labels = [], []
            for obj in self.doc.objects:
                if not obj.visible:
                    continue
                for d in obj.dims:
                    if not d.get("visible", True):
                        continue
                    w = D.world(d, obj)
                    p = w["points"]
                    if w["kind"] == "distance":
                        self._dims_actors.append(self._m_add(pv.lines_from_points(p), color="#FFD84D",
                                                             line_width=2))
                        self._dims_actors.append(self._m_add(pv.PolyData(p), color="#FFD84D", point_size=8,
                                                             render_points_as_spheres=True))
                    elif w["kind"] == "angle":
                        self._dims_actors.append(self._m_add(pv.lines_from_points(p), color="#FFD84D",
                                                             line_width=2))
                    else:
                        c, n, r = p[0], w["normal"], w["radius"]
                        u = np.cross(n, [1, 0, 0]) if abs(n[0]) < 0.9 else np.cross(n, [0, 1, 0])
                        u /= np.linalg.norm(u)
                        v = np.cross(n, u)
                        t = np.linspace(0, 2 * np.pi, 73)
                        ring = c + r * (np.outer(np.cos(t), u) + np.outer(np.sin(t), v))
                        self._dims_actors.append(self._m_add(pv.lines_from_points(ring), color="#FFD84D",
                                                             line_width=2))
                    pts.append(w["anchor"])
                    labels.append(f"{d['name']} : {w['label']}")
            if pts:
                a = self.add_point_labels(np.array(pts), labels, font_size=14, text_color="black",
                                          shape_color="#FFD84D", shape_opacity=0.85, show_points=False,
                                          always_visible=True, reset_camera=False, pickable=False,
                                          name="atlas_dims_lbl")
                self._dims_actors.append(a)
        if render:
            self.render()

    def highlight_face(self, obj, cell: int = -1):
        """Face cliquée bien visible : toute la face (jusqu'aux arêtes vives) en clair + contour blanc."""
        for a in getattr(self, "_face_hl", []):
            self.remove_actor(a, render=False)
        self._face_hl = []
        if obj is None or cell is None or cell < 0:
            self.render()
            return
        wm = self.world_mesh_cached(obj)
        if cell >= wm.n_faces:
            return
        fn = sel.face_normals(wm)
        region = sel.smooth_region(wm, fn, int(cell), 15.0)
        if region.sum() > 0.6 * wm.n_faces and wm.n_faces > 50:   # pièce toute lisse : seulement le voisinage
            region = sel.smooth_region(wm, fn, int(cell), 1.0)
        f = wm.faces[region]
        lo, hi = wm.bounds()
        lift = float(np.linalg.norm(hi - lo)) * 2e-4
        # sommets soulevés selon la normale moyenne des faces de la zone (pas de scintillement)
        vn = np.zeros_like(wm.vertices)
        np.add.at(vn, f.reshape(-1), np.repeat(fn[region], 3, axis=0))
        vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-30)
        used, f = np.unique(f, return_inverse=True)          # seulement les sommets de la zone
        f = f.reshape(-1, 3)
        v = wm.vertices[used] + vn[used] * lift
        patch = pv.PolyData(v, np.c_[np.full(len(f), 3), f].ravel())
        self._face_hl.append(self._m_add(patch, color="#FFF6C2", opacity=0.75, lighting=True, show_edges=False))
        # contour = arêtes du bord de la zone
        e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
        u, cnt = np.unique(e, axis=0, return_counts=True)
        border = u[cnt == 1]
        if len(border):
            lines = np.c_[np.full(len(border), 2), border].ravel()
            self._face_hl.append(self._m_add(pv.PolyData(v, lines=lines), color="#FFFFFF", line_width=3))
        self.render()

    def show_regions(self, mesh, labels, chosen, edges=None):
        """Régions délimitées par les courbes : choisies en clair + contour blanc, limites en jaune pâle."""
        self.clear_regions(render=False)
        acts = []
        v, f = mesh.vertices, mesh.faces
        lo, hi = mesh.bounds()
        lift = float(np.linalg.norm(hi - lo)) * 3e-4
        fn = sel.face_normals(mesh)
        vn = np.zeros_like(v)
        np.add.at(vn, f.reshape(-1), np.repeat(fn, 3, axis=0))
        vn /= np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-30)
        vl = v + vn * lift
        mask = np.isin(labels, list(chosen)) if chosen else np.zeros(len(f), bool)
        if mask.any():
            ff = f[mask]
            used, loc = np.unique(ff, return_inverse=True)
            loc = loc.reshape(-1, 3)
            patch = pv.PolyData(vl[used], np.c_[np.full(len(loc), 3), loc].ravel())
            acts.append(self._m_add(patch, color="#FFF6C2", opacity=0.75, lighting=True, show_edges=False))
            e = np.sort(np.concatenate([ff[:, [0, 1]], ff[:, [1, 2]], ff[:, [2, 0]]]), axis=1)
            u, cnt = np.unique(e, axis=0, return_counts=True)
            border = u[cnt == 1]
            if len(border):
                acts.append(self._m_add(pv.PolyData(vl, lines=np.c_[np.full(len(border), 2), border].ravel()),
                                        color="#FFFFFF", line_width=4))
        if edges is not None and len(edges):
            acts.append(self._m_add(pv.PolyData(vl, lines=np.c_[np.full(len(edges), 2), edges].ravel()),
                                    color="#FFD84D", line_width=2))
        self._regions_acts = acts
        self.render()

    def clear_regions(self, render: bool = True):
        for a in getattr(self, "_regions_acts", []):
            self.remove_actor(a, render=False)
        self._regions_acts = []
        if render:
            self.render()

    def show_mark_preview(self, lines, frame):
        """Aperçu du marquage : contours de l'image posés sur la pièce (+ cadre de l'image)."""
        self.clear_mark_preview(render=False)
        acts = []
        for group, color, width in ((lines, "#4DE1FF", 3), (frame, "#FFB347", 2)):
            if not group:
                continue
            pts, conn = [], []
            off = 0
            for q in group:
                pts.append(q)
                conn.append(np.r_[len(q), np.arange(off, off + len(q))])
                off += len(q)
            poly = pv.PolyData(np.vstack(pts), lines=np.concatenate(conn))
            acts.append(self._m_add(poly, color=color, line_width=width, render_lines_as_tubes=False))
        self._mark_preview = acts
        self.render()

    def clear_mark_preview(self, render: bool = True):
        for a in getattr(self, "_mark_preview", []):
            self.remove_actor(a, render=False)
        self._mark_preview = []
        if render:
            self.render()

    # ---------------------------------------------------------------- aperçu en direct des opérations
    def show_op_preview(self, target, meshes):
        """Résultat provisoire d'une opération, en violet clair, à la place de l'objet d'origine (masqué :
        une version estompée se mélangerait avec l'aperçu là où les surfaces coïncident)."""
        self.clear_op_preview(render=False)
        acts = []
        for m in meshes:
            if m is None or m.n_faces == 0:
                continue
            poly = pv.PolyData(m.vertices, np.c_[np.full(len(m.faces), 3), m.faces].ravel())
            a = self.add_mesh(poly, color="#B9B0F0", pickable=False, reset_camera=False, smooth_shading=False,
                              specular=0.3)
            acts.append(a)
        self._op_preview = acts
        actor = self.obj_actors.get(target.id) if target is not None else None
        if actor is not None:
            if getattr(self, "_op_preview_dim", None) is None:
                self._op_preview_dim = (target.id, actor.GetVisibility())
            actor.SetVisibility(False)
        self.render()

    def clear_op_preview(self, render: bool = True):
        for a in getattr(self, "_op_preview", []):
            self.remove_actor(a, render=False)
        self._op_preview = []
        dim = getattr(self, "_op_preview_dim", None)
        if dim is not None:
            actor = self.obj_actors.get(dim[0])
            if actor is not None:
                actor.SetVisibility(dim[1])
            self._op_preview_dim = None
        if render:
            self.render()

    def _m_add(self, data, color=MEASURE_COLOR, **kw):
        kw.setdefault("lighting", False)
        a = self.add_mesh(data, color=color, pickable=False, reset_camera=False, **kw)
        a.GetMapper().RemoveAllClippingPlanes()
        return a

    def _m_label(self, pos, text):
        a = self.add_point_labels(np.asarray(pos)[None], [text], font_size=16, text_color="white",
                                  shape_color="#1d2a33", shape_opacity=0.8, show_points=False,
                                  always_visible=True, reset_camera=False, pickable=False,
                                  name=f"atlas_measure_lbl{len(self._measure_actors)}")
        self._measure_actors.append(a)
