"""netbootd -- daemon principal.

Dos servidores HTTP en un solo proceso:

  - :8080 (0.0.0.0)  servidor de assets PXE: /menu.ipxe, /isos/*, /assets/*, /boot/*
                     Accesible desde la LAN (los clientes PXE lo necesitan).
  - :8081 (127.0.0.1) UI + API local. Sólo loopback: controlar el servidor
                     no debería exponerse a toda la red.

Ejecutar:  python -m netbootd.main   (o el servicio systemd netbootd.service)
"""
from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import dnsmasq, iso, logs, menu, network
from .clients import TRACKER
from .config import Config, load_config

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
SAFE_PORT = "8081"


class PowerRequest(BaseModel):
    action: str  # "start" | "stop"


class ImportRequest(BaseModel):
    path: str  # ruta local accesible por el daemon (drag&drop de la app Qt)


def build_ui_app(cfg: Config) -> FastAPI:
    """API + UI (loopback)."""
    app = FastAPI(title="netbootd", docs_url=None)

    @app.get("/api/status")
    async def status():
        net = network.detect(cfg.interface, cfg.server_ip)
        active = await dnsmasq.is_active(cfg)
        return {
            "active": active,
            "interface": net.interface if net else None,
            "ip": cfg.server_ip or (net.ip if net else None),
            "netmask": net.netmask if net else None,
            "wireless": bool(net and net.is_wireless),
            "iso_dir": str(cfg.iso_dir),
            "http_port": cfg.http_port,
            "ui_port": cfg.ui_port,
            "mock": cfg.mock_services,
        }

    @app.post("/api/power")
    async def power(req: PowerRequest):
        net = network.detect(cfg.interface, cfg.server_ip)
        if req.action == "start":
            if net is None:
                raise HTTPException(503, "No hay interfaz de red con IPv4 activa")
            msg = await dnsmasq.start(cfg, net)
            logs.publish("daemon", f"servidor PXE iniciado: {msg}")
            return {"active": True, "message": msg}
        if req.action == "stop":
            msg = await dnsmasq.stop(cfg)
            logs.publish("daemon", f"servidor PXE detenido: {msg}")
            return {"active": False, "message": msg}
        raise HTTPException(400, "action debe ser 'start' o 'stop'")

    @app.get("/api/isos")
    async def list_isos():
        return [i.dict() for i in await iso.scan(cfg)]

    @app.post("/api/isos/import")
    async def import_iso(req: ImportRequest):
        """Importa una ISO copiándola/moviéndola desde una ruta local.

        Preferible a /upload cuando la app (p.ej. el tray Qt) corre en el
        mismo equipo: evita re-copiar GBs por HTTP. Si el daemon no puede
        leer la ruta (ProtectHome, permisos) devuelve 403 y el cliente
        puede caer atrás a /upload.
        """
        try:
            info = await iso.import_path(cfg, req.path)
        except FileNotFoundError:
            raise HTTPException(404, "ruta no encontrada")
        except PermissionError:
            raise HTTPException(403, "el daemon no puede leer esa ruta")
        except ValueError as e:
            raise HTTPException(400, str(e))
        logs.publish("daemon", f"ISO importada: {info.name} ({info.size_human})")
        return info.dict()

    @app.post("/api/isos/upload")
    async def upload_iso(file: UploadFile):
        if not file.filename.lower().endswith((".iso", ".img")):
            raise HTTPException(400, "Sólo se aceptan .iso / .img")
        info = await iso.import_iso(cfg, file.filename, file)
        logs.publish("daemon", f"ISO importada: {info.name} ({info.size_human})")
        return info.dict()

    @app.delete("/api/isos/{name}")
    async def delete_iso(name: str):
        if not await iso.delete_iso(cfg, name):
            raise HTTPException(404, "ISO no encontrada")
        logs.publish("daemon", f"ISO eliminada: {name}")
        return {"ok": True}

    @app.get("/api/clients")
    async def clients():
        return TRACKER.list()

    @app.get("/api/logs/stream")
    async def stream(request: Request):
        async def gen():
            async for payload in logs.subscribe():
                yield f"data: {payload}\n\n"
                if await request.is_disconnected():
                    break

        return StreamingResponse(gen(), media_type="text/event-stream")

    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


def build_assets_app(cfg: Config) -> FastAPI:
    """Assets PXE accesibles desde la LAN."""
    app = FastAPI(title="netbootd-assets", docs_url=None)

    @app.middleware("http")
    async def track_clients(request, call_next):
        TRACKER.note_http(request.client.host, request.url.path)
        return await call_next(request)

    @app.get("/menu.ipxe", response_class=PlainTextResponse)
    async def ipxe_menu():
        net = network.detect(cfg.interface, cfg.server_ip)
        if net is None:
            return "#!ipxe\nshell\n"
        isos = await iso.scan(cfg)
        return menu.render_menu(cfg, cfg.server_ip or net.ip, isos)

    @app.get("/isos/{name}")
    async def serve_iso(name: str):
        target = cfg.iso_dir / Path(name).name
        if not target.is_file():
            raise HTTPException(404)
        return FileResponse(target, media_type="application/octet-stream")

    app.mount("/assets", StaticFiles(directory=cfg.extract_dir), name="assets")
    app.mount("/boot", StaticFiles(directory=cfg.tftp_root), name="boot")
    return app


async def _serve(app: FastAPI, host: str, port: int) -> None:
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    await uvicorn.Server(config).serve()


def main() -> None:
    cfg = load_config()

    async def runner():
        tail_task = None
        if cfg.dnsmasq_log.exists() and not cfg.mock_services:
            tail_task = asyncio.create_task(logs.tail_dnsmasq_log(cfg))
        try:
            await asyncio.gather(
                _serve(build_ui_app(cfg), "127.0.0.1", cfg.ui_port),
                _serve(build_assets_app(cfg), "0.0.0.0", cfg.http_port),
            )
        finally:
            if tail_task:
                tail_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await tail_task

    asyncio.run(runner())


if __name__ == "__main__":
    main()
