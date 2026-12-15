"""Nombres au format français : espace fine insécable comme séparateur de milliers (4 402 triangles)."""


def nb(x) -> str:
    return f"{int(x):,}".replace(",", " ")
