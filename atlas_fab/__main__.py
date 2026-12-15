"""Lancement : l'écran de démarrage s'affiche d'abord (PySide6 seul), puis les bibliothèques lourdes
sont chargées étape par étape. `python -m atlas_fab [fichiers…]`, ou la commande `atlas-fab` une fois installé."""
import sys


def run() -> None:
    from PySide6.QtWidgets import QApplication

    from . import __version__
    from .log import setup as _setup_log
    from .splash import Splash, load_with_splash

    _setup_log(__version__)
    if sys.platform == "win32":      # icône propre dans la barre des tâches (sinon celle de Python)
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Atlas.Modeleur")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication.instance() or QApplication(sys.argv)
    splash = Splash(__version__)
    splash.show()
    app.processEvents()
    load_with_splash(splash)

    from .app import main
    main(splash)


if __name__ == "__main__":
    run()
