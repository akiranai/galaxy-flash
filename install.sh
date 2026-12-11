#!/usr/bin/env bash
# Installs galaxy-flash for the current user: a launcher symlink in ~/.local/bin and an
# app-launcher entry in ~/.local/share/applications. No root needed; safe to run again.
set -euo pipefail
repo="$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")" && pwd -P)"
bin_dir="$HOME/.local/bin"
apps_dir="$HOME/.local/share/applications"
link="$bin_dir/galaxy-flash"
desktop="$apps_dir/galaxy-flash.desktop"

chmod +x "$repo/bin/galaxy-flash"
mkdir -p "$bin_dir" "$apps_dir"
ln -sfn "$repo/bin/galaxy-flash" "$link"

tmp="$(mktemp "$apps_dir/.galaxy-flash.desktop.XXXXXX")"
cat > "$tmp" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Galaxy Flash
GenericName=Phone firmware updater
Comment=Update a Samsung phone's firmware with Bifrost and odin4
Exec=$link
Icon=$repo/galaxy_flash/assets/icon.svg
Terminal=false
Categories=Utility;
StartupWMClass=galaxy-flash
DESKTOP
chmod 644 "$tmp"
mv -f "$tmp" "$desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q "$apps_dir" 2>/dev/null || true
fi

echo "Installed: $link"
echo "App launcher entry: $desktop"
case ":$PATH:" in
    *":$bin_dir:"*) ;;
    *) echo "Note: $bin_dir is not on your PATH; the app launcher entry still works." ;;
esac
