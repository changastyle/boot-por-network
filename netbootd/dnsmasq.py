"""Generación de la config de dnsmasq y control del servicio (vía systemd+polkit).

dnsmasq actúa en modo **ProxyDHCP**: no asigna IPs (eso lo sigue haciendo el
router), sólo responde a las peticiones PXE con el servidor TFTP y el fichero
de arranque adecuado según la arquitectura del cliente.
"""
from __future__ import annotations

import asyncio
import shutil

from .config import Config
from .network import NetInfo

DNSMASQ_TEMPLATE = """\
# Generado por netbootd -- no editar a mano.
port=0                      # DNS desactivado: sólo DHCP-proxy + TFTP
interface={iface}
bind-dynamic                # necesario en modo proxy (no bind-interfaces)
dhcp-range={network},proxy,{netmask}
log-dhcp
log-queries=extra

# --- Clasificación del cliente PXE ---------------------------------------
# iPXE ya cargado (envía la opción 175 con feature flags)
dhcp-match=set:ipxe,175
# Arquitecturas según RFC 4578 (client-arch, opción 93)
dhcp-match=set:bios,option:client-arch,0
dhcp-match=set:efi32,option:client-arch,6
dhcp-match=set:efi64,option:client-arch,7
dhcp-match=set:efi64,option:client-arch,9
dhcp-match=set:efiarm64,option:client-arch,11

# Menú PXE para la PRIMERA etapa (firmware/ROM). tag:!ipxe lo suprime para
# clientes que ya son iPXE: si se ofreciera también a ellos, re-descargarían
# undionly.kpxe en bucle en vez de recibir el menú HTTP.
pxe-service=tag:!ipxe,x86PC,"NetBoot iPXE (BIOS)",undionly.kpxe
pxe-service=tag:!ipxe,IA32_EFI,"NetBoot iPXE (EFI32)",ipxe-32.efi
pxe-service=tag:!ipxe,X86-64_EFI,"NetBoot iPXE (UEFI)",ipxe.efi
pxe-service=tag:!ipxe,ARM64_EFI,"NetBoot iPXE (ARM64)",ipxe-arm64.efi

# Un iPXE ya cargado hace su propio descubrimiento PXEBS y en modo proxy
# solo acepta el filename desde las entradas del menú (el campo file de la
# respuesta DHCP del proxy lo ignora): se le ofrece el script bootstrap.
pxe-service=tag:ipxe,x86PC,"NetBoot Studio Menu",bootstrap.ipxe
pxe-service=tag:ipxe,IA32_EFI,"NetBoot Studio Menu",bootstrap.ipxe
pxe-service=tag:ipxe,X86-64_EFI,"NetBoot Studio Menu",bootstrap.ipxe
pxe-service=tag:ipxe,BC_EFI,"NetBoot Studio Menu",bootstrap.ipxe
pxe-service=tag:ipxe,ARM64_EFI,"NetBoot Studio Menu",bootstrap.ipxe

# --- Fichero de arranque ---------------------------------------------------
# La última coincidencia gana: si el cliente ya es iPXE (opción 175) se le
# entrega bootstrap.ipxe POR TFTP (script que hace chain al menú HTTP).
# Entregar la URL http:// como filename a través de la respuesta PXEBS no
# funciona: el cliente la ignora ("Nothing to boot").
dhcp-boot=tag:bios,tag:!ipxe,undionly.kpxe
dhcp-boot=tag:efi32,tag:!ipxe,ipxe-32.efi
dhcp-boot=tag:efi64,tag:!ipxe,ipxe.efi
dhcp-boot=tag:efiarm64,tag:!ipxe,ipxe-arm64.efi
dhcp-boot=tag:ipxe,bootstrap.ipxe

# --- TFTP ------------------------------------------------------------------
enable-tftp
tftp-root={tftp_root}
"""


def render_config(cfg: Config, net: NetInfo) -> str:
    base_url = f"http://{cfg.server_ip or net.ip}:{cfg.http_port}"
    return DNSMASQ_TEMPLATE.format(
        iface=net.interface,
        network=net.network,
        netmask=net.netmask,
        base_url=base_url,
        tftp_root=cfg.tftp_root,
    )


async def write_config(cfg: Config, net: NetInfo) -> None:
    cfg.dnsmasq_conf.write_text(render_config(cfg, net))
    # script TFTP que iPXE carga en 2ª etapa y que salta al menú HTTP
    base_url = f"http://{cfg.server_ip or net.ip}:{cfg.http_port}"
    (cfg.tftp_root / "bootstrap.ipxe").write_text(
        f"#!ipxe\nchain {base_url}/menu.ipxe || shell\n"
    )


async def _systemctl(*args: str, unit: str) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        "systemctl", *args, unit,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await proc.communicate()
    return proc.returncode or 0, out.decode(errors="replace").strip()


async def is_active(cfg: Config) -> bool:
    if cfg.mock_services:
        return _mock_state["active"]
    rc, _ = await _systemctl("is-active", "--quiet", unit=cfg.dnsmasq_unit)
    return rc == 0


async def start(cfg: Config, net: NetInfo) -> str:
    if cfg.mock_services:
        _mock_state["active"] = True
        return "mock: servicio marcado como activo"
    if not shutil.which("dnsmasq"):
        return "dnsmasq no está instalado (apt install dnsmasq / pacman -S dnsmasq)"
    await write_config(cfg, net)
    # restart (no start): si ya estaba activo hay que recargar la conf nueva
    rc, out = await _systemctl("restart", unit=cfg.dnsmasq_unit)
    return out or ("OK" if rc == 0 else f"systemctl devolvió {rc}")


async def stop(cfg: Config) -> str:
    if cfg.mock_services:
        _mock_state["active"] = False
        return "mock: servicio detenido"
    rc, out = await _systemctl("stop", unit=cfg.dnsmasq_unit)
    return out or ("OK" if rc == 0 else f"systemctl devolvió {rc}")


_mock_state = {"active": False}
