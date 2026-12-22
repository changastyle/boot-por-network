"""Generación dinámica del menú iPXE a partir de las ISOs detectadas."""
from __future__ import annotations

from urllib.parse import quote

from .config import Config
from .iso import IsoInfo, slugify

_slug = slugify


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
    # (menu_slug, label, iso, modo) — modo "nfs" añade entrada alternativa
    # que monta el squashfs por NFS (clientes con poca RAM, sin descarga)
    entries: list[tuple[str, str, IsoInfo, str]] = []
    for iso in isos:
        slug = _slug(iso.name)
        label = f"{iso.name}  [{iso.type}]"
        if iso.boot_method == "wimboot" and "no bootea" in iso.note:
            label += "  (requiere extraccion wimboot)"
        lines.append(f"item {slug} {label}")
        entries.append((slug, label, iso, ""))
        if iso.variant in ("casper", "live") and iso.has_squashfs:
            nslug = f"{slug}-nfs"
            lines.append(f"item {nslug} {label}  (NFS - poca RAM)")
            entries.append((nslug, label, iso, "nfs"))
    lines += [
        "item --gap -- ---- Opciones ----",
        "item shell Consola iPXE",
        "item local Arrancar desde disco local",
        # sin timeout: el menú espera siempre a que elijas (evita arranques
        # de disco locales accidentales mientras pruebas)
        "choose sel && goto ${sel} || goto menu",
        "",
        ":shell",
        "shell",
        "goto menu",
        "",
        ":local",
        "exit",
        "",
    ]
    for slug, _label, iso, mode in entries:
        url = f"{base}/isos/{quote(iso.name)}"
        lines.append(f":{slug}")
        if mode == "nfs":
            # netboot por NFS: monta <nfsroot>/<variant>/filesystem.squashfs
            # sin descargar la ISO a RAM (para clientes con poca memoria)
            lines += [
                f"kernel {base}/assets/{_slug(iso.name)}/vmlinuz",
                f"initrd {base}/assets/{_slug(iso.name)}/initrd",
                f"imgargs vmlinuz boot={iso.variant} ip=dhcp "
                f"netboot=nfs nfsroot={server_ip}:{cfg.nfs_root}/{_slug(iso.name)}",
                "boot || goto menu",
            ]
        elif iso.boot_method == "kernel":
            # kernel+initrd extraídos a assets/<slug>/ por el backend.
            # casper (noble+): url=<iso> -> wget+monta la ISO (fetch= ya no se
            # usa). live-boot (Debian): fetch=<squashfs o iso>.
            fetch = (
                f"{base}/assets/{slug}/filesystem.squashfs"
                if iso.has_squashfs
                else url
            )
            flag = {
                "casper": f"boot=casper ip=dhcp url={url}",
                "live": f"boot=live ip=dhcp fetch={fetch}",
                "tinycore": "quiet",
            }.get(iso.variant, f"boot=casper ip=dhcp url={url}")
            lines += [
                f"kernel {base}/assets/{slug}/vmlinuz",
                f"initrd {base}/assets/{slug}/initrd",
                f"imgargs vmlinuz {flag}",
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
