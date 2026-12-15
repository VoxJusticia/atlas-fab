# Cree / met a jour le raccourci Atlas-Fab du Bureau : icone + AppUserModelID identique a celui de l'appli
# ("Atlas.Modeleur"), pour que Windows associe la fenetre au raccourci (bonne icone dans la barre des taches).
#   powershell -ExecutionPolicy Bypass -File tools\set_shortcut.ps1 -Icon atlas_fab\resources\atlas_app_XXX.ico
param([string]$Icon = "atlas_fab\resources\atlas.ico")

$root = Split-Path -Parent $PSScriptRoot
$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Atlas-Fab.lnk"
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$exe = Join-Path $root ".venv\Scripts\Atlas.exe"   # lanceur natif (voir build_launcher.ps1)
if (Test-Path $exe) { $s.TargetPath = $exe; $s.Arguments = "" }
else { $s.TargetPath = Join-Path $root ".venv\Scripts\pythonw.exe"; $s.Arguments = "-m atlas_fab" }
$s.WorkingDirectory = $root
$s.IconLocation = (Join-Path $root $Icon) + ",0"
$s.Description = "Atlas-Fab - modeleur STL / STEP"
$s.Save()

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class AumidLink {
    [StructLayout(LayoutKind.Sequential, Pack = 4)]
    public struct PROPERTYKEY { public Guid fmtid; public uint pid; }
    [StructLayout(LayoutKind.Explicit)]
    public struct PROPVARIANT { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public IntPtr p; }
    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore {
        void GetCount(out uint c); void GetAt(uint i, out PROPERTYKEY k);
        void GetValue(ref PROPERTYKEY k, out PROPVARIANT v); void SetValue(ref PROPERTYKEY k, ref PROPVARIANT v);
        void Commit();
    }
    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
    static extern void SHGetPropertyStoreFromParsingName(string path, IntPtr bc, int flags, ref Guid iid,
        [MarshalAs(UnmanagedType.Interface)] out IPropertyStore store);
    public static void Set(string path, string id) {
        Guid iid = new Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99");
        IPropertyStore st;
        SHGetPropertyStoreFromParsingName(path, IntPtr.Zero, 2, ref iid, out st);
        PROPERTYKEY k = new PROPERTYKEY { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
        PROPVARIANT v = new PROPVARIANT { vt = 31, p = Marshal.StringToCoTaskMemUni(id) };
        st.SetValue(ref k, ref v);
        st.Commit();
        Marshal.FreeCoTaskMem(v.p);
        Marshal.ReleaseComObject(st);
    }
}
"@
[AumidLink]::Set($lnk, "Atlas.Modeleur")
Write-Output "raccourci -> $lnk"
