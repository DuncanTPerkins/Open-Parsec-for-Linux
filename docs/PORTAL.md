# Move from desktop sharing to direct capture

Parallax now uses the system service for all hosting. The service can capture the display and send input without asking the desktop for a screen grant. It does not use previous screen grants.

1. Stop the previous host. If you want to revoke a saved Flatpak session, sign out in the previous version or revoke the session in your Parsec account.
2. Update Parallax. Follow [host setup](FLATPAK.md#set-up-the-host) and approve **Enable direct capture**. If you already have the system service, update its package first.
3. Review **Stream → Screens** and **Access → Permissions** before allowing guests.

The system service uses its own sign-in. A new installation imports the previous host name, encoder, codecs, bitrates, frame rates and connection approval preference when available. It leaves the original Flatpak settings in place. Guest access and trusted accounts do not transfer.

When converting a native installation that used the screen picker, Parallax saves the old settings in `~/.config/openparsec/before-direct.json`. The new configuration disables guests, clears trusted accounts and starts with one display. Existing direct capture configurations keep their settings.
