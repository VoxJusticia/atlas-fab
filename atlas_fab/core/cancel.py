"""Arrêt d'un calcul demandé depuis l'interface (bouton « Arrêter » de la fenêtre de calcul).

Python ne peut pas tuer un thread : les longues boucles appellent `checkpoint()`, qui lève `Cancelled` si
l'utilisateur a demandé l'arrêt. Un calcul fait dans une bibliothèque C++ (remaillage…) ne s'arrête qu'à la
fin de l'appel en cours, mais son résultat est de toute façon ignoré. La conversion STEP, faite dans un
processus séparé, est arrêtée immédiatement."""
from __future__ import annotations

import threading


class Cancelled(Exception):
    """Calcul arrêté par l'utilisateur."""

    def __init__(self, msg: str = "Calcul arrêté."):
        super().__init__(msg)


_local = threading.local()


def set_token(event: threading.Event | None):
    _local.event = event


def cancelled() -> bool:
    ev = getattr(_local, "event", None)
    return ev is not None and ev.is_set()


def checkpoint():
    if cancelled():
        raise Cancelled()
