#!/usr/bin/env bash
# fetch-ipxe.sh -- consigue los binarios iPXE para el tftp_root.
#
# Orden de preferencia:
#   1. Paquete de la distro (Debian/Ubuntu: 'ipxe'; Arch: 'edk2-ipxe' en AUR)
#   2. Compilación desde git://github.com/ipxe/ipxe (recomendado, sin cadena
#      embebida a servicios externos como tendría netboot.xyz)
set -euo pipefail

TFTP_ROOT="${1:-/var/lib/netboot/tftp}"
mkdir -p "$TFTP_ROOT"

install_if_exists() {  # src dest
    for d in /usr/lib/ipxe /usr/share/ipxe /usr/lib/syslinux/modules/bios; do
        if [ -f "$d/$1" ]; then cp -v "$d/$1" "$TFTP_ROOT/$2"; return 0; fi
    done
    return 1
}

# --- Intento 1: binarios de la distro -------------------------------------
installed=0
install_if_exists undionly.kpxe undionly.kpxe && installed=1
install_if_exists ipxe.efi     ipxe.efi     && installed=1
install_if_exists ipxe-x86_64.efi ipxe.efi  && installed=1   # nombre alternativo
install_if_exists snponly.efi  snponly.efi  || true          # opcional (Secure Boot*)
install_if_exists memdisk      memdisk      || true

if [ "$installed" -eq 1 ]; then
    echo ">> Binarios copiados desde el paquete de la distro."
else
    echo ">> No se encontraron binarios en la distro; compilando iPXE desde fuente…"
    need=(git make gcc perl mtools xz-utils)
    for p in "${need[@]}"; do command -v "$p" >/dev/null || {
        echo "Falta '$p'. Instala las dependencias de build primero."; exit 1; }; done
    tmp=$(mktemp -d)
    git clone --depth 1 https://github.com/ipxe/ipxe "$tmp/ipxe"
    make -C "$tmp/ipxe/src" -j"$(nproc)" bin/undionly.kpxe bin-x86_64-efi/ipxe.efi
    cp "$tmp/ipxe/src/bin/undionly.kpxe" "$TFTP_ROOT/undionly.kpxe"
    cp "$tmp/ipxe/src/bin-x86_64-efi/ipxe.efi" "$TFTP_ROOT/ipxe.efi"
    # ARM64 (opcional; necesita toolchain cruzado aarch64-linux-gnu)
    if command -v aarch64-linux-gnu-gcc >/dev/null; then
        make -C "$tmp/ipxe/src" -j"$(nproc)" CROSS=aarch64-linux-gnu- \
             bin-arm64-efi/ipxe.efi || true
        [ -f "$tmp/ipxe/src/bin-arm64-efi/ipxe.efi" ] && \
            cp "$tmp/ipxe/src/bin-arm64-efi/ipxe.efi" "$TFTP_ROOT/ipxe-arm64.efi"
    else
        echo ">> Sin toolchain ARM64: se omite ipxe-arm64.efi"
    fi
    rm -rf "$tmp"
fi

# memdisk (de syslinux) para ISOs pequeñas de utilidad
if [ ! -f "$TFTP_ROOT/memdisk" ]; then
    if command -v apt >/dev/null; then
        echo ">> Sugerencia: 'sudo apt install syslinux-common' y copiar /usr/lib/syslinux/memdisk"
    fi
fi

echo ">> tftp_root listo en $TFTP_ROOT"
ls -lh "$TFTP_ROOT" || true
echo
echo "Nota Secure Boot: estos binarios NO están firmados por Microsoft."
echo "Con Secure Boot activo hay que desactivarlo o usar una cadena shim+grub"
echo "firmada por la distro (ver README)."
