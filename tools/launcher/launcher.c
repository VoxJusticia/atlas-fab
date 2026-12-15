/* Atlas.exe : petit lanceur natif qui charge l'interpreteur Python du venv et execute "-m atlas_fab".
   Le processus s'appelle alors "Atlas" (Gestionnaire des taches, barre des taches) avec sa propre icone.
   A placer dans .venv\Scripts\ (pyvenv.cfg est lu par Python dans le dossier parent). */
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

#define BSLASH ((wchar_t)92)

typedef int (*PyMainFn)(int, wchar_t **);

static void fail(const wchar_t *msg) { MessageBoxW(NULL, msg, L"Atlas-Fab", MB_ICONERROR); }

static int is_space(wchar_t c) { return c == L' ' || c == L'\t' || c == L'\r' || c == L'\n'; }

int WINAPI wWinMain(HINSTANCE h, HINSTANCE p, PWSTR cmd, int show) {
    wchar_t exe[MAX_PATH], dir[MAX_PATH], cfg[MAX_PATH], root[MAX_PATH], home[MAX_PATH] = L"", line[1024];
    GetModuleFileNameW(NULL, exe, MAX_PATH);
    wcscpy(dir, exe);
    *wcsrchr(dir, BSLASH) = 0;                      /* .venv/Scripts */
    wcscpy(root, dir);
    *wcsrchr(root, BSLASH) = 0;                     /* .venv */
    swprintf(cfg, MAX_PATH, L"%ls%lcpyvenv.cfg", root, BSLASH);
    *wcsrchr(root, BSLASH) = 0;                     /* racine du projet */
    FILE *f = _wfopen(cfg, L"r, ccs=UTF-8");
    if (!f) { fail(L"pyvenv.cfg introuvable : Atlas.exe doit se trouver dans .venv/Scripts."); return 1; }
    while (fgetws(line, 1024, f)) {
        if (wcsncmp(line, L"home", 4) == 0) {
            wchar_t *v = wcschr(line, L'=');
            if (v) {
                v++;
                while (is_space(*v)) v++;
                wcsncpy(home, v, MAX_PATH - 1);
                size_t n = wcslen(home);
                while (n && is_space(home[n - 1])) home[--n] = 0;
            }
        }
    }
    fclose(f);
    if (!home[0]) { fail(L"Ligne 'home' absente de pyvenv.cfg."); return 1; }
    SetDllDirectoryW(home);
    AddDllDirectory(home);
    wchar_t pattern[MAX_PATH], dll[MAX_PATH];
    HMODULE py = NULL;
    WIN32_FIND_DATAW fd;
    swprintf(pattern, MAX_PATH, L"%ls%lcpython3??.dll", home, BSLASH);
    HANDLE fh = FindFirstFileW(pattern, &fd);
    if (fh != INVALID_HANDLE_VALUE) {
        swprintf(dll, MAX_PATH, L"%ls%lc%ls", home, BSLASH, fd.cFileName);
        FindClose(fh);
        py = LoadLibraryExW(dll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    }
    if (!py) { fail(L"Impossible de charger la DLL Python du venv."); return 1; }
    PyMainFn pymain = (PyMainFn)GetProcAddress(py, "Py_Main");
    if (!pymain) { fail(L"Py_Main introuvable."); return 1; }
    SetCurrentDirectoryW(root);
    int argc;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    wchar_t **a = (wchar_t **)calloc(argc + 3, sizeof(wchar_t *));
    a[0] = exe;
    a[1] = L"-m";
    a[2] = L"atlas_fab";
    for (int i = 1; i < argc; i++) a[i + 2] = argv[i];
    return pymain(argc + 2, a);
}
