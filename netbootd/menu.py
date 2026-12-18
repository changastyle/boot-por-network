"""Generación dinámica del menú iPXE a partir de las ISOs detectadas."""
from __future__ import annotations

import re

from .config import Config
from .iso import IsoInfo


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")


def render_menu(cfg: Config, server_ip: str, isos: list[IsoInfo]) -> str:
    base = f"http://{server_ip}:{cfg.http_port}"
    lines = [
        "#!ipxe",
        f"set base-url {base}",
        "",
        ":menu",
        'menu NetBoot Studio  --  ${mac}  ${netX/ip}',
        "item --gap -- ---- Imagenes disponibles ----",
    ]
    entries: list[tuple[str, str, IsoInfo]] = []
    for iso in isos:
        slug = _slug(iso.name)
        label = f"{iso.name}  [{iso.type}]"
        if iso.boot_method == "wimboot" and "no bootea" in iso.note:
            label += "  (requiere extraccion wimboot)"
        lines.append(f"item {slug} {label}")
        entries.append((slug, label, iso))
    lines += [
        "item --gap -- ---- Opciones ----",
        "item shell Consola iPXE",
        "item local Arrancar desde disco local",
        "choose --default local --timeout 15000 sel && goto ${sel} || goto menu",
        "",
        ":shell",
        "shell",
        "goto menu",
        "",
        ":local",
        "exit",
        "",
    ]
    for slug, _label, iso in entries:
        url = f"{base}/isos/{iso.name}"
        lines.append(f":{slug}")
        if iso.boot_method == "kernel":
            # Los assets se extraen a assets/<slug>/ por el backend
            lines += [
                f"kernel {base}/assets/{slug}/vmlinuz",
                f"initrd {base}/assets/{slug}/initrd",
                f"imgargs vmlinuz boot=casper ip=dhcp fetch={url}",
                "boot || goto menu",
            ]
        elif iso.boot_method == "wimboot":
            lines += [
                "# Requiere: scripts/extract-wimboot.sh para generar assets/<slug>/",
                f"kernel {base}/boot/wimboot",
                f"initrd -n bootmgr     {base}/assets/{slug}/bootmgr     bootmgr",
                f"initrd -n bootmgr.efi {base}/assets/{slug}/bootmgr.efi bootmgr.efi",
                f"initrd -n bcd         {base}/assets/{slug}/bcd         bcd",
                f"initrd -n boot.sdi    {base}/assets/{slug}/boot.sdi    boot.sdi",
                f"initrd -n boot.wim    {base}/assets/{slug}/boot.wim    boot.wim",
                "boot || goto menu",
            ]
        elif iso.boot_method == "memdisk":
            lines += [
                f"initrd {url}",
                f"chain {base}/boot/memdisk iso raw || goto menu",
            ]
        else:  # sanboot
            lines += [
                f"sanboot {url} || goto menu",
            ]
        lines.append("")
    return "\n".join(lines)
