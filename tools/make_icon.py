"""ANCIENNE icône (remplacée le 09/12/2026 par le globe à anneau : atlas_fab/resources/atlas.png / .ico ;
illustration de l'écran de démarrage : atlas_fab/resources/splash.png). Ne plus lancer ce script : il écraserait
la nouvelle icône.

Génère l'icône d'Atlas-Fab : deux mains aux formes lisses, organiques, qui tiennent un globe en
suspension sans le toucher (le titan Atlas qui tient le monde ; le globe maillé = la modélisation 3D,
la courbe et ses points = l'édition). Thème violet de l'interface.

Les mains sont modelées comme de l'argile : silhouettes floutées puis seuillées (contours doux),
relief tiré d'une carte de distance, éclairage haut-gauche et reflet violet du globe.

    .venv\\Scripts\\python.exe tools\\make_icon.py            -> atlas_fab/resources/atlas.png + atlas.ico

Le raccourci du Bureau pointe vers une copie datée (atlas_app_AAAAMMJJhhmmss.ico) pour contourner le
cache d'icônes de Windows : après une retouche, recopier atlas.ico sous un nouveau nom et repointer.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPainterPathStroker, QPen, QPolygonF, QRadialGradient, QTransform)
from scipy import ndimage

S = 1024
OUT = Path(__file__).resolve().parents[1] / "atlas_fab" / "resources"
C = np.array([512.0, 480.0])     # centre du globe
GR = 165.0                       # rayon du globe


# ===================================================================== utilitaires
def icosphere(level: int):
    t = (1 + 5 ** 0.5) / 2
    v = [(-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t), (0, -1, -t), (0, 1, -t),
         (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1)]
    f = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2),
         (10, 7, 6), (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11),
         (6, 2, 10), (8, 6, 7), (9, 8, 1)]
    v = [np.array(p, float) / np.linalg.norm(p) for p in v]
    for _ in range(level):
        cache, nf = {}, []

        def mid(a, b):
            k = (min(a, b), max(a, b))
            if k not in cache:
                m = v[a] + v[b]
                v.append(m / np.linalg.norm(m))
                cache[k] = len(v) - 1
            return cache[k]
        for a, b, c in f:
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            nf += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        f = nf
    return np.array(v), np.array(f)


def rot(ax, ay):
    cx, sx, cy, sy = np.cos(ax), np.sin(ax), np.cos(ay), np.sin(ay)
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    return rx @ ry


def mix(c1, c2, t):
    t = float(np.clip(t, 0, 1))
    return QColor.fromRgbF(*(a + (b - a) * t for a, b in zip(c1.getRgbF()[:3], c2.getRgbF()[:3])))


def arc_pt(theta_deg, radius):
    """Point autour du globe ; angle écran (y vers le bas), 90° = sous le globe."""
    t = np.radians(theta_deg)
    return C + radius * np.array([np.cos(t), np.sin(t)])


# ===================================================================== modelage des mains
def stroke(points, width) -> QPainterPath:
    cl = QPainterPath(QPointF(*points[0]))
    for q in points[1:]:
        cl.lineTo(QPointF(*q))
    st = QPainterPathStroker()
    st.setWidth(width)
    st.setCapStyle(Qt.RoundCap)
    st.setJoinStyle(Qt.RoundJoin)
    return st.createStroke(cl)


def tapered(points, w0, w1, steps=6) -> QPainterPath:
    """Forme allongée qui s'affine de w0 à w1 (union de tronçons) : doigts, pouce, avant-bras."""
    pts = np.asarray(points, float)
    out = QPainterPath()
    n = len(pts)
    for k in range(steps):
        a, b = int(k * (n - 1) / steps), int((k + 1) * (n - 1) / steps)
        w = w0 + (w1 - w0) * (k + 0.5) / steps
        out = out.united(stroke(pts[a:b + 1], w))
    return out


def finger(theta0, theta1, r0, r1, w0, w1):
    """Doigt qui épouse le globe à distance (rayon r0 -> r1 : il s'enroule légèrement vers le globe)."""
    th = np.linspace(theta0, theta1, 40)
    s = np.linspace(0, 1, 40)
    rad = r0 + (r1 - r0) * s ** 1.5
    return tapered([arc_pt(t, r) for t, r in zip(th, rad)], w0, w1)


def lower_hand():
    """Main du dessous, paume tournée vers le globe, venant d'en bas à gauche.
    Éléments du fond vers l'avant (chaque élément porte une ombre sur les précédents)."""
    # Une seule masse lisse, sans doigts : la main forme un creux qui épouse le globe à distance
    # constante (bord intérieur = g), large à la paume, effilée au bout.
    g = GR + 30
    th = np.linspace(150, 8, 60)
    s = np.linspace(0, 1, 60)
    w = 150 - 92 * s ** 1.3                         # épaisseur : paume -> bout de la main
    r = g + w / 2 + 6 * np.sin(np.pi * s)           # léger galbe
    cup = QPainterPath()
    for k in range(len(th) - 1):                    # tronçons courts : épaisseur qui varie en continu
        cup = cup.united(stroke([arc_pt(th[k], r[k]), arc_pt(th[k + 1], r[k + 1])], (w[k] + w[k + 1]) / 2))
    # avant-bras dans le prolongement du talon de la main, vers le coin bas-gauche
    heel = arc_pt(150, r[0])
    arm = tapered([heel, heel + np.array([-70, 120]), heel + np.array([-200, 330]), heel + np.array([-300, 470])],
                  140, 160, 3)
    return [("arm", cup.united(arm))]


def rasterize(path: QPainterPath) -> np.ndarray:
    img = QImage(S, S, QImage.Format_Grayscale8)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.fillPath(path, QColor(255, 255, 255))
    p.end()
    buf = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(S, img.bytesPerLine())[:, :S]
    return buf.astype(np.float32) / 255


def clay(mask: np.ndarray, smooth=7.0):
    """Silhouette adoucie + relief (dôme) -> (alpha, normales)."""
    soft = ndimage.gaussian_filter(mask, smooth)
    alpha = np.clip((soft - 0.42) / 0.16, 0, 1)
    inside = alpha > 0.5
    d = ndimage.distance_transform_edt(inside)
    D = min(max(float(d.max()), 1.0), 70.0)
    dd = np.minimum(d, D)
    h = np.sqrt(np.clip(2 * D * dd - dd ** 2, 0, None))
    h = ndimage.gaussian_filter(h, 3.0)
    gy, gx = np.gradient(h)
    n = np.dstack([-gx, -gy, np.ones_like(h) * 1.4])
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    return alpha, n


_YY, _XX = np.mgrid[0:S, 0:S].astype(np.float32)


def shade(alpha, n, rgb):
    """Compose un élément « argile » sur l'image (numpy, float 0..1), avec son ombre portée."""
    L = np.array([-0.55, -0.62, 0.56])
    L /= np.linalg.norm(L)
    lam = np.clip((n * L).sum(2), 0, 1)
    H = L + np.array([0, 0, 1.0])
    H /= np.linalg.norm(H)
    spec = np.clip((n * H).sum(2), 0, 1) ** 40
    dg = np.hypot(_XX - C[0], _YY - C[1])
    toward = np.dstack([(C[0] - _XX) / (dg + 1e-6), (C[1] - _YY) / (dg + 1e-6), np.zeros_like(dg)])
    glow = np.clip((n * toward).sum(2), 0, 1) * np.exp(-np.clip(dg - GR, 0, None) / 110)
    dark, mid, light = np.array([0.20, 0.17, 0.40]), np.array([0.64, 0.60, 0.88]), np.array([0.96, 0.95, 1.0])
    t = (0.18 + 0.82 * lam)[..., None]
    col = np.where(t < 0.6, dark + (mid - dark) * (t / 0.6), mid + (light - mid) * ((t - 0.6) / 0.4))
    col = col + spec[..., None] * 0.35 + glow[..., None] * np.array([0.42, 0.30, 0.95]) * 0.55
    col = np.clip(col, 0, 1)
    sh = ndimage.shift(ndimage.gaussian_filter(alpha, 10), (16, 12), order=1)
    rgb *= (1 - 0.45 * sh)[..., None]
    rgb[:] = rgb * (1 - alpha[..., None]) + col * alpha[..., None]


# ===================================================================== rendu
def background() -> QImage:
    img = QImage(S, S, QImage.Format_ARGB32)
    img.fill(QColor("#121019"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, 0, S)
    g.setColorAt(0, QColor("#2E2950"))
    g.setColorAt(1, QColor("#121019"))
    p.fillRect(0, 0, S, S, g)
    halo = QRadialGradient(QPointF(*C), 420)
    halo.setColorAt(0, QColor(130, 112, 235, 150))
    halo.setColorAt(0.5, QColor(119, 104, 208, 50))
    halo.setColorAt(1, QColor(119, 104, 208, 0))
    p.fillRect(0, 0, S, S, QBrush(halo))
    p.end()
    return img


def qimage_to_rgb(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format_RGB888)
    buf = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(S, img.bytesPerLine())[:, :S * 3]
    return buf.reshape(S, S, 3).astype(np.float32) / 255


def rgb_to_qimage(rgb: np.ndarray) -> QImage:
    a = (np.clip(rgb, 0, 1) * 255).astype(np.uint8).copy()
    return QImage(a.data, S, S, S * 3, QImage.Format_RGB888).copy()


def draw_globe(p: QPainter):
    v, f = icosphere(2)
    w = v @ rot(np.radians(-16), np.radians(24)).T
    light = np.array([-0.5, 0.6, 0.62])
    light /= np.linalg.norm(light)
    bright, base, dark = QColor("#CFC6FF"), QColor("#6A5BC8"), QColor("#231B52")
    tri = w[f]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True)
    for i in np.argsort(tri[:, :, 2].mean(1)):
        if n[i, 2] <= 0:
            continue
        lam = max(float(n[i] @ light), 0.0)
        col = mix(dark, base, 0.15 + 1.25 * lam) if lam < 0.7 else mix(base, bright, (lam - 0.7) / 0.3 * 0.85)
        q = QPolygonF([QPointF(C[0] + GR * a[0], C[1] - GR * a[1]) for a in tri[i]])
        p.setBrush(col)
        p.setPen(QPen(QColor(238, 234, 251, 115), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolygon(q)

    def on_sphere(lon, lat):
        lo, la = np.radians(lon), np.radians(lat)
        return QPointF(C[0] + GR * 1.005 * np.cos(la) * np.sin(lo), C[1] - GR * 1.005 * np.sin(la))
    cur = [on_sphere(lo, 8 + 14 * np.sin(np.radians(lo * 1.6))) for lo in np.linspace(-70, 70, 120)]
    p.setPen(QPen(QColor("#FFE14D"), 8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPolyline(QPolygonF(cur))
    p.setPen(QPen(QColor("#1A1530"), 3.5))
    p.setBrush(QColor("white"))
    for k in (0, 40, 80, 119):
        p.drawEllipse(cur[k], 11, 11)


def render() -> QImage:
    rgb = qimage_to_rgb(background())
    flip = QTransform().translate(*C).rotate(180).translate(*(-C))   # main du dessus = rotation de 180°
    lower = lower_hand()
    upper = [(name, flip.map(path)) for name, path in lower]
    for hand in (upper, lower):
        for name, path in hand:
            alpha, n = clay(rasterize(path))
            if name == "arm":   # l'avant-bras se fond dans l'ombre vers le coin
                alpha *= np.clip((540 - np.hypot(_XX - C[0], _YY - C[1])) / 170, 0, 1)
            shade(alpha, n, rgb)
    img = rgb_to_qimage(rgb).convertToFormat(QImage.Format_ARGB32_Premultiplied)

    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    draw_globe(p)
    p.end()

    out = QImage(S, S, QImage.Format_ARGB32_Premultiplied)     # découpe en carré arrondi
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    card = QPainterPath()
    m = 40
    card.addRoundedRect(QRectF(m, m, S - 2 * m, S - 2 * m), 210, 210)
    p.setClipPath(card)
    p.drawImage(0, 0, img)
    p.setClipping(False)
    p.setPen(QPen(QColor(255, 255, 255, 30), 4))
    p.drawPath(card)
    p.end()
    return out


def main():
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841
    OUT.mkdir(parents=True, exist_ok=True)
    png = OUT / "atlas.png"
    render().save(str(png))
    from PIL import Image
    Image.open(png).convert("RGBA").save(
        OUT / "atlas.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)])
    print("icône ->", png)


if __name__ == "__main__":
    main()
