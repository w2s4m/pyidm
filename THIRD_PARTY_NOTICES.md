# Third-party notices

PyIDM's own code (`idm.py`, `test_idm.py`) is MIT licensed, see LICENSE.

The Windows exe built by GitHub Actions bundles the programs below. They keep their own licenses.

## yt-dlp

- Project: https://github.com/yt-dlp/yt-dlp
- License: Unlicense (public domain), https://github.com/yt-dlp/yt-dlp/blob/master/LICENSE
- How it is used: the `yt-dlp` Python package from PyPI is installed at build time (requirements.txt) and packed into the exe with PyInstaller. It is called as a library, not a separate program. We do not use yt-dlp's own PyInstaller-built `yt-dlp.exe`, because yt-dlp states that those executables include GPLv3+ code.
- yt-dlp may include optional components under other licenses (for example yt-dlp-ejs: Unlicense with MIT/ISC parts). See the yt-dlp README.

## FFmpeg

- Project: https://ffmpeg.org (source: https://ffmpeg.org/download.html)
- Build used: the `win64-lgpl` build from https://github.com/BtbN/FFmpeg-Builds (release "latest", file `ffmpeg-master-latest-win64-lgpl.zip`). It is built with `--enable-version3` and without `--enable-gpl`, so it is licensed under the GNU LGPL v3. GPL-only libraries such as libx264 and libx265 are not included. The license text ships next to it as `bin/FFMPEG-LICENSE.txt` inside the exe, and in the build's zip.
- How it is used: PyIDM runs `ffmpeg.exe` as a separate program (yt-dlp calls it to merge audio and video). It is not linked into PyIDM's code.
- Replacing it: put your own `ffmpeg` in a `bin` folder next to `idm.py` (or on PATH when running from source). To use a different ffmpeg inside the exe, change the download step in `.github/workflows/build-exe.yml` and rebuild.
- Do not swap in a GPL build (for example BtbN's `win64-gpl`) in a build you distribute unless you are ready to license the distributed exe under the GPL.

This file is a summary, not legal advice.

## Qt for Python (PySide6-Essentials)

The desktop window uses PySide6 / Qt 6, licensed under LGPL v3 (https://www.qt.io/qt-licensing). Qt is shipped as separate shared libraries inside the exe and is used unmodified. Source code: https://code.qt.io
