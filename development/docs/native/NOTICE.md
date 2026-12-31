# Native build notices

Bridge and Research are MIT-licensed. See LICENSE in this directory.
The Windows x64 build dynamically uses the following libraries from the
user's [MO2 2.5.2 installation](https://github.com/ModOrganizer2/modorganizer/releases/tag/v2.5.2).

- [Qt Base 6.7.1](https://code.qt.io/cgit/qt/qtbase.git/tree/?h=v6.7.1),
  Core, Gui, Widgets, Network and Concurrent. Research uses the zlib
  interface exported by Qt Core.
- [Mod Organizer UIBase 2.5.2](https://github.com/ModOrganizer2/modorganizer-uibase/tree/44201d70f7c1a6cda55da86458dc5b8b4665c47b)
  for the MO2 plugin interfaces.

These libraries are separately distributed. See their source and
[LGPL v3 terms](https://www.gnu.org/licenses/lgpl-3.0.html).
The archives contain no Qt or UIBase binaries. Users can replace the shared
libraries with compatible builds. Nothing here restricts debugging such
modifications.

The Research build checks the shared MO2 data conventions and generates
constants from the [MIT-licensed reference readers](https://github.com/Vhodnoylogin/skyrim-autotest/tree/89cb7f04b64e154d04db3fc82c1ab5cacea35a3f/development/common/src/main/skyrim_autotest).
Both projects use the same copyright and license text. No external testing
client is required. The optional [7-Zip](https://www.7-zip.org/) console tool
for archive operations is installed separately.
