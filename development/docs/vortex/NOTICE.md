# Vortex Bridge notices

The original Bridge code is available under the [MIT license](LICENSE).
[Source repository](https://github.com/Vhodnoylogin/MO2-ApI-Bridge).
The extension uses the [Vortex 2.9.1 extension interface](https://github.com/Nexus-Mods/Vortex/tree/v2.9.1)
provided by the user's installation. This archive contains no copy of Vortex,
its games, game extensions or its JavaScript API package.

The executable dynamically links to the unmodified Windows x64 Qt Core
6.7.1 shared library from the Qt MSVC 2019 package, including its zlib
interface. Qt is copyright The Qt Company Ltd. and contributors. See
[GNU LGPL version 3](LICENSES/LGPL-3.0-only.txt) and
[GNU GPL version 3](LICENSES/GPL-3.0-only.txt). You may replace the DLL
with an interface-compatible build. Nothing in this package restricts
modifying the library or reverse engineering for debugging those modifications.

The release provides the unmodified [Qt Base source distribution](https://download.qt.io/archive/qt/6.7/6.7.1/submodules/qtbase-everywhere-src-6.7.1.tar.xz)
as a separate download beside this extension, `qtbase-everywhere-src-6.7.1.tar.xz`.
Its SHA-256 is `b7338da1bdccb4d861e714efffaa83f174dfe37e194916bfd7ec82279a6ace19`.
The link above also provides the exact copy directly from Qt. Keep access
to the source with the binary when redistributing. Installation needs
only the ZIP. See [Qt Core third-party notices](LICENSES/QtCore-ThirdParty.txt).

The worker uses file and reader constants generated at build time from the
[MIT reference readers](https://github.com/Vhodnoylogin/skyrim-autotest/tree/89cb7f04b64e154d04db3fc82c1ab5cacea35a3f/development/common/src/main/skyrim_autotest),
which share the same author and license. Neither Python nor a test client
is required at runtime.
