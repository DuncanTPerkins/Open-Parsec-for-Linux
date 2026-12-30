# Share monitors through the desktop portal

**Standard** runs the host under your desktop account inside the Flatpak. **Enhanced** can use the same portal flow through the native companion. Enable portal capture in **Access → Permissions** and apply the change before sharing in Enhanced. Both require a signed-in graphical session. For login-screen access, see the authority required by [Enhanced direct capture](PRIVILEGES.md).

## Choose what to share

Review permissions in the setup wizard or **Access → Permissions**. Select **Start and share** or, if the host is already running, **Request access**. GNOME and KDE Plasma control the system dialog and the available sources. Open Parsec requests separate monitor streams. If the desktop returns several, choose the main screen and optionally a second screen, then select **Start sharing** within two minutes. Only those monitors feed the encoders. The owner can stream both screens with a compatible client. Guests receive only the main screen. The desktop may ask separately about input or clipboard access. A guest must still pass the host's connection policy.

* For view-only sharing, clear **Keyboard and mouse**. The wizard preselects remote input and remembered access where available. Review those choices before requesting access. A temporary grant waits up to two minutes for one reservation. Disconnecting ends that share.
* Keyboard and pointer control requires the RemoteDesktop portal, both device permissions and a matching EIS region for every selected monitor. The app matches the portal mapping ID, or exact logical position and size if the portal has no mapping ID. The pointer uses the selected stream’s own image dimensions and the desktop’s logical coordinates. If a region is missing or ambiguous, try a new share or choose view-only. Input can reach other applications on your desktop. Gamepads and secure attention requests are disabled.
* Enable audio only if the guest should hear your selected audio mix. This uses the worker's separate audio path.
* Text clipboard sync requires input, explicit desktop clipboard permission and an active connection from the host account's owner. Other guests cannot use it. It transfers new plain UTF-8 text selections up to 512 KiB. The companion ignores existing clipboard contents at connection time and selections marked with the KDE password-manager hint. **Sensitive text copied during a session can still be shared.** Leave sync off if you will copy secrets.

The companion waits for a real frame from each monitor before announcing availability. It reads pixel dimensions and timing from PipeWire, including on rotated or scaled displays. See [encoding and limits](ENCODING.md) for frame pacing, aspect ratio, color and hardware support. On KDE Plasma, enable **Keyboard and mouse** to let the owner request a resolution that the shared monitor supports. Open Parsec restores the previous display mode on disconnect.

Select **Choose screen** on Home or the warning in the title bar to review access. If the desktop denies access, check the message and try again.

## Client resolution

**Stream → Screens** shows the host mode, the client request and the mode applied. Plasma requires keyboard and mouse permission, a unique monitor match and a supported resolution. View-only and GNOME portal shares keep the host mode fixed. If restoring a monitor fails after disconnect, Home shows its previous mode. Check Display Settings before reconnecting.

## Remember or revoke access

**Remember sharing permissions** asks the desktop to remember the monitors and selected permissions. If granted, the active session waits without a two-minute cutoff and stays available between connections. Only one guest can use it at a time. The sharing indicator stays active even while waiting. PipeWire capture and conversion can keep using resources during that time.

**Stop sharing** ends the current capture. Select **Resume sharing** to use saved access again. A manual pause remains in effect through changes and restarts. An active saved share can resume at startup. **Forget access** ends the share and deletes Open Parsec's saved permission. Starting a successful temporary share also replaces any previously saved permission. Use the desktop's own permission controls to clear any separate system record.

A saved Parsec sign-in and the portal permission are separate. When restoring, the app consumes its saved token once and asks the desktop to authorize the same options. Open Parsec restores the chosen order only when it can match the saved monitor identities. A missing or ambiguous selection requires local confirmation. The desktop can ask you to choose again, deny the request or omit the replacement token. A failed or cancelled restore does not trigger repeated prompts. Without a replacement token, a successful share lasts for one connection.

Stopping the session from the desktop's sharing indicator revokes the active grant and removes its saved token. If sleep or a display change interrupts capture, Open Parsec waits for the displays to return before it tries to restore saved access once. **Stop sharing** cancels the wait. If the desktop ends the session and removes access, choose a screen again. Portal capture never falls back to direct display capture, virtual input devices or a desktop clipboard helper.

## Requirements and local boundaries

Monitor sharing needs ScreenCast with monitor support, PipeWire, PyGObject and the GStreamer 1.0 Gst, GstApp and GstVideo bindings. The pipeline uses `pipewiresrc`, `videorate`, `videoconvert`, `videoscale`, `capsfilter` and `appsink`. ScreenCast version 4 supports requesting persistence. Optional remote control needs RemoteDesktop version 2 and libei 1.1 or later. Clipboard sync also needs Clipboard version 1. Backend policy and implementation determine which permissions can actually be granted.

The UI process in Standard, or the user companion in Enhanced, holds the portal descriptors. The worker receives DMA-BUF descriptors or packed video over local Unix sockets for each stream and sends authorized input events over another. Each connection checks Linux peer credentials.

* Standard uses `$XDG_RUNTIME_DIR/app/io.github.DuncanTPerkins.OpenParsec/host`. The worker verifies its parent PID and UID. The parent checks the worker PID and UID.
* Enhanced uses `/run/user/<uid>`. The worker checks its account UID. The companion compares the connecting process with the PID of the root-bound control listener and checks the worker UID.
* A remembered permission lives in `$XDG_CONFIG_HOME/openparsec/portal-permission.json`, defaulting to `~/.config/openparsec/portal-permission.json`. Flatpak uses its own configuration directory. The file is owner-only and replaced atomically after a successful grant. Treat it as sensitive and exclude it from support reports.

## Synthetic checks

These tests use temporary permissions, generated video, local sockets and mock portal responses. They do not request access to a desktop.

```sh
python3 -B -I -m unittest discover -s tests/openparsec -p 'test_portal*.py'
cargo test --locked -p lowlat-common devices::
```

With Bubblewrap, WirePlumber, PipeWire and GStreamer installed, run `sh tests/portal-monitors.sh` to test two generated video sources in a private PipeWire graph. The test removes one node while streaming and checks both sockets close, including when a replacement would have the same resolution.

A release check on each supported desktop should also confirm the system picker, indicator, reconnect after idle, remote input alignment, owner-only text transfer and revocation during an active guest connection.
