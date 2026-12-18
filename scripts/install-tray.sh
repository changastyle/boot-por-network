#!/usr/bin/env bash
# install-tray.sh -- instala la app de bandeja PyQt6 para el usuario actual.
# Corre SIN sudo: el tray habla con netbootd vía 127.0.0.1:8081.
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"

# Qt6 necesita libxcb-cursor0 para el plugin xcb (X11)
if command -v apt >/dev/null && ! dpkg -s libxcb-cursor0 >/dev/null 2>&1; then
    echo ">> Nota: Qt6 necesita 'sudo apt install libxcb-cursor0' para mostrar ventanas en X11"
fi

# Si install.sh ya puso el daemon en /opt/netboot y es escribible, vivir ahí;
# si no, instalar en el home del usuario.
if [ -w /opt/netboot ]; then
    DEST=/opt/netboot
else
    DEST="$HOME/.local/share/netboot-tray"
    mkdir -p "$DEST"
fi
cp -r "$SRC/netboot_tray" "$DEST/"
VENV="$DEST/tray-venv"

python3 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip >/dev/null
"$VENV/bin/pip" install -r "$SRC/requirements-tray.txt" -r "$SRC/requirements.txt"

# .desktop con las rutas reales + autostart al iniciar sesión
install -Dm644 "$SRC/scripts/netboot-tray.desktop" \
    "$HOME/.local/share/applications/netboot-tray.desktop"
sed -i "s|PYTHONPATH=/opt/netboot|PYTHONPATH=$DEST|; s|/opt/netboot/tray-venv|$VENV|" \
    "$HOME/.local/share/applications/netboot-tray.desktop"
mkdir -p "$HOME/.config/autostart"
cp "$HOME/.local/share/applications/netboot-tray.desktop" \
   "$HOME/.config/autostart/netboot-tray.desktop"

echo ">> Tray instalado. Ejecuta:  env PYTHONPATH=$DEST $VENV/bin/python -m netboot_tray.main"
