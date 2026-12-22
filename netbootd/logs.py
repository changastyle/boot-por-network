"""Streaming de logs hacia la UI via SSE.

Combina:
  - eventos internos del daemon (power on/off, ISOs subidas...)
  - el log de dnsmasq (fichero log-facility, tail -F)
"""
from __future__ import annotations

import asyncio
import contextlib
import json

from .clients import TRACKER
from .config import Config

_subscribers: set[asyncio.Queue] = set()


def publish(event: str, message: str) -> None:
    payload = json.dumps({"event": event, "message": message})
    for q in list(_subscribers):
        with contextlib.suppress(asyncio.QueueFull):
            q.put_nowait(payload)


async def subscribe():
    q: asyncio.Queue = asyncio.Queue(maxsize=500)
    _subscribers.add(q)
    try:
        while True:
            yield await q.get()
    finally:
        _subscribers.discard(q)


async def tail_dnsmasq_log(cfg: Config) -> None:
    """Stream del log de dnsmasq vía journald -> bus de eventos.

    dnsmasq corre con -k y sin log-facility, así que va a journald; el
    usuario 'netboot' lee gracias al grupo systemd-journal.
    """
    proc = await asyncio.create_subprocess_exec(
        "journalctl", "-f", "-n", "30", "-o", "cat",
        "-u", cfg.dnsmasq_unit,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    assert proc.stdout
    try:
        async for line in proc.stdout:
            text = line.decode(errors="replace").rstrip()
            TRACKER.feed_log_line(text)
            publish("dnsmasq", text)
    finally:
        proc.kill()
        await proc.wait()
