"""Detección de la interfaz Ethernet activa, IP local y subred.

Usa `ip -j` (iproute2, presente en cualquier distro moderna) con fallback
a /proc/net/route. No hace falta psutil/netifaces.
"""
from __future__ import annotations

import ipaddress
import json
import subprocess
from dataclasses import dataclass


@dataclass
class NetInfo:
    interface: str
    ip: str
    netmask: str
    network: str          # ej. "192.168.1.0"
    is_wireless: bool


def _ip_json(*args: str):
    out = subprocess.run(["ip", "-j", *args], capture_output=True, text=True, check=True)
    return json.loads(out.stdout or "[]")


def _default_iface() -> str | None:
    for r in _ip_json("route", "show", "default"):
        if r.get("dev"):
            return r["dev"]
    return None


def _iface_info(dev: str) -> NetInfo | None:
    for link in _ip_json("addr", "show", "dev", dev):
        for addr in link.get("addr_info", []):
            if addr.get("family") != "inet" or addr.get("scope") != "global":
                continue
            net = ipaddress.IPv4Interface(f"{addr['local']}/{addr['prefixlen']}")
            return NetInfo(
                interface=dev,
                ip=addr["local"],
                netmask=str(net.netmask),
                network=str(net.network.network_address),
                is_wireless=dev.startswith(("wl", "wlan")) or link.get("link_type") == "wifi",
            )
    return None


def detect(config_iface: str | None = None, config_ip: str | None = None) -> NetInfo | None:
    """Devuelve la interfaz activa con IPv4 global. Prioriza cable sobre Wi-Fi."""
    try:
        if config_iface:
            return _iface_info(config_iface)
        dev = _default_iface()
        if dev is None:
            return None
        info = _iface_info(dev)
        if info and info.is_wireless:
            # Si la ruta por defecto es Wi-Fi, avisamos igualmente (PXE sobre
            # Wi-Fi no funciona en la mayoría de firmwares).
            return info
        return info
    except (subprocess.SubprocessError, json.JSONDecodeError, KeyError):
        # Fallback mínimo sin `ip -j`
        try:
            with open("/proc/net/route") as fh:
                for line in fh.readlines()[1:]:
                    fields = line.split()
                    if fields[1] == "00000000":  # destino default
                        try:
                            return _iface_info(fields[0])
                        except Exception:
                            return None
        except OSError:
            pass
        return None
