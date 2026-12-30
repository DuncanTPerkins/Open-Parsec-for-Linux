# Stage one payload on the build worker and use the platform's Qt stack.
%global debug_package %{nil}
Name:           open-parsec
Version:        %{host_version}
Release:        %{host_release}
Summary:        Linux host for Parsec clients with a Qt 6 desktop panel
License:        MIT AND GPL-3.0-only AND BSD-2-Clause
URL:            https://github.com/DuncanTPerkins/Open-Parsec-for-Linux
ExclusiveArch:  x86_64
Source0:        payload.tar
Source1:        preinst
Source2:        prerm
Source3:        reload
Requires:       systemd, sudo, kmod, polkit, ca-certificates, iw, desktop-file-utils
Requires:       python3, python3-gobject, gtk3, hicolor-icon-theme
Requires:       python3-pyside6 >= 6.8, qt6-qtdeclarative, qt6-qtsvg, qt6-qtwayland
Requires:       libva, openssl-libs, vulkan-loader, mesa-libEGL, mesa-libgbm, opus, pulseaudio-libs, pulseaudio-utils
Recommends:     libei, wireplumber, pipewire-utils, pipewire-pulseaudio, xdg-desktop-portal
Recommends:     pipewire-gstreamer, gstreamer1-plugins-base, python3-gstreamer1
Requires(preun): systemd
Requires(post): systemd
Requires(postun): systemd

%description
Share a Wayland desktop, select video outputs and audio applications,
and control guest access. Return to the Open Parsec Flatpak and choose
Configure host to finish Enhanced setup. The native-only setup command
is open-parsec-setup.

%prep
%setup -q -c

%install
mkdir -p "%{buildroot}"
cp -a usr "%{buildroot}/"

%pre -f %{SOURCE1}
%preun -f %{SOURCE2}
%post -f %{SOURCE3}
%postun -f %{SOURCE3}

%files
%defattr(-,root,root,-)
/usr/lib/open-parsec
/usr/bin/open-parsec
/usr/bin/open-parsec-login
/usr/bin/open-parsec-setup
/usr/lib/systemd/system/open-parsecd.service
/usr/lib/systemd/user/open-parsec-session.service
/usr/lib/systemd/user/openparsec-clipboard.service
/usr/lib/modules-load.d/open-parsec.conf
/usr/share/applications/org.openparsec.Desktop.desktop
/usr/share/dbus-1/services/io.github.DuncanTPerkins.OpenParsecHost.service
/usr/share/polkit-1/actions/org.openparsec.apply.policy
/usr/share/icons/hicolor/256x256/apps/org.openparsec.Desktop.png
/usr/share/icons/hicolor/scalable/apps/org.openparsec.Desktop.svg
/usr/share/icons/hicolor/symbolic/apps/org.openparsec.Desktop-symbolic.svg
%license /usr/share/licenses/open-parsec
%doc /usr/share/doc/open-parsec
