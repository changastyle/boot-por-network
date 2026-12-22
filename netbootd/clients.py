"""Registro de clientes PXE vistos por el servidor.

Fuentes:
  - líneas del log de dnsmasq (feed_log_line): DHCPDISCOVER/DHCPOFFER/PXE llevan
    la MAC; las líneas TFTP llevan IP + fichero servido.
  - middleware HTTP del servidor de assets (note_http): qué recurso pidió cada IP.

No es una tabla de leases real (ProxyDHCP no asigna IPs): es una vista
"quién ha hablado conmigo y qué se ha llevado".
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

MAC_RE = re.compile(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}")
IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
TFTP_SENT_RE = re.compile(r"sent\s+(\S+)\s+to\s+(\d{1,3}(?:\.\d{1,3}){3})")
DHCP_RE = re.compile(r"^(DHCP\w+|PXE|BOOTP)\((\w+)\)\s*(.*)")
IGNORE_IP = ("0.", "127.", "255.255.255.255")

MAX_EVENTS = 12
STALE_AFTER = 600  # s; pasado este tiempo el cliente se marca inactivo


@dataclass
class ClientInfo:
    key: str                      # mac si se conoce, si no la ip
    mac: str | None = None
    ip: str | None = None
    first_seen: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    events: list[str] = field(default_factory=list)

    def note(self, action: str, mac=None, ip=None):
        self.last_seen = time.time()
        if mac:
            self.mac = self.mac or mac
        if ip:
            self.ip = ip
        if not self.events or self.events[-1] != action:
            self.events.append(action)
            del self.events[:-MAX_EVENTS]

    def dict(self) -> dict:
        return {
            "mac": self.mac,
            "ip": self.ip,
            "last_action": self.events[-1] if self.events else "",
            "events": self.events[-5:],
            "ago_s": int(time.time() - self.last_seen),
            "active": (time.time() - self.last_seen) < STALE_AFTER,
        }


class ClientTracker:
    def __init__(self):
        self._clients: dict[str, ClientInfo] = {}
        self._mac_to_ip: dict[str, str] = {}

    def _get(self, mac=None, ip=None) -> ClientInfo:
        key = mac or ip or "desconocido"
        # si ya vimos esta MAC ligada a una IP, une registros
        if mac and mac in self._mac_to_ip:
            key = mac
        if ip and not mac:
            for c in self._clients.values():
                if c.ip == ip:
                    return c
            key = ip
        if mac and ip:
            self._mac_to_ip[mac] = ip
        c = self._clients.get(key)
        if c is None:
            c = self._clients[key] = ClientInfo(key=key, mac=mac, ip=ip)
        return c

    # ---- alimentación ----------------------------------------------------

    def feed_log_line(self, line: str) -> None:
        """Sólo procesa líneas DHCP/PXE/TFTP relevantes.

        dnsmasq con log-dhcp escribe también volcados hex ('sent size:',
        'option:', 'available DHCP subnet') que contienen bytes que parecen
        MACs/IPs y ensuciarían el registro.
        """
        text = line.strip()
        sent = TFTP_SENT_RE.search(text)
        dhcp = re.search(
            r"(DHCPDISCOVER|DHCPOFFER|DHCPREQUEST|DHCPACK|DHCPDECLINE|DHCPNAK|PXE)\([^)]*\)\s*(.*)",
            text)

        if sent:
            action = f"TFTP {sent.group(1).rsplit('/', 1)[-1]}"
            ip = sent.group(2)
            mac = (m.group(0) if (m := MAC_RE.search(text)) else None)
        elif dhcp:
            rest = dhcp.group(2)
            action = dhcp.group(1)
            mac = (m.group(0) if (m := MAC_RE.search(rest)) else None)
            ip = next((x for x in IP_RE.findall(rest)
                       if not x.startswith(IGNORE_IP)), None)
            if "not found" in rest or "error" in rest.lower():
                action += " (error)"
        elif "TFTP" in text and ("error" in text.lower() or "not found" in text):
            action, mac, ip = "TFTP error", None, None
        else:
            return  # ruido: volcados de opciones, banners, etc.

        if not (mac or ip):
            return
        self._get(mac=mac, ip=ip).note(action, mac=mac, ip=ip)

    def note_http(self, ip: str, path: str) -> None:
        if ip.startswith("127.") or ip == "::1":
            return
        short = path if len(path) <= 48 else "…" + path[-48:]
        self._get(ip=ip).note(f"HTTP {short}", ip=ip)

    # ---- consulta ---------------------------------------------------------

    def list(self) -> list[dict]:
        out = [c.dict() for c in self._clients.values()]
        out.sort(key=lambda c: c["ago_s"])
        return out


TRACKER = ClientTracker()
