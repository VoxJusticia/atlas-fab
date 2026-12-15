"""Icônes (Material Design Icons via qtawesome : police vectorielle, nette à toute taille)."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtGui import QIcon

COLOR = "#d8d8de"
COLOR_ACTIVE = "#ffffff"
COLOR_DISABLED = "#6a6a70"

ICONS = {
    # fichier
    "new": "mdi6.file-outline", "open": "mdi6.folder-open-outline", "save": "mdi6.content-save-outline",
    "save_as": "mdi6.content-save-edit-outline", "import": "mdi6.import", "export_stl": "mdi6.export",
    "export_step": "mdi6.export-variant", "quit": "mdi6.exit-to-app",
    # édition
    "undo": "mdi6.undo", "redo": "mdi6.redo", "duplicate": "mdi6.content-copy", "delete": "mdi6.delete-outline",
    "bake": "mdi6.check-underline",
    # opérations
    "repair": "mdi6.wrench-outline", "fill_holes": "mdi6.circle-slice-8", "bridge": "mdi6.bridge", "add_vertex": "mdi6.vector-point-plus", "fold_clean": "mdi6.iron-outline", "smooth": "mdi6.blur",
    "remesh_uniform": "mdi6.grid", "refine": "mdi6.grid-large", "simplify": "mdi6.vector-polygon",
    "bool_union": "mdi6.set-all", "bool_difference": "mdi6.set-left", "bool_intersection": "mdi6.set-center",
    "thicken": "mdi6.layers-plus", "delete_faces": "mdi6.selection-remove", "extract_faces": "mdi6.selection-drag",
    # sélection
    "nav": "mdi6.rotate-3d-variant", "brush": "mdi6.brush-outline", "region": "mdi6.format-color-fill",
    "select_all": "mdi6.select-all", "select_none": "mdi6.select-off", "select_invert": "mdi6.select-inverse",
    "grow": "mdi6.plus-circle-outline", "shrink": "mdi6.minus-circle-outline",
    # vue
    "fit": "mdi6.fit-to-screen-outline", "view_top": "mdi6.arrow-down-bold-box-outline",
    "view_front": "mdi6.arrow-right-bold-box-outline", "view_side": "mdi6.arrow-left-bold-box-outline",
    "view_iso": "mdi6.cube-outline", "background": "mdi6.palette-outline", "section": "mdi6.box-cutter",
    "drop_z0": "mdi6.arrow-collapse-down", "center": "mdi6.image-filter-center-focus",
    "reset": "mdi6.restore", "curve": "mdi6.vector-curve", "measure": "mdi6.ruler", "graded_scale": "mdi6.stairs-down", "an_sections": "mdi6.layers-triple-outline", "an_interf": "mdi6.set-center", "an_dist": "mdi6.gradient-horizontal", "an_clear": "mdi6.eraser", "an_diag": "mdi6.stethoscope", "an_thick": "mdi6.arrow-expand-vertical", "an_shapes": "mdi6.shape-outline", "tool_measure": "mdi6.ruler", "symmetry": "mdi6.reflect-horizontal", "plane_cut": "mdi6.box-cutter", "thickness_blend": "mdi6.slope-downhill", "extend_to_plane": "mdi6.arrow-expand-horizontal", "transform_precise": "mdi6.axis-arrow-info", "align": "mdi6.vector-arrange-above", "align_points": "mdi6.vector-point", "align_holes": "mdi6.circle-double", "align_icp": "mdi6.vector-intersection", "curve_new": "mdi6.vector-polyline-plus",
    "curve_cut": "mdi6.scissors-cutting", "curve_tube": "mdi6.pipe", "curve_done": "mdi6.check", "marking": "mdi6.stamper", "offset": "mdi6.vector-difference-ab", "drill": "mdi6.screw-machine-flat-top", "color": "mdi6.palette-swatch-outline",
    # esquisse, congés, édition
    "sketch": "mdi6.pencil-ruler", "modify": "mdi6.pencil-outline", "rename": "mdi6.rename-box", "mouse": "mdi6.mouse", "settings": "mdi6.cog-outline", "an_compare": "mdi6.file-compare", "print_prep": "mdi6.printer-3d", "print_hollow": "mdi6.cube-off-outline", "export_mesh": "mdi6.printer-3d-nozzle-outline", "units": "mdi6.ruler", "help": "mdi6.help-circle-outline", "history": "mdi6.history", "preview": "mdi6.eye-outline", "reverse": "mdi6.swap-horizontal", "linked": "mdi6.vector-link", "move_by": "mdi6.arrow-all", "lay_flat": "mdi6.format-align-bottom", "along_normal": "mdi6.arrow-up-bold-outline", "scale": "mdi6.resize", "rotate": "mdi6.rotate-right", "subdivide": "mdi6.grid", "merge": "mdi6.call-merge", "pick_point": "mdi6.crosshairs-gps", "edit": "mdi6.vector-square-edit", "grab": "mdi6.cursor-move",
    "extrude": "mdi6.arrow-expand-up", "fillet": "mdi6.rounded-corner", "edit_mesh": "mdi6.vector-square-edit",
    "sk_select": "mdi6.cursor-default-outline", "sk_rect": "mdi6.rectangle-outline", "sk_circle": "mdi6.circle-outline",
    "sk_slot": "mdi6.pill", "sk_ngon": "mdi6.hexagon-outline", "sk_poly": "mdi6.vector-polyline",
    "sk_arc": "mdi6.vector-radius", "sk_arc3": "mdi6.vector-curve", "sk_point": "mdi6.circle-small",
    "cad": "mdi6.compass-outline", "cad_extrude": "mdi6.arrow-expand-up", "cad_pocket": "mdi6.arrow-collapse-down",
    "cad_revolve": "mdi6.rotate-3d", "cad_groove": "mdi6.rotate-left", "sketch_new": "mdi6.pencil-plus-outline",
    "move": "mdi6.cursor-move", "rotate": "mdi6.rotate-orbit", "disp_solid": "mdi6.cube",
    "disp_edges": "mdi6.cube-scan", "disp_wire": "mdi6.cube-outline", "disp_xray": "mdi6.opacity",
    "projection": "mdi6.angle-acute", "curve_ring": "mdi6.ring", "curve_extrude_zone": "mdi6.arrow-up-bold-box-outline",
    "curve_select_zone": "mdi6.select-marker", "step_bspline": "mdi6.chart-bell-curve-cumulative",
    "grid": "mdi6.grid-large", "bed": "mdi6.printer-3d-nozzle-heat-outline", "dims": "mdi6.ruler-square-compass",
    "viewcube": "mdi6.cube-scan", "tour": "mdi6.map-marker-path", "about": "mdi6.information-outline",
    "dim_keep": "mdi6.pin-outline", "mask": "mdi6.shield-outline", "quad_remesh": "mdi6.grid", "quad_subd": "mdi6.checkerboard",
    "slicer": "mdi6.open-in-app", "rectify": "mdi6.vector-difference", "library": "mdi6.shape-plus",
    "suppress": "mdi6.eye-off-outline", "up": "mdi6.arrow-up", "down": "mdi6.arrow-down", "sketch_edit": "mdi6.pencil-ruler",
    "sk_spline": "mdi6.vector-curve", "sk_ellipse": "mdi6.ellipse-outline", "sk_text": "mdi6.format-text",
    "sk_trim": "mdi6.content-cut", "sk_extend": "mdi6.arrow-collapse-right", "sk_offset": "mdi6.vector-difference-ab",
    "sk_mirror": "mdi6.flip-horizontal", "sk_pattern": "mdi6.dots-grid", "sk_chamfer": "mdi6.angle-acute",
    "sk_project": "mdi6.projector-screen-outline", "cad_part": "mdi6.cube-outline",
    "cad_hole": "mdi6.circle-double", "cad_fillet": "mdi6.vector-radius", "cad_chamfer": "mdi6.vector-polyline",
    "cad_shell": "mdi6.cube-off-outline", "cad_pattern": "mdi6.dots-grid", "cad_plane": "mdi6.layers-outline",
    "cad_vars": "mdi6.variable", "eye": "mdi6.eye-outline", "eye_off": "mdi6.eye-off-outline", "cad_dxf": "mdi6.vector-square-edit", "cad_mass": "mdi6.weight-kilogram",
    "cad_drawing": "mdi6.file-document-outline", "cad_asm": "mdi6.puzzle-outline", "cad_bom": "mdi6.format-list-numbered",
    "wizard": "mdi6.wizard-hat", "library_add": "mdi6.bookmark-plus-outline", "theme": "mdi6.theme-light-dark",
    "tolerance": "mdi6.tune-variant", "big_mesh": "mdi6.speedometer",
    "ed_vertex": "mdi6.vector-point", "ed_edge": "mdi6.vector-line", "ed_face": "mdi6.vector-triangle",
}


@lru_cache(maxsize=None)
def icon(key: str) -> QIcon:
    name = ICONS.get(key)
    if not name:
        return QIcon()
    try:
        import qtawesome as qta
        return qta.icon(name, color=COLOR, color_active=COLOR_ACTIVE, color_disabled=COLOR_DISABLED)
    except Exception:  # icône absente de la police : on n'empêche jamais l'appli de démarrer
        return QIcon()


def missing() -> list[str]:
    import qtawesome as qta
    bad = []
    for k, n in ICONS.items():
        try:
            qta.icon(n)
        except Exception:
            bad.append(f"{k}={n}")
    return bad
