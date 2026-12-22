"""Carga de configuración de netbootd.

Prioridad:  NETBOOTD_CONFIG > /etc/netboot/netbootd.toml > defaults.
Formato: TOML (ver config/netbootd.toml de ejemplo).
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG_PATHS = [
    Path(os.environ.get("NETBOOTD_CONFIG", "/etc/netboot/netbootd.toml")),
    Path("/etc/netboot/netbootd.toml"),
]


@dataclass
class Config:
    # Directorios (estado del daemon, propiedad del usuario 'netboot')
    state_dir: Path = Path("/var/lib/netboot")      # conf generada, assets extraídos
    iso_dir: Path = Path("/var/lib/netboot/isos")   # ISOs servidas por HTTP
    tftp_root: Path = Path("/var/lib/netboot/tftp") # binarios iPXE (undionly.kpxe, ipxe.efi)
    extract_dir: Path = Path("/var/lib/netboot/assets")  # kernels/initrds/wimboot extraídos
    nfs_root: Path = Path("/var/lib/netboot/nfs")   # export NFS (squashfs para clientes con poca RAM)
    log_dir: Path = Path("/var/log/netboot")

    # Red
    interface: str | None = None     # None = autodetectar interfaz con ruta por defecto
    server_ip: str | None = None     # None = IP primaria de la interfaz
    subnet: str | None = None        # ej. "192.168.1.0,255.255.255.0" (para proxy DHCP)

    # Puertos
    http_port: int = 8080            # assets PXE (0.0.0.0)  -> menu.ipxe, /isos, /assets
    ui_port: int = 8081              # UI + API (127.0.0.1 solamente)

    # Servicios
    dnsmasq_unit: str = "netboot-dnsmasq.service"
    dnsmasq_conf: Path = Path("/var/lib/netboot/dnsmasq.conf")

    # Comportamiento
    import_mode: str = "copy"        # copy | move | link  (qué hacer con ISOs subidas)
    mock_services: bool = False      # desarrollo UI sin systemd/dnsmasq

    @property
    def dnsmasq_log(self) -> Path:
        return self.log_dir / "dnsmasq.log"


def load_config() -> Config:
    cfg = Config()
    for path in DEFAULT_CONFIG_PATHS:
        if path.is_file():
            with path.open("rb") as fh:
                data = tomllib.load(fh)
            for key, value in data.items():
                if not hasattr(cfg, key):
                    continue
                cur = getattr(cfg, key)
                if isinstance(cur, Path):
                    value = Path(os.path.expanduser(str(value)))
                setattr(cfg, key, value)
            break
    # Garantizar que existen los directorios de trabajo
    for d in (
        cfg.state_dir, cfg.iso_dir, cfg.tftp_root, cfg.extract_dir, cfg.log_dir,
        cfg.nfs_root,
    ):
        d.mkdir(parents=True, exist_ok=True)
    return cfg
