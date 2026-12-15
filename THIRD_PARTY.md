# Bibliothèques tierces

Atlas-Fab s'appuie sur les bibliothèques suivantes, installées par `pip` (aucune n'est copiée dans ce dépôt).
Chacune reste soumise à sa propre licence.

| Bibliothèque | Licence | Rôle dans Atlas-Fab |
|---|---|---|
| [Qt for Python (PySide6)](https://www.qt.io/qt-for-python) | LGPL v3 | interface |
| [VTK](https://vtk.org) | BSD 3 clauses | rendu 3D |
| [PyVista](https://pyvista.org) / pyvistaqt | MIT | vue 3D |
| [NumPy](https://numpy.org), [SciPy](https://scipy.org) | BSD 3 clauses | calcul |
| [Manifold](https://github.com/elalish/manifold) | Apache 2.0 | booléens exacts, coupes |
| [trimesh](https://trimesh.org) | MIT | maillages, formats |
| [PyMeshLab](https://github.com/cnr-isti-vclab/PyMeshLab) (MeshLab) | **GPL v3** | réparation, remaillage, quadrangles |
| [OpenCASCADE](https://dev.opencascade.org) via [cadquery-ocp](https://github.com/CadQuery/OCP) | LGPL v2.1 + exception / Apache 2.0 | STEP, solides exacts, CAO |
| [QtAwesome](https://github.com/spyder-ide/qtawesome) + Material Design Icons | MIT / Apache 2.0 | icônes |
| [ContourPy](https://github.com/contourpy/contourpy) | BSD 3 clauses | contours |
| [CuPy](https://cupy.dev) (facultatif) | MIT | calcul sur carte graphique NVIDIA |

PyMeshLab étant sous GPL v3, Atlas-Fab est lui aussi distribué sous GPL v3.
Le lanceur Windows (`tools/launcher/`) et les algorithmes C++ (`native/`) sont écrits pour Atlas-Fab, sous la
même licence.
