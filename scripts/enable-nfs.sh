#!/usr/bin/env bash
# Habilita el servidor NFS que NetBoot Studio usa para el modo "poca RAM".
# Exporta /var/lib/netboot/nfs (sólo lectura) donde el daemon coloca los
# filesystem.squashfs extraídos de cada ISO (hardlinks a assets/).
set -euo pipefail

if [ "$EUID" -ne 0 ]; then
    echo "Ejecuta como root: sudo $0" >&2
    exit 1
fi

if ! command -v exportfs >/dev/null 2>&1; then
    apt-get update -qq
    apt-get install -y nfs-kernel-server
fi

mkdir -p /var/lib/netboot/nfs
chown netboot:netboot /var/lib/netboot/nfs 2>/dev/null || true

# ro: sólo lectura. insecure: el initramfs del cliente monta desde puertos
# altos (>1024), que NFS rechaza por defecto.
EXPORT_LINE='/var/lib/netboot/nfs *(ro,sync,no_subtree_check,insecure)'
if ! grep -qF "$EXPORT_LINE" /etc/exports; then
    echo "$EXPORT_LINE" >> /etc/exports
fi

exportfs -ra
systemctl enable --now nfs-server 2>/dev/null || \
    systemctl restart nfs-kernel-server 2>/dev/null || true

echo "NFS listo: /var/lib/netboot/nfs exportado (ro) — los clientes con la"
echo "entrada '(NFS - poca RAM)' montarán el squashfs sin descargarlo a RAM."
