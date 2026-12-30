# Qt for Python

Open Parsec bundles dynamically linked Qt, PySide6 Essentials and Shiboken6 6.11.3 in the Flatpak and in the private Ubuntu runtime. Copyright The Qt Company Ltd. and other contributors. These libraries are available under the GNU Lesser General Public License version 3. See LGPL-3.0.txt, LICENSE.GPL-3.0 and the included wheel metadata for license texts and notices.

Matching upstream source archives are available for [Qt](https://download.qt.io/archive/qt/6.11/6.11.3/single/qt-everywhere-src-6.11.3.tar.xz) and [PySide6 and Shiboken6](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.3-src/pyside-setup-everywhere-src-6.11.3.tar.xz). The staging script in scripts/qt-runtime.py lists the exact wheel names and checksums. To use a modified, ABI-compatible build, replace the staged libraries in lib/qt before exporting the Flatpak, or use your own PySide6 installation with the source checkout.
