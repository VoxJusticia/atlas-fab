"""Cube de vue (comme le ViewCube de Fusion 360) en haut à droite de la vue 3D.

- clic sur une face, une arête ou un coin : la vue s'oriente dans cette direction (animation) ;
- glisser sur le cube : tourner la vue ;
- maison : vue d'accueil (isométrique avant-droite-dessus) et tout voir ;
- cadre : tout voir sans changer l'orientation ;
- flèches courbes : rouler la vue de 90° ;
- vue alignée sur une face : 4 triangles autour du cube pour passer à la face voisine.

Le cube est dans un petit renderer à part (calque supérieur), orienté comme la caméra principale ; les
boutons sont dans un second renderer fixe. Les clics sont interceptés avant les outils (priorité haute).
"""
from __future__ import annotations

import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk

FACES = {  # direction de la caméra (depuis le centre) -> libellé de la face
    (0, 0, 1): "DESSUS", (0, 0, -1): "DESSOUS", (0, -1, 0): "AVANT", (0, 1, 0): "ARRIÈRE",
    (1, 0, 0): "DROITE", (-1, 0, 0): "GAUCHE"}
HOME_DIR = np.array([1.0, -1.0, 1.0]) / np.sqrt(3)
SIZE = 132          # côté de la zone du cube (px)
BORDER = 0.28       # part de la face réservée aux arêtes et coins (cliquables)
VIOLET = (0x77 / 255, 0x68 / 255, 0xD0 / 255)


def _up_for(d: np.ndarray, up_hint=None) -> np.ndarray:
    """Haut de l'écran pour une vue depuis d : Z projeté, sinon +Y (vues de dessus / dessous)."""
    d = d / np.linalg.norm(d)
    for u in ([up_hint] if up_hint is not None else []) + [np.array([0, 0, 1.0]), np.array([0, 1.0, 0])]:
        u = np.asarray(u, float)
        w = u - (u @ d) * d
        if np.linalg.norm(w) > 1e-3:
            return w / np.linalg.norm(w)
    return np.array([0, 1.0, 0])


def _qimage_rgba(img) -> np.ndarray:
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    arr = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes()).reshape(h, img.bytesPerLine())
    return arr[:, :w * 4].reshape(h, w, 4)[::-1].copy()       # VTK : origine en bas


def _texture(rgba: np.ndarray) -> vtk.vtkTexture:
    h, w, _ = rgba.shape
    im = vtk.vtkImageData()
    im.SetDimensions(w, h, 1)
    arr = numpy_to_vtk(rgba.reshape(-1, 4), deep=True, array_type=vtk.VTK_UNSIGNED_CHAR)
    arr.SetNumberOfComponents(4)
    im.GetPointData().SetScalars(arr)
    t = vtk.vtkTexture()
    t.SetInputData(im)
    t.InterpolateOn()
    t.MipmapOn()
    return t


def _face_image(text: str, light: bool) -> np.ndarray:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
    n = 256
    img = QImage(n, n, QImage.Format_RGBA8888)
    img.fill(QColor("#e9e7f4") if light else QColor("#d9d6ea"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    pen = QPen(QColor("#8d84c9"))
    pen.setWidth(6)
    p.setPen(pen)
    p.drawRect(QRectF(3, 3, n - 6, n - 6))
    f = QFont("Segoe UI", 1)
    f.setPixelSize(44 if len(text) > 6 else 52)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#3d3670"))
    p.drawText(QRectF(0, 0, n, n), Qt.AlignCenter, text)
    p.end()
    return _qimage_rgba(img)


def _icon_image(name: str, color: str = "#d8d4f2") -> np.ndarray:
    import qtawesome as qta
    pm = qta.icon(name, color=color).pixmap(64, 64)
    return _qimage_rgba(pm.toImage())


def _quad(pts, tc=None) -> vtk.vtkPolyData:
    poly = vtk.vtkPolyData()
    p = vtk.vtkPoints()
    for q in pts:
        p.InsertNextPoint(*map(float, q))
    poly.SetPoints(p)
    cells = vtk.vtkCellArray()
    cells.InsertNextCell(len(pts))
    for i in range(len(pts)):
        cells.InsertCellPoint(i)
    poly.SetPolys(cells)
    if tc is not None:
        t = numpy_to_vtk(np.asarray(tc, float), deep=True)
        t.SetName("tc")
        poly.GetPointData().SetTCoords(t)
    return poly


def _actor(poly, texture=None, color=(1, 1, 1), opacity=1.0, lighting=True) -> vtk.vtkActor:
    m = vtk.vtkPolyDataMapper()
    m.SetInputData(poly)
    a = vtk.vtkActor()
    a.SetMapper(m)
    pr = a.GetProperty()
    pr.SetColor(*color)
    pr.SetOpacity(opacity)
    if texture is not None:
        a.SetTexture(texture)
    if lighting:
        pr.SetAmbient(0.55)
        pr.SetDiffuse(0.5)
        pr.SetSpecular(0.0)
    else:
        pr.LightingOff()
    return a


def region_patches(d) -> list:
    """Quadrilatères (sur la surface du cube [-1, 1]³) qui forment la zone de direction d (face, arête,
    coin) : utilisés pour le surlignage au survol."""
    d = np.asarray(d, int)
    out = []
    b = 1 - 2 * BORDER / 2
    for ax in range(3):
        if d[ax] == 0:
            continue
        s = d[ax]
        o = [k for k in range(3) if k != ax]
        rng = []
        for k in o:
            if d[k] == 0:
                rng.append((-b, b))
            else:
                rng.append((b, 1.0) if d[k] > 0 else (-1.0, -b))
        (u0, u1), (v0, v1) = rng
        quad = []
        for (u, v) in ((u0, v0), (u1, v0), (u1, v1), (u0, v1)):
            q = np.zeros(3)
            q[ax] = s * 1.004
            q[o[0]], q[o[1]] = u, v
            quad.append(q)
        out.append(quad)
    return out


def region_at(p) -> tuple:
    """Direction (face / arête / coin) du point p de la surface du cube."""
    p = np.asarray(p, float)
    b = 1 - BORDER
    m = np.abs(p).max()
    q = p / max(m, 1e-9)
    return tuple(int(np.sign(c)) if abs(c) > b else 0 for c in q)


class ViewCube:
    def __init__(self, vp, light: bool = False):
        self.vp = vp
        self.light = light
        rw = vp.ren_win
        rw.SetNumberOfLayers(max(rw.GetNumberOfLayers(), 3))
        self.ren = vtk.vtkRenderer()
        self.ren.SetLayer(2)
        self.ren.InteractiveOff()
        self.ren.SetBackgroundAlpha(0.0)
        self.ui = vtk.vtkRenderer()           # boutons (caméra fixe, coordonnées 0..1)
        self.ui.SetLayer(2)
        self.ui.InteractiveOff()
        rw.AddRenderer(self.ren)
        rw.AddRenderer(self.ui)
        self._build_cube()
        self._build_buttons()
        self.visible = True
        self._hover = None
        self._press = None
        self._anim = None
        it = vp.iren.interactor
        self._tags = {}
        for ev, fn in (("LeftButtonPressEvent", self._on_press), ("LeftButtonReleaseEvent", self._on_release),
                       ("MouseMoveEvent", self._on_move)):
            self._tags[ev] = it.AddObserver(ev, fn, 50.0)
        rw.AddObserver("StartEvent", self._sync)

    # ------------------------------------------------------------ construction
    def _build_cube(self):
        self.face_actors = []
        for d, text in FACES.items():
            n = np.array(d, float)
            up = _up_for(n)
            right = np.cross(-n, up)           # à l'écran, vu depuis l'extérieur
            c = n
            pts = [c - right - up, c + right - up, c + right + up, c - right + up]
            a = _actor(_quad(pts, [(0, 0), (1, 0), (1, 1), (0, 1)]), _texture(_face_image(text, self.light)))
            self.ren.AddActor(a)
            self.face_actors.append(a)
        # arêtes du cube (contour sombre)
        cube = vtk.vtkCubeSource()
        cube.SetXLength(2.0)
        cube.SetYLength(2.0)
        cube.SetZLength(2.0)
        edges = vtk.vtkFeatureEdges()
        edges.SetInputConnection(cube.GetOutputPort())
        edges.BoundaryEdgesOff()
        edges.ManifoldEdgesOff()
        edges.NonManifoldEdgesOff()
        edges.FeatureEdgesOn()
        edges.SetFeatureAngle(30)
        edges.Update()
        e = _actor(edges.GetOutput(), color=(0.33, 0.30, 0.55), lighting=False)
        e.GetProperty().SetLineWidth(1.5)
        e.GetMapper().ScalarVisibilityOff()
        self.ren.AddActor(e)
        # axes X (rouge), Y (vert), Z (bleu) partant du centre : seul le bout dépasse des faces, la lettre est au-delà
        self.axis_labels = []
        for k, col in enumerate(((0.9, 0.3, 0.3), (0.3, 0.8, 0.4), (0.35, 0.55, 1.0))):
            d = np.zeros(3)
            d[k] = 1.0
            ls = vtk.vtkLineSource()
            ls.SetPoint1(0.0, 0.0, 0.0)
            ls.SetPoint2(*(d * 1.7))
            ls.Update()
            ax = _actor(ls.GetOutput(), color=col, lighting=False)
            ax.GetProperty().SetLineWidth(2.5)
            self.ren.AddActor(ax)
            txt = vtk.vtkVectorText()     # lettre posée en 2D (couche des boutons), juste hors du contour du cube
            txt.SetText("XYZ"[k])
            tm = vtk.vtkPolyDataMapper()
            tm.SetInputConnection(txt.GetOutputPort())
            lab = vtk.vtkActor()
            lab.SetMapper(tm)
            lab.SetScale(0.075)
            # centre de la lettre (vtkVectorText : ~0,7 × 1) : décalé dans _sync (SetOrigin ne suit pas l'échelle)
            lab.GetProperty().SetColor(*col)
            lab.GetProperty().LightingOff()
            self.axis_labels.append((d, lab))
        self.hl = _actor(vtk.vtkPolyData(), color=VIOLET, opacity=0.85, lighting=False)
        self.ren.AddActor(self.hl)
        cam = self.ren.GetActiveCamera()
        cam.ParallelProjectionOn()
        cam.SetParallelScale(2.4)            # place pour les axes et leurs lettres X, Y, Z
        self.ren.ResetCameraClippingRange(-4, 4, -4, 4, -4, 4)
        self.picker = vtk.vtkCellPicker()
        self.picker.SetTolerance(0.0)
        self.picker.PickFromListOn()
        for a in self.face_actors:
            self.picker.AddPickList(a)

    def _build_buttons(self):
        """Boutons dans un repère 0..1 de la zone du cube."""
        cam = self.ui.GetActiveCamera()
        cam.ParallelProjectionOn()
        cam.SetPosition(0.5, 0.5, 5)
        cam.SetFocalPoint(0.5, 0.5, 0)
        cam.SetViewUp(0, 1, 0)
        cam.SetParallelScale(0.5)
        self.ui.ResetCameraClippingRange(0, 1, 0, 1, -1, 1)
        s = 0.15
        spec = {   # nom : (icône mdi, centre x, y, infobulle)
            "home": ("mdi6.home-outline", 0.09, 0.91, "Vue d'accueil + tout voir"),
            "fit": ("mdi6.fit-to-screen-outline", 0.09, 0.09, "Tout voir"),
            "roll_l": ("mdi6.rotate-left", 0.76, 0.91, "Rouler de 90°"),
            "roll_r": ("mdi6.rotate-right", 0.92, 0.91, "Rouler de 90°"),
            "up": ("mdi6.menu-up", 0.5, 0.955, ""), "down": ("mdi6.menu-down", 0.5, 0.045, ""),
            "left": ("mdi6.menu-left", 0.045, 0.5, ""), "right": ("mdi6.menu-right", 0.955, 0.5, "")}
        self.buttons = {}
        for key, (ico, x, y, _tip) in spec.items():
            h = s / 2 if key not in ("up", "down", "left", "right") else s / 2.3
            pts = [(x - h, y - h, 0), (x + h, y - h, 0), (x + h, y + h, 0), (x - h, y + h, 0)]
            a = _actor(_quad(pts, [(0, 0), (1, 0), (1, 1), (0, 1)]), _texture(_icon_image(ico, "#4a3f9a" if self.light else "#d8d4f2")), lighting=False)
            self.ui.AddActor(a)
            self.buttons[key] = (a, x, y, h, ico)
        self._hover_btn = None
        for _d, lab in getattr(self, "axis_labels", []):
            self.ui.AddActor(lab)

    # ------------------------------------------------------------ placement / orientation
    def size(self) -> int:
        """Côté de la zone en pixels physiques (suit la mise à l'échelle de l'écran)."""
        try:
            dpr = float(self.vp.devicePixelRatioF())
        except Exception:  # noqa: BLE001
            dpr = 1.0
        return int(SIZE * max(1.0, dpr))

    def _rect(self):
        """Zone du cube en pixels (x0, y0, x1, y1), origine en bas à gauche (repère VTK)."""
        w, h = self.vp.ren_win.GetSize()
        n = self.size()
        m = int(n * 0.05)
        x1, y1 = w - m, h - m
        return x1 - n, y1 - n, x1, y1

    def _sync(self, *_):
        w, h = self.vp.ren_win.GetSize()
        if w < 10 or h < 10:
            return
        x0, y0, x1, y1 = self._rect()
        vpt = (max(x0, 0) / w, max(y0, 0) / h, x1 / w, y1 / h)
        self.ren.SetViewport(*vpt)
        self.ui.SetViewport(*vpt)
        on = self.visible
        self.ren.SetDraw(on)
        self.ui.SetDraw(on)
        main = self.vp.renderer.GetActiveCamera()
        dop = np.array(main.GetDirectionOfProjection())
        cam = self.ren.GetActiveCamera()
        cam.SetFocalPoint(0, 0, 0)
        cam.SetPosition(*(-dop * 6))
        cam.SetViewUp(*main.GetViewUp())
        self.ren.ResetCameraClippingRange(-4, 4, -4, 4, -4, 4)
        up = np.array(main.GetViewUp(), float)
        up = up - (up @ dop) * dop / max(dop @ dop, 1e-12)
        up /= max(np.linalg.norm(up), 1e-12)
        right = np.cross(dop, up)
        right /= max(np.linalg.norm(right), 1e-12)
        scale = 2 * cam.GetParallelScale()              # largeur de la zone, en unités du cube
        for d, lab in getattr(self, "axis_labels", []):
            v = np.array([d @ right, d @ up])
            L = float(np.linalg.norm(v))
            if L < 0.25:                                  # axe vers l'écran (ou à l'opposé) : pas de place
                lab.SetVisibility(False)
                continue
            u = v / L
            w3 = u[0] * right + u[1] * up                  # direction à l'écran, en 3D
            r = max(float(np.abs(w3).sum()) + 0.38, 1.7 * L + 0.32)   # hors du cube et après le bout de l'axe
            x, y = 0.5 + u * r / scale
            for _a, bx, by, bh, _i in self.buttons.values():   # pas sur un bouton : on glisse vers le milieu
                if _a.GetVisibility() and abs(x - bx) < bh + 0.05 and abs(y - by) < bh + 0.05:
                    if abs(by - 0.5) >= abs(bx - 0.5):
                        x = bx - np.sign(bx - 0.5) * (bh + 0.055)
                    else:
                        y = by - np.sign(by - 0.5) * (bh + 0.055)
            lab.SetPosition(float(x) - 0.35 * 0.075, float(y) - 0.5 * 0.075, 0.1)
            lab.SetVisibility(True)
        aligned = self.aligned_face() is not None
        for key in ("up", "down", "left", "right"):
            self.buttons[key][0].SetVisibility(aligned)

    def aligned_face(self):
        dop = -np.array(self.vp.renderer.GetActiveCamera().GetDirectionOfProjection())
        k = int(np.argmax(np.abs(dop)))
        return k if abs(dop[k]) > 0.9995 else None

    def set_visible(self, on: bool):
        self.visible = on
        self.vp.render()

    # ------------------------------------------------------------ souris
    def _inside(self, x, y) -> bool:
        x0, y0, x1, y1 = self._rect()
        return self.visible and x0 <= x <= x1 and y0 <= y <= y1

    def _abort(self, ev):
        self.vp.iren.interactor.GetCommand(self._tags[ev]).SetAbortFlag(1)

    def _button_at(self, x, y):
        x0, y0, _, _ = self._rect()
        n = self.size()
        u, v = (x - x0) / n, (y - y0) / n
        for key, (a, bx, by, h, _ico) in self.buttons.items():
            if a.GetVisibility() and abs(u - bx) <= h * 1.15 and abs(v - by) <= h * 1.15:
                return key
        return None

    def _region_at(self, x, y):
        if not self.picker.Pick(x, y, 0, self.ren):
            return None
        return region_at(self.picker.GetPickPosition())

    def _on_press(self, obj, ev):
        x, y = obj.GetEventPosition()
        if not self._inside(x, y):
            return
        self._abort(ev)
        self._press = (x, y, False)

    def _on_move(self, obj, ev):
        x, y = obj.GetEventPosition()
        if self._press is not None:
            px, py, moved = self._press
            if moved or abs(x - px) + abs(y - py) > 3:
                if not moved and hasattr(self.vp, "_lod_begin"):
                    self.vp._lod_begin()
                self.vp.camera_set = True
                cam = self.vp.renderer.GetActiveCamera()
                cam.Azimuth(-(x - px) * 0.6)
                cam.Elevation(-(y - py) * 0.6)
                cam.OrthogonalizeViewUp()
                self.vp.renderer.ResetCameraClippingRange()
                self._press = (x, y, True)
                self.vp.render()
            self._abort(ev)
            return
        inside = self._inside(x, y)
        btn = self._button_at(x, y) if inside else None
        reg = self._region_at(x, y) if inside and btn is None else None
        if reg != self._hover or btn != self._hover_btn:
            self._hover, self._hover_btn = reg, btn
            self._show_hover()
        if inside:
            self._abort(ev)

    def _on_release(self, obj, ev):
        if self._press is None:
            return
        x, y = obj.GetEventPosition()
        _, _, moved = self._press
        self._press = None
        self._abort(ev)
        if moved and hasattr(self.vp, "_lod_end"):
            self.vp._lod_end()
        if moved or not self._inside(x, y):
            return
        btn = self._button_at(x, y)
        if btn is not None:
            self.button(btn)
            return
        reg = self._region_at(x, y)
        if reg is not None and any(reg):
            self.look_from(np.array(reg, float))

    def _show_hover(self):
        poly = vtk.vtkPolyData()
        if self._hover is not None and any(self._hover):
            app = vtk.vtkAppendPolyData()
            for q in region_patches(self._hover):
                app.AddInputData(_quad(q))
            app.Update()
            poly = app.GetOutput()
        self.hl.GetMapper().SetInputData(poly)
        for key, (a, *_r) in self.buttons.items():
            a.GetProperty().SetColor(*(VIOLET if key == self._hover_btn else (1, 1, 1)))
        self.vp.render()

    # ------------------------------------------------------------ actions
    def button(self, key: str):
        cam = self.vp.renderer.GetActiveCamera()
        d = -np.array(cam.GetDirectionOfProjection())
        up = np.array(cam.GetViewUp())
        if key == "home":
            self.look_from(HOME_DIR, up=np.array([0, 0, 1.0]), fit=True)
        elif key == "fit":
            self.look_from(d, up=up, fit=True)
        elif key in ("roll_l", "roll_r"):
            ang = np.pi / 2 * (1 if key == "roll_l" else -1)
            new_up = up * np.cos(ang) + np.cross(d, up) * np.sin(ang)
            self.look_from(d, up=new_up)
        else:   # face voisine : on tourne de 90° vers le haut / bas / gauche / droite de l'écran
            right = np.cross(-d, up)
            step = {"up": up, "down": -up, "left": -right, "right": right}[key]
            new_d = np.round(step)          # vue alignée : la voisine est exactement sur un axe
            new_up = {"up": -d, "down": d}.get(key, up)
            self.look_from(new_d, up=np.round(new_up))

    def look_from(self, d, up=None, fit: bool = False, frames: int = 12):
        """Oriente la caméra principale pour regarder depuis la direction d (animation)."""
        from PySide6.QtCore import QTimer
        vp = self.vp
        vp.camera_set = True          # sinon pyvista remet sa caméra par défaut au prochain rendu
        cam = vp.renderer.GetActiveCamera()
        d = np.asarray(d, float)
        d /= np.linalg.norm(d)
        up = _up_for(d, up if up is not None else np.array(cam.GetViewUp()))
        f0 = np.array(cam.GetFocalPoint())
        p0 = np.array(cam.GetPosition())
        dist0 = np.linalg.norm(p0 - f0)
        d0 = (p0 - f0) / max(dist0, 1e-12)
        u0 = np.array(cam.GetViewUp())
        s0 = cam.GetParallelScale()
        f1, dist1, s1 = f0, dist0, s0
        if fit:      # cadrage final calculé d'avance (caméra remise ensuite à l'état de départ)
            state = (tuple(p0), tuple(f0), tuple(u0), s0)
            cam.SetPosition(*(f0 + d * dist0))
            cam.SetViewUp(*up)
            vp.renderer.ResetCamera()
            f1 = np.array(cam.GetFocalPoint())
            dist1 = np.linalg.norm(np.array(cam.GetPosition()) - f1)
            s1 = cam.GetParallelScale()
            cam.SetPosition(*state[0])
            cam.SetFocalPoint(*state[1])
            cam.SetViewUp(*state[2])
            cam.SetParallelScale(state[3])

        def slerp(a, b, t):
            dot = float(np.clip(a @ b, -1, 1))
            if dot > 0.9999:
                v = a + (b - a) * t
            elif dot < -0.9999:          # demi-tour : on passe par une direction perpendiculaire
                ortho = up if abs(up @ a) < 0.9 else np.cross(a, [1.0, 0, 0])
                ortho = ortho - (ortho @ a) * a
                ortho /= np.linalg.norm(ortho)
                ang = np.pi * t
                v = a * np.cos(ang) + ortho * np.sin(ang)
            else:
                om = np.arccos(dot)
                v = (np.sin((1 - t) * om) * a + np.sin(t * om) * b) / np.sin(om)
            return v / np.linalg.norm(v)

        if self._anim is not None:
            self._anim.stop()
        n = max(1, frames)
        state = {"i": 0}
        timer = QTimer(vp)
        timer.setInterval(16)

        def step():
            state["i"] += 1
            t = state["i"] / n
            t = t * t * (3 - 2 * t)
            dd = slerp(d0, d, t)
            uu = slerp(u0, up, t)
            uu = uu - (uu @ dd) * dd
            uu /= max(np.linalg.norm(uu), 1e-12)
            ff = f0 + (f1 - f0) * t
            dist = dist0 + (dist1 - dist0) * t
            cam.SetFocalPoint(*ff)
            cam.SetPosition(*(ff + dd * dist))
            cam.SetViewUp(*uu)
            cam.SetParallelScale(s0 + (s1 - s0) * t)
            vp.renderer.ResetCameraClippingRange()
            vp.render()
            if state["i"] >= n:
                timer.stop()
                self._anim = None
                if hasattr(vp, "_lod_end"):
                    vp._lod_end()

        if hasattr(vp, "_lod_begin"):
            vp._lod_begin()
        self._anim = timer
        timer.timeout.connect(step)
        timer.start()
        if frames <= 1:
            step()
