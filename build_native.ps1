# Compile le module C++ d'Atlas et l'installe dans le venv.
# Prérequis (une fois) : Visual Studio Build Tools avec « Développement Desktop en C++ » :
#   winget install Microsoft.VisualStudio.2022.BuildTools --override "--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
Set-Location $PSScriptRoot
& .\.venv\Scripts\python.exe -m pip install --upgrade ./native
& .\.venv\Scripts\python.exe -c "import atlas_native; print('atlas_native OK')"
