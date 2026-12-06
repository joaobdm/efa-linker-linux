# Third-party components in the release packages

The EFA Linker Manager source is MIT licensed. Bundled dependencies retain
their own licenses. The release includes the applicable license texts.

- Qt 6.11.2, PySide6 Essentials and Shiboken 6.11.2, supplied by The Qt
  Company and contributors, are used under LGPLv3. The source releases are
  available from [Qt](https://download.qt.io/archive/qt/6.11/6.11.2/single/)
  and [Qt for Python](https://download.qt.io/official_releases/QtForPython/).
- libusb is used under LGPL 2.1 or later. Windows uses the upstream
  [libusb 1.0.30 release](https://github.com/libusb/libusb/releases/tag/v1.0.30).
  The Ubuntu 22.04 build uses the distribution's
  [libusb 1.0 package](https://launchpad.net/ubuntu/jammy/+source/libusb-1.0).
- Windows USB setup runs the separate GPLv3-or-later `efa-winusb.exe`
  helper, built with [libwdi 1.5.1 source](https://github.com/pbatard/libwdi/tree/9b23b82a2dd1cbffc16d46c212f92c6bf8c0c602)
  and [Microsoft WDK 8 redistributables](https://go.microsoft.com/fwlink/p/?LinkID=253170).
  The [helper source](efa_winusb.c) and [build script](build.py) are
  included in this repository.
- CPython is [PSF licensed](https://docs.python.org/3/license.html).
  [Python sources](https://www.python.org/downloads/source/) are available
  from the Python Software Foundation. The Linux build may use the Ubuntu
  [Python package](https://launchpad.net/ubuntu/jammy/+source/python3.10).
- The FX1 binary links SDCC 4.6.0 startup and memory initialization routines
  by Erik Petrich and Sandeep Dutta under GPL-2.0-or-later with the SDCC linking
  exception. Corresponding sources are in the
  [SDCC distribution](https://sourceforge.net/projects/sdcc/files/sdcc/4.6.0/)
  under `device/lib/mcs51/crt*.asm` and `device/lib/_startup.c`.
  The [compiler manual](https://sdcc.sourceforge.net/doc/sdccman.pdf#page=9)
  explains the linking exception.
- The Linux package uses the
  [AppImage type 2 runtime](https://github.com/AppImage/type2-runtime)
  supplied by [appimagetool 1.9.1](https://github.com/AppImage/appimagetool/releases/tag/1.9.1).
- PyInstaller is used under its [bundling exception](https://pyinstaller.org/en/stable/license.html).
- The flag icons are in the public domain. [Flagpedia](https://flagpedia.net/download/icons)

## Rebuild or use modified libraries

The release tag contains the application source and build scripts. To rebuild
with a compatible modified Qt or libusb, install your modified Qt, PySide or
Shiboken wheels in the build environment and invoke `packaging/build.py`
with `--libusb` pointing to your compatible library as needed. The build
commands are in the repository README. You can run the rebuilt package directly.
For Linux, you can also extract the AppImage with `--appimage-extract`, replace
the compatible shared libraries in `squashfs-root/usr/bin/_internal` and run
`squashfs-root/AppRun`.
