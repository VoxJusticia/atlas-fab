"""Opérations d'impression 3D (onglet Impression du ruban)."""
from __future__ import annotations

from ..core.printprep import hollow_with_holes
from .base import Operation, Param, register

register(Operation(
    "print_hollow", "Creuser avec trous de vidange…", "creusé", hollow_with_holes,
    [Param("wall", "Épaisseur de paroi", 2.0, 0.2, 100, 0.2, suffix=" mm",
           tip="Résine : 1,5 à 3 mm. Frittage poudre : 1 à 2 mm."),
     Param("holes", "Trous de vidange", 2, 0, 8, 1, decimals=0,
           tip="Percés verticalement dans le fond, aux points les plus bas de la cavité. 0 = cavité fermée."),
     Param("diameter", "Diamètre des trous", 3.0, 0.5, 50, 0.5, suffix=" mm"),
     Param("voxel", "Taille de voxel (0 = auto)", 0.0, 0.0, 100, 0.05, suffix=" mm",
           tip="Auto : ~300 voxels sur la plus grande dimension.")],
    menu="Impression",
    description="Évide la pièce (moins de matière, moins de temps, moins de déformation) et perce des trous "
                "pour vider la résine ou la poudre. À faire après l'orientation : les trous vont dans le fond.",
))
