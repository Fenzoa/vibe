#!/usr/bin/env bash
# Install Vibe for the current user: Python environment, menu entry, icon.
#   ./install.sh              install (run again any time to update)
#   ./install.sh --autostart  also start Vibe when you log in
#   ./install.sh --brave      let Vibe colour Brave (asks for your password once)
#   ./install.sh --uninstall  remove the menu entry, icon, autostart and Vibe's shortcuts
# Vibe runs from this folder, so keep it where it is (or run this again after moving it).
# Only --brave needs root. Settings and history in ~/.config/vibe and
# ~/.local/share/vibe are left alone by --uninstall.
set -euo pipefail

here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
apps="$data/applications"
icon_dir="$data/icons/hicolor/scalable/apps"
autostart="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
brave_policy=/etc/brave/policies/managed/vibe-theme.json

want_autostart=0
case "${1:-}" in
  "") ;;
  --autostart) want_autostart=1 ;;
  --brave)
    # Brave reads its theme colour from a policy file in /etc. Create that one
    # file, owned by you, so Vibe can change it without root afterwards.
    echo "This creates $brave_policy, owned by $(id -un)."
    echo "Brave will then say it is \"managed by your organization\"; that is this file."
    sudo install -d -m 755 "${brave_policy%/*}"
    [ -e "$brave_policy" ] || sudo install -m 644 -o "$(id -u)" -g "$(id -g)" /dev/null "$brave_policy"
    [ -s "$brave_policy" ] || echo '{}' > "$brave_policy"
    echo "Done. Restart Brave once, then restart Vibe."
    exit 0 ;;
  --uninstall)
    rm -f "$apps/vibe.desktop" "$icon_dir/vibe.svg" "$autostart/vibe.desktop"
    if [ -x "$here/.venv/bin/python" ]; then (cd "$here" && .venv/bin/python -m vibe --remove-shortcuts) || true; fi
    command -v update-desktop-database >/dev/null && update-desktop-database -q "$apps" || true
    rm -rf "$data"/themes/Vibe-Mint-*
    if [ -e "$brave_policy" ]; then echo "To remove the Brave colour file too: sudo rm $brave_policy"; fi
    echo "Removed the Vibe menu entry, icon, autostart and shortcuts."
    echo "Your settings and history are still in ~/.config/vibe and ~/.local/share/vibe."
    exit 0 ;;
  -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) echo "Unknown option: $1 (try --help)" >&2; exit 2 ;;
esac

# 1. System packages: pywebview's GTK window, WebKit and D-Bus come from apt.
missing=()
python3 -c 'import venv, ensurepip' 2>/dev/null || missing+=(python3-venv)
python3 -c 'import gi' 2>/dev/null || missing+=(python3-gi)
python3 -c 'import gi; gi.require_version("WebKit2", "4.1"); from gi.repository import WebKit2' 2>/dev/null || missing+=(gir1.2-webkit2-4.1)
python3 -c 'import dbus' 2>/dev/null || missing+=(python3-dbus)
python3 -c 'import gi; gi.require_version("Wnck", "3.0"); from gi.repository import Wnck' 2>/dev/null || missing+=(gir1.2-wnck-3.0)
if [ ${#missing[@]} -gt 0 ]; then
  echo "Vibe needs a few system packages first. Run:"
  echo
  echo "    sudo apt install ${missing[*]}"
  echo
  echo "then run ./install.sh again."
  exit 1
fi

# 2. Python environment inside this folder.
if [ ! -x "$here/.venv/bin/python" ]; then
  echo "Creating the Python environment in $here/.venv"
  python3 -m venv --system-site-packages "$here/.venv"
fi
echo "Installing Python packages"
"$here/.venv/bin/pip" install --quiet -r "$here/requirements.txt"
chmod +x "$here/vibe.sh"

# 3. Icon and menu entry (with a right-click "test mode" action).
mkdir -p "$apps" "$icon_dir"
cp "$here/assets/icon.svg" "$icon_dir/vibe.svg"
desktop_entry() {
  cat <<EOF
[Desktop Entry]
Type=Application
Name=Vibe
Comment=Mood-driven focus environment
Exec="$here/vibe.sh"
Path=$here
Icon=vibe
Terminal=false
Categories=Utility;
StartupWMClass=vibe
Actions=test-mode;

[Desktop Action test-mode]
Name=Test mode (leave the desktop alone)
Exec="$here/vibe.sh" --dry-run
EOF
}
desktop_entry > "$apps/vibe.desktop"
command -v update-desktop-database >/dev/null && update-desktop-database -q "$apps" || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$data/icons/hicolor" 2>/dev/null || true
echo "Added Vibe to the menu."

# 4. Optional: start at login.
if [ $want_autostart -eq 1 ]; then
  mkdir -p "$autostart"
  { desktop_entry; echo "X-GNOME-Autostart-enabled=true"; } > "$autostart/vibe.desktop"
  echo "Vibe will start when you log in."
fi

echo
echo "Done. Open Vibe from the menu, or run: $here/vibe.sh"
echo "To try it without changing your desktop: $here/vibe.sh --dry-run"
