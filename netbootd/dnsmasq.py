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
log-facility={logfile}

# --- Clasificación del cliente PXE ---------------------------------------
# iPXE ya cargado (envía la opción 175 con feature flags)
dhcp-match=set:ipxe,175
# Arquitecturas según RFC 4578 (client-arch, opción 93)
dhcp-match=set:bios,option:client-arch,0
dhcp-match=set:efi32,option:client-arch,6
dhcp-match=set:efi64,option:client-arch,7
dhcp-match=set:efi64,option:client-arch,9
dhcp-match=set:efiarm64,option:client-arch,11

# Menú PXE (para firmwares que piden pxe-service)
pxe-service=x86PC,"NetBoot iPXE (BIOS)",undionly.kpxe
pxe-service=IA32_EFI,"NetBoot iPXE (EFI32)",ipxe-32.efi
pxe-service=X86-64_EFI,"NetBoot iPXE (UEFI)",ipxe.efi
pxe-service=ARM64_EFI,"NetBoot iPXE (ARM64)",ipxe-arm64.efi

# --- Fichero de arranque ---------------------------------------------------
# Primera etapa: iPXE nativo según arquitectura. La última coincidencia gana,
# por eso la línea de iPXE va al final: si el cliente ya es iPXE se le manda
# directamente el menú HTTP y se rompe el bucle de re-carga.
dhcp-boot=tag:bios,tag:!ipxe,undionly.kpxe
dhcp-boot=tag:efi32,tag:!ipxe,ipxe-32.efi
dhcp-boot=tag:efi64,tag:!ipxe,ipxe.efi
dhcp-boot=tag:efiarm64,tag:!ipxe,ipxe-arm64.efi
dhcp-boot=tag:ipxe,{base_url}/menu.ipxe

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
        logfile=cfg.dnsmasq_log,
        base_url=base_url,
        tftp_root=cfg.tftp_root,
    )


async def write_config(cfg: Config, net: NetInfo) -> None:
    cfg.dnsmasq_conf.write_text(render_config(cfg, net))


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
    rc, out = await _systemctl("start", unit=cfg.dnsmasq_unit)
    return out or ("OK" if rc == 0 else f"systemctl devolvió {rc}")


async def stop(cfg: Config) -> str:
    if cfg.mock_services:
        _mock_state["active"] = False
        return "mock: servicio detenido"
    rc, out = await _systemctl("stop", unit=cfg.dnsmasq_unit)
    return out or ("OK" if rc == 0 else f"systemctl devolvió {rc}")


_mock_state = {"active": False}
