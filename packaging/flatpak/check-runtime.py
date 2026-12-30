"""Check dependencies in the actual Flatpak runtime without starting a host."""
import ctypes
import os
import ssl
import subprocess

import gi

gi.require_version('Secret', '1')
from gi.repository import Secret

import desktop_app
import enhanced_install
import host_setup
import portal_input
import portal_media
import standard

for binary in ('open-parsecd', 'open-parsec-probe'):
    path = '/app/bin/' + binary
    assert os.access(path, os.X_OK), path
    libraries = subprocess.check_output(['ldd', path], text=True)
    assert 'not found' not in libraries, libraries
assert ssl.create_default_context().get_ca_certs()
assert desktop_app.SANDBOX
assert standard.LOGIN.is_file() and os.access(standard.DAEMON, os.X_OK)
assert Secret.password_store_sync and Secret.password_lookup_sync
assert portal_input.available(), 'libei cannot send input events'
portal_media.plugins()
gi.require_version('GstAllocators', '1.0')
from gi.repository import GstAllocators, GstVideo
assert GstAllocators.dmabuf_memory_get_fd and GstVideo.video_dma_drm_fourcc_from_string
for library in ('libei.so.1', 'libpulse.so.0', 'libpulse-simple.so.0', 'libopus.so.0',
                'libva.so.2', 'libva-drm.so.2', 'libvulkan.so.1', 'libEGL.so.1'):
    ctypes.CDLL(library)
if enhanced_install.PACKAGES.exists():
    for kind, template in enhanced_install.FILENAMES.items():
        filename = template.format(version=host_setup.VERSION)
        with (enhanced_install.PACKAGES / filename).open('rb') as file:
            enhanced_install.verify(file, kind, enhanced_install.PACKAGES)
print('Flatpak host binaries, TLS, Qt, PipeWire, PulseAudio, libei and graphics libraries verified.')
