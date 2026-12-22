"""Escaneo, clasificación e importación de ISOs.

Detección de tipo, en orden de precisión:
  1. Inspección real del ISO9660 con `isoinfo`/`bsdtar` (rutas internas).
  2. Heurística por nombre de fichero.

Métodos de arranque que puede devolver `boot_method`:
  - "kernel"  : extracción de kernel+initrd (live distros tipo casper/live-boot)
  - "wimboot" : Windows, requiere assets extraídos con wimlib (ver scripts/)
  - "memdisk" : utilidades pequeñas cargadas enteras a RAM (sólo BIOS)
  - "sanboot" : fallback genérico (iPXE mapea la ISO como disco SAN por HTTP)
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import Config

UTIL_NAMES = re.compile(
    r"memtest|rescue|gparted|clonezilla|plop|hdt|supergrub|boot-repair|systemrescue",
    re.I,
)
WIN_NAMES = re.compile(r"win(dows)?[-_ ]?\d|windows|w1[01]_", re.I)

# Rutas internas dentro de la ISO que identifican el tipo (se aplican por path)
ISO_MARKERS = [
    (re.compile(r"sources/(install|boot)\.wim", re.I), "windows"),
    (re.compile(r"^/?casper/(vmlinuz|initrd)", re.I), "linux"),
    (re.compile(r"^/?live/(vmlinuz|initrd)", re.I), "linux"),
    (re.compile(r"^/?\.disk/info$", re.I), "linux"),
    (re.compile(r"^/?boot/(grub|isolinux|vmlinuz|initrd)", re.I), "linux"),
    (re.compile(r"memtest", re.I), "util"),
]

# Layouts de live distros que podemos arrancar por kernel+initrd extraídos.
# Cada entrada: (variant, kernel, [initrds], squashfs opcional, args extra)
KERNEL_LAYOUTS = [
    (
        "casper",  # Ubuntu, Mint, Pop!_OS, elementary...
        re.compile(r"^/?casper/vmlinuz", re.I),
        [re.compile(r"^/?casper/initrd", re.I)],
        re.compile(r"^/?casper/filesystem\.squashfs", re.I),
        "boot=casper",
    ),
    (
        "live",  # Debian live, Kali, ...
        re.compile(r"^/?live/vmlinuz", re.I),
        [re.compile(r"^/?live/initrd", re.I)],
        re.compile(r"^/?live/filesystem\.squashfs", re.I),
        "boot=live",
    ),
    (
        "tinycore",  # Tiny Core / CorePlus: initrd autocontenido
        re.compile(r"^/?boot/vmlinuz", re.I),
        [re.compile(r"^/?boot/core.*\.gz", re.I)],
        None,
        "quiet",
    ),
]


def slugify(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")


@dataclass
class IsoInfo:
    name: str
    size: int               # bytes
    type: str               # linux | windows | util | desconocido
    boot_method: str        # kernel | wimboot | memdisk | sanboot
    note: str = ""          # aviso para el usuario (p.ej. "no bootea por HTTP")
    variant: str = ""       # layout kernel detectado: casper | live | tinycore
    has_squashfs: bool = False  # assets/<slug>/filesystem.squashfs extraído

    @property
    def size_human(self) -> str:
        return human_size(self.size)

    def dict(self) -> dict:
        d = asdict(self)
        d["size_human"] = self.size_human
        return d


def human_size(n: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n} B"


async def _list_iso_paths(iso: Path) -> list[str]:
    """Lista rutas internas de la ISO (isoinfo o bsdtar). Vacío si no hay tool."""
    cmd = None
    if shutil.which("isoinfo"):
        cmd = ["isoinfo", "-R", "-f", "-i", str(iso)]
    elif shutil.which("bsdtar"):
        cmd = ["bsdtar", "-tf", str(iso)]
    if cmd is None:
        return []
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    out, _ = await proc.communicate()
    if proc.returncode != 0:
        return []
    return out.decode(errors="replace").splitlines()


def _guess_type(name: str, paths: list[str]) -> str:
    for pattern, iso_type in ISO_MARKERS:
        if any(pattern.search(p) for p in paths):
            return iso_type
    if WIN_NAMES.search(name):
        return "windows"
    if UTIL_NAMES.search(name):
        return "util"
    return "linux" if name.lower().endswith(".iso") else "desconocido"


def _match_layout(paths: list[str]):
    """Devuelve (layout, kernel_path, initrd_path, squashfs_path|None) o None."""
    for variant, kre, ires, sre, _args in KERNEL_LAYOUTS:
        kpath = next((p for p in paths if kre.search(p)), None)
        if not kpath:
            continue
        ipath = next(
            (p for p in paths if any(r.search(p) for r in ires)), None
        )
        if not ipath:
            continue
        spath = next((p for p in paths if sre.search(p)), None) if sre else None
        return variant, kpath, ipath, spath
    return None


async def _extract_iso_file(iso: Path, inner: str, dest: Path) -> bool:
    """Extrae un fichero de la ISO sin montarla (7z > bsdtar)."""
    if dest.exists() and dest.stat().st_size:
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    inner = inner.lstrip("/")
    if shutil.which("7z"):
        cmd = ["7z", "x", "-so", str(iso), inner]
    elif shutil.which("bsdtar"):
        cmd = ["bsdtar", "-xOf", str(iso), inner]
    else:
        return False
    tmp = dest.with_name(dest.name + ".part")
    with tmp.open("wb") as fh:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=fh, stderr=asyncio.subprocess.DEVNULL
        )
        await proc.wait()
    if proc.returncode == 0 and tmp.stat().st_size:
        tmp.rename(dest)
        return True
    tmp.unlink(missing_ok=True)
    return False


async def ensure_assets(cfg: Config, name: str, paths: list[str]) -> tuple[str, bool]:
    """Si la ISO es un live distro soportado, extrae kernel+initrd(+squashfs)
    a assets/<slug>/ y devuelve (variant, tiene_squashfs). ("", False) si no."""
    matched = _match_layout(paths)
    if not matched:
        return "", False
    variant, kpath, ipath, spath = matched
    iso = cfg.iso_dir / name
    out = cfg.extract_dir / slugify(name)
    ok = await _extract_iso_file(iso, kpath, out / "vmlinuz") and (
        await _extract_iso_file(iso, ipath, out / "initrd")
    )
    if not ok:
        return "", False
    # squashfs: live-boot lo usa con fetch= y además es la raíz del modo NFS
    # (casper/live con netboot=nfs — el cliente no descarga nada a RAM).
    has_squashfs = bool(
        spath and await _extract_iso_file(iso, spath, out / "filesystem.squashfs")
    )
    if has_squashfs:
        # nfs/<slug>/<variant>/filesystem.squashfs — hardlink, sin copiar.
        # NFS no sigue symlinks fuera del export, por eso hardlink.
        nfs_dst = cfg.nfs_root / slugify(name) / variant / "filesystem.squashfs"
        if not nfs_dst.exists():
            nfs_dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(out / "filesystem.squashfs", nfs_dst)
            except OSError:
                await asyncio.to_thread(
                    shutil.copyfile, out / "filesystem.squashfs", nfs_dst
                )
    return variant, has_squashfs


def _boot_method(iso_type: str, size: int, variant: str) -> tuple[str, str]:
    if iso_type == "windows":
        return ("wimboot", "instalador Windows: no bootea por HTTP sin wimboot+wimlib")
    if iso_type == "util":
        if size < 1024**3:
            return ("memdisk", "se carga entero en RAM del cliente (sólo BIOS)")
        return ("sanboot", "demasiado grande para memdisk; sanboot es best-effort")
    if variant:
        return ("kernel", f"{variant}: kernel+initrd extraídos, fetch por HTTP")
    return ("sanboot", "arranque genérico SAN; puede fallar según la distro")


async def scan(cfg: Config) -> list[IsoInfo]:
    """Escanea iso_dir y devuelve la lista de ISOs clasificadas."""
    out: list[IsoInfo] = []
    for f in sorted(cfg.iso_dir.iterdir()):
        if f.suffix.lower() not in (".iso", ".img") or not f.is_file():
            continue
        paths = await _list_iso_paths(f)
        itype = _guess_type(f.name, paths)
        variant, has_sq = await ensure_assets(cfg, f.name, paths)
        method, note = _boot_method(itype, f.stat().st_size, variant)
        out.append(
            IsoInfo(f.name, f.stat().st_size, itype, method, note, variant, has_sq)
        )
    return out


async def import_iso(cfg: Config, filename: str, stream) -> IsoInfo:
    """Guarda una ISO subida (o copiada) en iso_dir y devuelve su ficha."""
    safe = Path(filename).name  # evita path traversal
    dest = cfg.iso_dir / safe
    with dest.open("wb") as fh:
        while chunk := await stream.read(1 << 20):
            fh.write(chunk)
    paths = await _list_iso_paths(dest)
    itype = _guess_type(safe, paths)
    variant, has_sq = await ensure_assets(cfg, safe, paths)
    method, note = _boot_method(itype, dest.stat().st_size, variant)
    return IsoInfo(safe, dest.stat().st_size, itype, method, note, variant, has_sq)


async def import_path(cfg: Config, path: str) -> IsoInfo:
    """Copia/mueve/enlaza una ISO desde una ruta local a iso_dir."""
    src = Path(path).expanduser().resolve()
    if src.suffix.lower() not in (".iso", ".img"):
        raise ValueError("Sólo se aceptan .iso / .img")
    if not src.is_file():
        raise FileNotFoundError(str(src))
    dest = cfg.iso_dir / src.name
    if src != dest:
        if cfg.import_mode == "move":
            shutil.move(str(src), dest)
        elif cfg.import_mode == "link":
            dest.unlink(missing_ok=True)
            dest.symlink_to(src)
        else:
            await asyncio.to_thread(shutil.copyfile, src, dest)
    paths = await _list_iso_paths(dest)
    itype = _guess_type(dest.name, paths)
    variant, has_sq = await ensure_assets(cfg, dest.name, paths)
    method, note = _boot_method(itype, dest.stat().st_size, variant)
    return IsoInfo(dest.name, dest.stat().st_size, itype, method, note, variant, has_sq)


async def delete_iso(cfg: Config, name: str) -> bool:
    target = cfg.iso_dir / Path(name).name
    if target.is_file():
        target.unlink()
        return True
    return False
