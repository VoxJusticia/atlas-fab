"""Marquage : image en niveaux de gris (PNG, texte, logo) gravée ou embossée sur la surface.

Convention : blanc = surface intacte, noir = profondeur maximale, gris = profondeur intermédiaire.

Principe : décalque projeté. L'image est posée sur un plan (centre, axes droite/haut, direction de
projection), la zone concernée est raffinée à la finesse demandée, puis chaque sommet est déplacé
le long de sa normale. Aucune face n'est ajoutée ni retirée : la pièce reste fermée.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pymeshlab as ml

from ..core.mesh import Mesh
from ..fmt import nb

MAX_FACES = 4_000_000


@dataclass
class Decal:
    center: np.ndarray     # point sur la surface (monde)
    right: np.ndarray      # axe horizontal de l'image (unitaire)
    up: np.ndarray         # axe vertical de l'image (unitaire)
    normal: np.ndarray     # normale du plan, vers l'extérieur de la surface (unitaire)


def make_decal(center, normal, up_hint, rotation_deg: float = 0.0, offset=(0.0, 0.0)) -> Decal:
    n = np.asarray(normal, float)
    n /= np.linalg.norm(n)
    up = np.asarray(up_hint, float)
    up = up - (up @ n) * n
    if np.linalg.norm(up) < 1e-6:
        up = np.cross(n, [1, 0, 0]) if abs(n[0]) < 0.9 else np.cross(n, [0, 1, 0])
    up /= np.linalg.norm(up)
    right = np.cross(up, n)
    a = np.radians(rotation_deg)
    r2 = np.cos(a) * right + np.sin(a) * up
    u2 = -np.sin(a) * right + np.cos(a) * up
    c = np.asarray(center, float) + offset[0] * r2 + offset[1] * u2
    return Decal(c, r2, u2, n)


# ================================================================= image
def sample(img: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Lecture bilinéaire. img (H, W) dans [0,1] (1 = blanc). u, v dans [0,1] (v = 0 en haut)."""
    h, w = img.shape
    x = np.clip(u * (w - 1), 0, w - 1)
    y = np.clip(v * (h - 1), 0, h - 1)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
    fx, fy = x - x0, y - y0
    top = img[y0, x0] * (1 - fx) + img[y0, x1] * fx
    bot = img[y1, x0] * (1 - fx) + img[y1, x1] * fx
    return top * (1 - fy) + bot * fy


def image_value(img: np.ndarray, pu: np.ndarray, pv: np.ndarray, width: float, height: float,
                repeat: bool, gap: float) -> np.ndarray:
    """Valeur de gris aux coordonnées du plan (mm, origine au centre de l'image). Hors image : blanc."""
    if repeat:
        tw, th = width + gap, height + gap
        lu = np.mod(pu + width / 2, tw)
        lv = np.mod(-pv + height / 2, th)
        inside = (lu <= width) & (lv <= height)
    else:
        lu = pu + width / 2
        lv = -pv + height / 2
        inside = (lu >= 0) & (lu <= width) & (lv >= 0) & (lv <= height)
    out = np.ones_like(pu)
    if inside.any():
        out[inside] = sample(img, lu[inside] / width, lv[inside] / height)
    return out


# ================================================================= zone
def _vertex_normals(v, f):
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    vn = np.zeros_like(v)
    for k in range(3):
        np.add.at(vn, f[:, k], fn)
    ln = np.linalg.norm(vn, axis=1, keepdims=True)
    ln[ln == 0] = 1
    return vn / ln


def _face_zone(mesh: Mesh, decal: Decal, width: float, height: float, repeat: bool,
               selection: np.ndarray | None, margin: float) -> np.ndarray:
    v, f = mesh.vertices, mesh.faces
    c = v[f].mean(axis=1)
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    front = fn @ decal.normal > 0  # faces tournées vers le décalque (pas le dos de la pièce)
    zone = front if selection is None else (selection & front)
    if not repeat:
        # chevauchement (boîte englobante du triangle dans le plan de l'image) : marche aussi avec
        # de grands triangles dont aucun sommet ni centre ne tombe dans l'image
        d = v[f] - decal.center                     # (M, 3, 3)
        pu, pv = d @ decal.right, d @ decal.up      # (M, 3)
        zone &= (pu.max(1) >= -width / 2 - margin) & (pu.min(1) <= width / 2 + margin)
        zone &= (pv.max(1) >= -height / 2 - margin) & (pv.min(1) <= height / 2 + margin)
        # seulement la couche de surface proche du centre (pas une paroi plus loin derrière)
        depth = (c - decal.center) @ decal.normal
        zone &= np.abs(depth) <= max(width, height)
    return zone


def _refine(mesh: Mesh, zone: np.ndarray, target: float, max_iter: int = 12):
    """Subdivise les faces de la zone jusqu'à des arêtes <= target. Renvoie (maillage, zone).

    MeshLab propage la sélection aux faces créées : tout reste dans une seule session, sans
    recalcul de correspondance entre anciennes et nouvelles faces.
    """
    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(vertex_matrix=mesh.vertices, face_matrix=mesh.faces.astype(np.int32),
                        f_scalar_array=zone.astype(float)))
    ms.compute_selection_by_condition_per_face(condselect="(fq > 0.5)")
    prev = -1
    for _ in range(max_iter):
        m = ms.current_mesh()
        n = m.face_number()
        if n == prev:
            break
        sel = m.face_selection_array()
        v, f = m.vertex_matrix(), m.face_matrix()[sel]
        if len(f) == 0:
            break
        e = np.stack([np.linalg.norm(v[f[:, i]] - v[f[:, (i + 1) % 3]], axis=1) for i in range(3)], 1)
        if np.median(e.max(1)) <= target * 1.05 and e.max() <= target * 2.5:
            break
        if n + 3 * len(f) > MAX_FACES:
            raise ValueError(f"La finesse demandée dépasserait {nb(MAX_FACES)} triangles. "
                             "Augmentez la finesse (valeur plus grande) ou réduisez la zone.".replace(",", " "))
        prev = n
        ms.meshing_surface_subdivision_midpoint(iterations=1, threshold=ml.PureValue(float(target)), selected=True)
    m = ms.current_mesh()
    return Mesh(m.vertex_matrix(), m.face_matrix()), m.face_selection_array().astype(bool)


# ================================================================= opération
def mark(mesh: Mesh, image: np.ndarray, decal: Decal, width: float, depth: float = 0.5,
         mode: str = "Graver", invert: bool = False, repeat: bool = False, gap: float = 2.0,
         resolution: float = 0.2, selection: np.ndarray | None = None, simplify: float = -1.0) -> Mesh:
    """simplify : écart max toléré pour alléger le résultat (-1 = auto, résolution / 20 ≤ 0,01 mm ; 0 = non)."""
    if image is None or image.size == 0:
        raise ValueError("Aucune image.")
    if repeat and selection is None:
        raise ValueError("La répétition du motif demande une zone : sélectionnez d'abord des faces "
                         "(zone lisse, pinceau, ou découpe selon une courbe).")
    h_px, w_px = image.shape
    width = float(width)
    height = width * h_px / w_px
    img = 1.0 - image if invert else image

    zone = _face_zone(mesh, decal, width, height, repeat, selection, margin=2 * resolution)
    if not zone.any():
        raise ValueError("Le marquage ne touche aucune face visible. Vérifiez la position "
                         "(centre de la vue ou sélection) et la taille.")
    work, wzone = _refine(mesh, zone, float(resolution))

    v, f = work.vertices.copy(), work.faces
    vn = _vertex_normals(v, f)
    vz = np.zeros(len(v), bool)
    vz[f[wzone].reshape(-1)] = True
    d = v[vz] - decal.center
    gray = image_value(img, d @ decal.right, d @ decal.up, width, height, repeat, float(gap))
    amount = (1.0 - np.clip(gray, 0, 1)) * float(depth)
    sign = -1.0 if mode == "Graver" else 1.0
    v[vz] += vn[vz] * (sign * amount)[:, None]
    out = Mesh(v, f)
    tol = min(0.01, float(resolution) / 20) if simplify < 0 else float(simplify)
    if tol > 0:   # les zones planes raffinées pour l'image n'ont plus besoin de tous leurs triangles
        try:
            s = Mesh.from_manifold(out.to_manifold().as_original().simplify(tol))
            if s.n_faces > 0 and abs(s.volume() - out.volume()) <= 1e-3 * abs(out.volume()) + 1e-6:
                out = s
        except Exception:  # noqa: BLE001 - surface déformée non acceptée par Manifold : on garde tel quel
            pass
    return out


# ================================================================= marquage traversant
def image_outline(img: np.ndarray, width: float, threshold: float = 0.5, simplify: float = 0.0):
    """Zones sombres (gris < seuil) -> CrossSection Manifold en mm, centrée (u vers la droite, v vers le haut).

    Contours par carrés marchants sur les niveaux de gris (bords interpolés : un texte lissé donne des
    contours nets, pas des escaliers de pixels). Les trous (intérieur d'un « O ») sont conservés.
    """
    import contourpy
    import manifold3d as m3

    h, w = img.shape
    height = width * h / w
    z = np.pad(img.astype(float), 1, constant_values=1.0)   # bord blanc : contours toujours fermés
    gen = contourpy.contour_generator(z=z, line_type=contourpy.LineType.Separate)
    polys = []
    for ln in gen.lines(float(threshold)):
        if len(ln) < 4:
            continue
        col, row = ln[:, 0] - 1, ln[:, 1] - 1
        u = (col + 0.5) / w * width - width / 2
        v = height / 2 - (row + 0.5) / h * height
        polys.append(np.column_stack([u, v])[:-1])
    cs = m3.CrossSection(polys, m3.FillRule.EvenOdd) if polys else m3.CrossSection()
    if simplify > 0 and not cs.is_empty():
        cs = cs.simplify(simplify)
    return cs, height


def mark_through(mesh: Mesh, image: np.ndarray, decal: Decal, width: float, depth: float = 0.0,
                 invert: bool = False, repeat: bool = False, gap: float = 2.0, threshold: float = 0.5,
                 resolution: float = 0.2, selection: np.ndarray | None = None) -> Mesh:
    """Perce la pièce là où l'image est sombre : prisme du contour projeté selon la normale du
    décalque, retiré par booléen (résultat exact et fermé).

    depth = profondeur du perçage depuis la surface (0 = traverse toute la pièce).
    """
    import manifold3d as m3

    if image is None or image.size == 0:
        raise ValueError("Aucune image.")
    if repeat and selection is None:
        raise ValueError("La répétition du motif demande une zone : sélectionnez d'abord des faces.")
    img = 1.0 - image if invert else image
    width = float(width)
    cs, height = image_outline(img, width, threshold, simplify=float(resolution) / 10)
    if cs.is_empty():
        raise ValueError("Aucune zone plus sombre que le seuil : rien à percer. Baissez ou montez le seuil, "
                         "ou cochez « Inverser ».")

    v = mesh.vertices
    d = v - decal.center
    pu, pv, ph = d @ decal.right, d @ decal.up, d @ decal.normal
    if repeat:   # pavage sur l'étendue de la sélection (dans le plan de l'image)
        vs = np.unique(mesh.faces[selection].reshape(-1))
        u0, u1, v0, v1 = pu[vs].min(), pu[vs].max(), pv[vs].min(), pv[vs].max()
        tw, th = width + gap, height + gap
        tiles = [cs.translate((i * tw, -j * th))
                 for i in range(int(np.floor((u0 + width / 2) / tw)) - 1, int(np.ceil((u1 + width / 2) / tw)) + 1)
                 for j in range(int(np.floor((-v1 + height / 2) / th)) - 1, int(np.ceil((-v0 + height / 2) / th)) + 1)]
        seam = 0.75 * width / img.shape[1]       # contours d'une tuile à ~½ pixel de son bord : on referme
        cs = m3.CrossSection.batch_boolean(tiles, m3.OpType.Add).offset(seam, m3.JoinType.Miter) \
            .offset(-seam, m3.JoinType.Miter)
        cs = cs ^ m3.CrossSection.square((u1 - u0, v1 - v0)).translate((u0, v0))
        if cs.is_empty():
            raise ValueError("Le motif répété ne tombe pas dans la sélection.")
    if selection is not None and selection.any():
        # limite exacte à la zone (sélection, intérieur d'une courbe) : ombre des faces de la zone dans le plan
        f = mesh.faces[selection]
        fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]) @ decal.normal
        f = f[fn > 0]
        tri = np.stack([pu[f], pv[f]], axis=-1)                       # (M, 3, 2)
        area = (tri[:, 1, 0] - tri[:, 0, 0]) * (tri[:, 2, 1] - tri[:, 0, 1]) -             (tri[:, 2, 0] - tri[:, 0, 0]) * (tri[:, 1, 1] - tri[:, 0, 1])
        tri = tri[area > 1e-12]
        if len(tri):
            zone2d = m3.CrossSection([t for t in tri], m3.FillRule.Positive)
            cs = cs ^ zone2d.offset(1e-4, m3.JoinType.Miter)
            if cs.is_empty():
                raise ValueError("Le motif ne tombe pas dans la zone choisie.")
    (bu0, bv0), (bu1, bv1) = cs.bounds()[:2], cs.bounds()[2:]
    foot = (pu >= bu0) & (pu <= bu1) & (pv >= bv0) & (pv <= bv1)
    if not foot.any():
        foot = np.ones(len(v), bool)
    top = float(ph[foot].max()) + 1.0           # au-dessus de la surface sous le motif
    bottom = float(ph.min()) - 1.0 if depth <= 0 else -float(depth)
    if top <= bottom:
        raise ValueError("Profondeur de perçage invalide.")
    prism = cs.extrude(top - bottom).translate((0, 0, bottom))
    mat = np.column_stack([decal.right, decal.up, decal.normal, decal.center])
    prism = prism.transform(mat)
    out = mesh.to_manifold() - prism
    res = Mesh.from_manifold(out)
    if res.n_faces == 0:
        raise ValueError("Le perçage a supprimé toute la pièce.")
    if abs(res.volume() - mesh.volume()) < 1e-9:
        raise ValueError("Le perçage ne touche pas la pièce : vérifiez la position et la taille.")
    return res


# ================================================================= aperçu
def preview_polylines(mesh: Mesh, image: np.ndarray, decal: Decal, width: float, invert: bool = False,
                      repeat: bool = False, gap: float = 2.0, selection: np.ndarray | None = None,
                      threshold: float = 0.5, max_points: int = 60_000):
    """Contours de l'image (zones sombres) posés sur la surface, pour l'aperçu dans la vue 3D.

    Renvoie (lignes, cadre) : listes de polylignes (N, 3) déjà sur la pièce, légèrement soulevées.
    `cadre` = bord de l'image (une fois) ou de la zone pavée (répétition)."""
    import manifold3d as m3
    img = 1.0 - image if invert else image
    width = float(width)
    cs, height = image_outline(img, width, threshold, simplify=width / 500)
    v, f = mesh.vertices, mesh.faces
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    ok_face = fn @ decal.normal > 0
    if selection is not None:
        ok_face &= selection
    d = v - decal.center
    pu, pv = d @ decal.right, d @ decal.up
    if repeat:
        if selection is None or not selection.any():
            return [], []
        vs = np.unique(f[selection].reshape(-1))
        u0, u1, v0, v1 = pu[vs].min(), pu[vs].max(), pv[vs].min(), pv[vs].max()
        tw, th = width + gap, height + gap
        tiles = [cs.translate((i * tw, -j * th))
                 for i in range(int(np.floor((u0 + width / 2) / tw)) - 1, int(np.ceil((u1 + width / 2) / tw)) + 1)
                 for j in range(int(np.floor((-v1 + height / 2) / th)) - 1, int(np.ceil((-v0 + height / 2) / th)) + 1)]
        if len(tiles) > 400:
            tiles = tiles[:400]
        if tiles:   # mêmes coutures refermées que pour le perçage
            seam = 0.75 * width / img.shape[1]
            cs = m3.CrossSection.batch_boolean(tiles, m3.OpType.Add).offset(seam, m3.JoinType.Miter)                 .offset(-seam, m3.JoinType.Miter)
        cs = cs ^ m3.CrossSection.square((u1 - u0, v1 - v0)).translate((u0, v0))
        frame2d = []
    else:
        w2, h2 = width / 2, height / 2
        frame2d = [np.array([[-w2, -h2], [w2, -h2], [w2, h2], [-w2, h2], [-w2, -h2]])]
    polys = [np.vstack([p, p[:1]]) for p in cs.to_polygons() if len(p) >= 3]
    # densifier (le contour suit la courbure de la pièce), budget de points borné
    total = sum(float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) for p in polys + frame2d) or 1.0
    step = max(total / max_points, width / 400)

    def dens(p):
        seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
        out = [p[:1]]
        for a, b, L in zip(p[:-1], p[1:], seg):
            n = max(1, int(np.ceil(L / step)))
            t = np.linspace(0, 1, n + 1)[1:, None]
            out.append(a + (b - a) * t)
        return np.vstack(out)

    from ..core.curves import projector_for
    pr = projector_for(mesh)
    lift = max(width, height) * 0.004
    reach = max(width, height)

    def to_surface(group):
        if not group:
            return []
        dd = [dens(p) for p in group]
        cnt = np.cumsum([0] + [len(q) for q in dd])
        uv = np.vstack(dd)
        p3 = decal.center + uv[:, :1] * decal.right + uv[:, 1:2] * decal.up
        # rayon le long de la normale du décalque : point de la surface le plus proche du rayon
        q, face, n = pr.project(p3)
        good = ok_face[face] & (np.abs((q - p3) @ decal.normal) <= reach) &             (np.linalg.norm((q - p3) - ((q - p3) @ decal.normal)[:, None] * decal.normal, axis=1)
             <= max(reach * 0.01, 1e-3))
        q = q + n * lift
        res = []
        for k in range(len(dd)):
            a, b = cnt[k], cnt[k + 1]
            seg_ok = good[a:b]
            start = None
            for i in range(b - a + 1):
                inside = i < b - a and seg_ok[i]
                if inside and start is None:
                    start = i
                elif not inside and start is not None:
                    piece = q[a + start:a + i]
                    if i - start >= 2 and np.linalg.norm(np.diff(piece, axis=0), axis=1).sum() >= 0.04 * width:
                        res.append(piece)        # (miettes sur le bord de la zone ignorées)
                    start = None
        return res

    return to_surface(polys), to_surface(frame2d)


# ================================================================= texte -> image
def text_image(text: str, family: str = "Arial", bold: bool = True, px_height: int = 256):
    """Rend un texte en image (noir sur blanc), recadrée au plus juste. Appeler depuis le thread GUI."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QFont, QFontMetrics, QImage, QPainter

    lines = text.split("\n") or [""]
    font = QFont(family)
    font.setPixelSize(px_height)
    font.setBold(bold)
    fm = QFontMetrics(font)
    w = max(fm.horizontalAdvance(l) for l in lines) + px_height
    h = fm.height() * len(lines) + px_height // 2
    img = QImage(w, h, QImage.Format_Grayscale8)
    img.fill(255)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setFont(font)
    p.setPen(Qt.black)
    p.drawText(QRect(0, 0, w, h), Qt.AlignCenter, text)
    p.end()
    arr = qimage_gray(img)
    return crop(arr)


def qimage_rgb(img) -> np.ndarray:
    """QImage -> tableau (H, W, 3) dans [0,1], transparence composée sur fond blanc."""
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    buf = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.sizeInBytes())
    arr = buf.reshape(h, img.bytesPerLine())[:, : w * 4].reshape(h, w, 4).astype(np.float32) / 255
    rgb, a = arr[..., :3], arr[..., 3:4]
    return (rgb * a + (1 - a)).astype(np.float32)


def luminance(rgb: np.ndarray) -> np.ndarray:
    return (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]).astype(np.float32)


def load_rgb(path: str) -> np.ndarray:
    from PySide6.QtGui import QImage
    img = QImage(path)
    if img.isNull():
        raise ValueError(f"Image illisible : {path}")
    return qimage_rgb(img)


def qimage_gray(img) -> np.ndarray:
    """QImage -> tableau (H, W) dans [0,1], transparence composée sur fond blanc."""
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h = img.width(), img.height()
    buf = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.sizeInBytes())
    arr = buf.reshape(h, img.bytesPerLine())[:, : w * 4].reshape(h, w, 4).astype(np.float32) / 255
    rgb, a = arr[..., :3], arr[..., 3:4]
    rgb = rgb * a + (1 - a)  # transparent = blanc = pas de marquage
    return (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]).astype(np.float32)


def load_image(path: str) -> np.ndarray:
    from PySide6.QtGui import QImage
    img = QImage(path)
    if img.isNull():
        raise ValueError(f"Image illisible : {path}")
    return qimage_gray(img)


def crop(arr: np.ndarray, margin_px: int = 2) -> np.ndarray:
    """Recadre sur la partie non blanche (marche aussi pour une image couleur H × W × 3)."""
    dark = np.where((arr.min(axis=2) if arr.ndim == 3 else arr) < 0.98)
    if len(dark[0]) == 0:
        return arr
    y0, y1 = max(dark[0].min() - margin_px, 0), min(dark[0].max() + margin_px + 1, arr.shape[0])
    x0, x1 = max(dark[1].min() - margin_px, 0), min(dark[1].max() + margin_px + 1, arr.shape[1])
    return arr[y0:y1, x0:x1]


# ================================================================= traitement de l'image
TREATMENTS = ["Niveaux de gris (contraste auto)", "Image telle quelle", "Bords détectés → noir et blanc"]


def auto_gray(gray: np.ndarray) -> np.ndarray:
    """Niveaux de gris étirés : le 1 % le plus sombre devient noir, le 1 % le plus clair blanc
    (une photo couleur terne donne alors toute la plage de profondeur)."""
    g = np.asarray(gray, np.float32)
    lo, hi = np.percentile(g, (1, 99))
    if hi - lo < 1e-3:
        return g
    return np.clip((g - lo) / (hi - lo), 0, 1).astype(np.float32)


def edges_bw(img: np.ndarray, line_px: float = 2.0, sensitivity: float = 0.5) -> np.ndarray:
    """Détection des bords (Canny : lissage, gradient de Sobel, amincissement, hystérésis) ->
    image purement noir et blanc : traits noirs d'environ `line_px` pixels sur fond blanc.
    `img` en niveaux de gris (H, W) ou en couleur (H, W, 3) : en couleur, le gradient est le plus fort des
    trois canaux, si bien que deux couleurs de même luminosité (rouge / bleu) restent séparées.
    sensitivity 0..1 : plus haut = plus de bords (détails faibles, texture)."""
    from scipy import ndimage as ndi
    a = np.asarray(img, np.float32)
    sigma = max(1.0, min(a.shape[:2]) / 300)
    # bords prolongés (pas de cadre artificiel autour d'une photo) ; un logo sur fond blanc garde son
    # contour extérieur car treat_image recadre en laissant quelques pixels blancs autour
    m = int(np.ceil(float(line_px) / 2 + 3 * sigma + 2))
    a = np.pad(a, ((m, m), (m, m)) + (((0, 0),) if a.ndim == 3 else ()), mode="edge")
    chans = [a[..., c] for c in range(a.shape[2])] if a.ndim == 3 else [a]
    h, w = chans[0].shape
    gx = np.zeros((h, w), np.float32)
    gy = np.zeros((h, w), np.float32)
    mag = np.zeros((h, w), np.float32)
    for c in chans:
        sm = ndi.gaussian_filter(c, sigma)
        cx, cy = ndi.sobel(sm, 1), ndi.sobel(sm, 0)
        m = np.hypot(cx, cy)
        better = m > mag
        gx[better], gy[better], mag[better] = cx[better], cy[better], m[better]
    top = float(np.percentile(mag, 99.7))
    if top <= 1e-4:
        return np.ones((h, w), np.float32)
    # amincissement : garder les maxima locaux dans la direction du gradient (4 directions)
    ang = (np.rad2deg(np.arctan2(gy, gx)) + 180) % 180
    q = ((ang + 22.5) // 45).astype(int) % 4
    pad = np.pad(mag, 1)
    nb = {0: ((0, 1), (0, -1)), 1: ((1, 1), (-1, -1)), 2: ((1, 0), (-1, 0)), 3: ((1, -1), (-1, 1))}
    keep = np.zeros((h, w), bool)
    for k, ((a0, a1), (b0, b1)) in nb.items():
        n1 = pad[1 + a0:1 + a0 + h, 1 + a1:1 + a1 + w]
        n2 = pad[1 + b0:1 + b0 + h, 1 + b1:1 + b1 + w]
        keep |= (q == k) & (mag >= n1) & (mag > n2)
    # seuils relatifs aux bords les plus francs de l'image (pas au bruit) :
    # sensibilité 0 -> 60 % du gradient fort, 0,5 -> 30 %, 1 -> 8 %
    sens = float(np.clip(sensitivity, 0.0, 1.0))
    high = top * (0.60 * (1 - sens) ** 1.3 + 0.08 * sens)
    low = 0.45 * high
    strong, weak = keep & (mag >= high), keep & (mag >= low)
    lab, n = ndi.label(weak, np.ones((3, 3), bool))
    ok = np.zeros(n + 1, bool)
    ok[np.unique(lab[strong])] = True
    ok[0] = False
    edges = ok[lab]
    # retire les miettes (bruit) : traits de moins de ~1 % de la diagonale
    lab, n = ndi.label(edges, np.ones((3, 3), bool))
    if n:
        sizes = np.bincount(lab.ravel())
        small = sizes < max(4, 0.01 * np.hypot(h, w))
        small[0] = False
        edges &= ~small[lab]
    r = max(float(line_px) / 2 - 0.5, 0.0)
    if r > 0:
        k = int(np.ceil(r))
        yy, xx = np.mgrid[-k:k + 1, -k:k + 1]
        edges = ndi.binary_dilation(edges, (xx * xx + yy * yy) <= r * r + 0.25)
    return np.where(edges, 0.0, 1.0).astype(np.float32)


def treat_image(img: np.ndarray, treatment: str, width_mm: float = 30.0, line_mm: float = 0.6,
                sensitivity: float = 0.5) -> np.ndarray:
    """Image chargée (H, W) en gris ou (H, W, 3) en couleur, non recadrée -> image de marquage (H, W) [0, 1],
    recadrée sur sa partie utile."""
    if treatment == TREATMENTS[2]:
        img = crop(img, margin_px=3)
        px_per_mm = img.shape[1] / max(float(width_mm), 1e-6)
        e = edges_bw(img, max(1.0, line_mm * px_per_mm), sensitivity)
        return crop(e, margin_px=0)
    gray = crop(luminance(img) if img.ndim == 3 else np.asarray(img, np.float32), margin_px=0)
    if treatment == TREATMENTS[0]:
        return auto_gray(gray)
    return gray
