"""Verify the installed control panel without contacting a host."""
from pathlib import Path

import desktop_app
import enhanced_install
import host_setup

assert desktop_app.SANDBOX
assert Path("/usr/bin/flatpak-spawn").is_file()
assert not Path('/app/bin/open-parsecd').exists()
assert not Path('/app/bin/open-parsec-probe').exists()
for module in ('standard', 'portal', 'login'):
    assert not (desktop_app.HERE / (module + '.py')).exists()
for kind, template in enhanced_install.FILENAMES.items():
    filename = template.format(version=host_setup.VERSION)
    with (enhanced_install.PACKAGES / filename).open('rb') as file:
        enhanced_install.verify(file, kind, enhanced_install.PACKAGES)
print('Flatpak panel and native installers verified.')
