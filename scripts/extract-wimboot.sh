#!/usr/bin/env bash
# extract-wimboot.sh -- extrae los ficheros que wimboot necesita de una ISO
# de Windows (bootmgr, BCD, boot.sdi, boot.wim) a assets/<slug>/.
#
# Uso:  ./scripts/extract-wimboot.sh /ruta/Win11.iso [/var/lib/netboot/assets]
# Requiere: wimlib-imagex (apt install wimtools) o 7z como fallback.
set -euo pipefail

ISO="${1:?Uso: extract-wimboot.sh <iso> [assets_dir]}"
ASSETS="${2:-/var/lib/netboot/assets}"
name="$(basename "$ISO" .iso)"
slug="$(echo "$name" | tr -c 'A-Za-z0-9' '-' | sed 's/-\+/-/g;s/^-\|-$//g')"
dest="$ASSETS/$slug"
mkdir -p "$dest"

if command -v wimlib-imagex >/dev/null; then
    echo ">> Extrayendo con wimlib…"
    wimlib-imagex export "$ISO" 1 "$dest/boot.wim" --boot 2>/dev/null || \
        7z e -o"$dest" "$ISO" sources/boot.wim
else
    command -v 7z >/dev/null || { echo "Instala wimtools o p7zip."; exit 1; }
    7z e -o"$dest" "$ISO" \
        sources/boot.wim efi/boot/bootx64.efi efi/microsoft/boot/bcd boot/boot.sdi
fi

# Nombres que espera el menú iPXE (minúsculas)
[ -f "$dest/bootx64.efi" ] && mv "$dest/bootx64.efi" "$dest/bootmgr.efi"
echo ">> Assets listos en $dest — la entrada wimboot del menú ya puede arrancar."
echo "   (bootmgr para BIOS se extrae del boot.wim; ver README)"
