#!/usr/bin/env bash
# install.sh -- instalación de NetBoot Studio (Ubuntu/Debian/Arch).
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
PREFIX=/opt/netboot

echo "==> Dependencias"
if command -v apt >/dev/null; then
    apt update
    apt install -y python3 python3-venv dnsmasq ipxe genisoimage policykit-1
elif command -v pacman >/dev/null; then
    pacman -S --needed python python-pip dnsmasq cdrtools polkit
elif command -v dnf >/dev/null; then
    dnf install -y python3 dnsmasq genisoimage polkit
fi

echo "==> Usuario de servicio"
id -u netboot >/dev/null 2>&1 || useradd --system --home /var/lib/netboot --shell /usr/sbin/nologin netboot
usermod -aG systemd-journal netboot 2>/dev/null || true

echo "==> Código + venv"
mkdir -p "$PREFIX"
cp -r "$SRC/netbootd" "$SRC/web" "$PREFIX/"
python3 -m venv "$PREFIX/venv"
"$PREFIX/venv/bin/pip" install --upgrade pip >/dev/null
"$PREFIX/venv/bin/pip" install -r "$SRC/requirements.txt"

echo "==> Config"
mkdir -p /etc/netboot
[ -f /etc/netboot/netbootd.toml ] || cp "$SRC/config/netbootd.toml" /etc/netboot/

echo "==> systemd + polkit"
cp "$SRC/systemd/"*.service /etc/systemd/system/
cp "$SRC/polkit/50-netboot.rules" /etc/polkit-1/rules.d/
systemctl daemon-reload

echo "==> Directorios"
install -d -o netboot -g netboot /var/lib/netboot/{isos,tftp,assets} /var/log/netboot
chown -R netboot:netboot /var/lib/netboot /var/log/netboot

echo "==> Binarios iPXE"
"$SRC/scripts/fetch-ipxe.sh" /var/lib/netboot/tftp || true
chown -R netboot:netboot /var/lib/netboot/tftp

echo "==> Activando daemon"
systemctl enable --now netbootd.service

cat <<EOF

Listo.
  UI:        http://127.0.0.1:8081
  Assets:    http://<tu-ip>:8080   (menu.ipxe, /isos, /assets)

Firewall (si tienes ufw):
  sudo ufw allow 67/udp && sudo ufw allow 69/udp && sudo ufw allow 8080/tcp

Recuerda: Secure Boot debe estar desactivado en los clientes, o usa una
cadena shim+grub firmada (ver README, sección Limitaciones).
EOF
