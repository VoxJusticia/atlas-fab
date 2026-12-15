# Compile Atlas.exe (lanceur natif : nom "Atlas" dans le Gestionnaire des tâches, icone propre)
# et l'installe dans .venv\Scripts. Prerequis : MinGW-w64 (gcc + windres), p. ex. MSYS2 ucrt64.
#   powershell -ExecutionPolicy Bypass -File tools\build_launcher.ps1
param([string]$Icon = "atlas_fab\resources\atlas.ico")
$root = Split-Path -Parent $PSScriptRoot
$src = Join-Path $PSScriptRoot "launcher"
$tmp = Join-Path $env:TEMP "atlas_launcher"
New-Item -ItemType Directory -Force $tmp | Out-Null
Copy-Item (Join-Path $root $Icon) (Join-Path $tmp "atlas.ico") -Force
Copy-Item (Join-Path $src "launcher.rc") $tmp -Force
Push-Location $tmp
windres launcher.rc -O coff -o launcher.res
if ($LASTEXITCODE) { Pop-Location; throw "windres a echoue" }
gcc -O2 -municode -mwindows -o Atlas.exe (Join-Path $src "launcher.c") launcher.res -lshell32
if ($LASTEXITCODE) { Pop-Location; throw "gcc a echoue" }
Pop-Location
Copy-Item (Join-Path $tmp "Atlas.exe") (Join-Path $root ".venv\Scripts\Atlas.exe") -Force
Write-Host "Atlas.exe installe dans .venv\Scripts"
