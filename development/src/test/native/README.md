# Native Bridge compatibility probe

Test binaries only. Never ship these in the Python distribution. The two tools
read the selected profile and resolve Skyrim.esm when invoked. The installer
declines every archive. The loader tests plugin discovery, casts, invalid host
rejection, metadata and unloading without launching MO2. Real menu registration,
organizer access and shutdown still require a separate test in MO2.

Use an x64 Visual Studio Developer PowerShell (tested with MSVC 14.51.36231).
In a dedicated SDK directory place these dependencies:

* [UIBase v2.5.2](https://github.com/ModOrganizer2/modorganizer-uibase/tree/44201d70f7c1a6cda55da86458dc5b8b4665c47b)
  under uibase (plugin headers LGPL-3.0-or-later). The script generates the import
  library from the installed x64 DLL. It never installs or distributes UIBase.
* Extract [Qt Base 6.7.1 MSVC x64](https://download.qt.io/online/qtsdkrepository/windows_x86/desktop/qt6_671/qt.qt6.671.win64_msvc2019_64/6.7.1-0-202405161205qtbase-Windows-Windows_10_22H2-MSVC2019-Windows-Windows_10_22H2-X86_64.7z)
  directly into the SDK directory. SHA-256
  35727e2f8836e5e2c6b060e1b8a6f2cf107ada1355a18645e62674633a27c6dd.
  Use Core, Gui and Widgets dynamically (LGPL-3.0 option). Runtime DLLs
  come from the target MO2. No Qt binaries are copied to the output.

Run from repository root in a clean target/native directory:

    ./development/tools/native_probe.ps1 -Sdk 'D:\path\sdk' -Mo2 'D:\path\MO2'

The probe targets MO2 2.5.2 only. Exit code zero from load.exe means the
three plugin identities loaded and unloaded in a standalone Qt process.

The build also compiles plugins.exe to check the native saved-profile state
calculation. Pass -Python with the reference CPython executable (tested with
3.12) to generate its Unicode case-folding table at build time. Neither the
probe DLLs nor plugins.exe link Python. Set PATH to include the MO2 root and
its dlls directory, then run with the same reference Python:

    python -B -I development/src/test/native/compare_plugins.py target/native/plugins.exe 'D:\path\MO2'

The test reads installed Research and saved profiles. Python supplies parsed
documents and expected rows. C++ independently merges the lists and classifies
each plugin. No profile writes or live VFS calls are made.
