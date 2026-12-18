"""Cliente del API local de netbootd + hilos Qt para polling y logs SSE."""
from __future__ import annotations

import json
import queue
import time
from pathlib import Path
from urllib.parse import quote

import requests
from PyQt6.QtCore import QThread, pyqtSignal

DEFAULT_API = "http://127.0.0.1:8081"


class ApiClient:
    def __init__(self, base: str = DEFAULT_API):
        self.base = base.rstrip("/")

    def status(self) -> dict:
        return requests.get(f"{self.base}/api/status", timeout=3).json()

    def power(self, action: str) -> dict:
        r = requests.post(f"{self.base}/api/power", json={"action": action}, timeout=10)
        r.raise_for_status()
        return r.json()

    def isos(self) -> list[dict]:
        return requests.get(f"{self.base}/api/isos", timeout=5).json()

    def clients(self) -> list[dict]:
        try:
            r = requests.get(f"{self.base}/api/clients", timeout=5)
            data = r.json() if r.status_code == 200 else []
            return data if isinstance(data, list) else []
        except requests.RequestException:
            return []

    def delete(self, name: str) -> None:
        requests.delete(f"{self.base}/api/isos/{quote(name)}", timeout=5).raise_for_status()

    def add_iso(self, path: str) -> dict:
        """Intenta import por ruta local; si el daemon no puede leerla, sube por HTTP."""
        try:
            r = requests.post(f"{self.base}/api/isos/import", json={"path": path}, timeout=120)
            r.raise_for_status()
            return r.json()
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code != 403:
                raise
        with open(path, "rb") as fh:
            r = requests.post(
                f"{self.base}/api/isos/upload",
                files={"file": (Path(path).name, fh)},
                timeout=None,
            )
            r.raise_for_status()
            return r.json()


class Poller(QThread):
    """Polling de /api/status e /api/isos cada N segundos."""
    status = pyqtSignal(dict)
    isos = pyqtSignal(list)
    clients = pyqtSignal(list)
    offline = pyqtSignal()

    def __init__(self, client: ApiClient, interval_ms: int = 2500):
        super().__init__()
        self.client = client
        self.interval_ms = interval_ms
        self._was_offline = False

    def run(self):
        while not self.isInterruptionRequested():
            try:
                self.status.emit(self.client.status())
                self.isos.emit(self.client.isos())
                self.clients.emit(self.client.clients())
                self._was_offline = False
            except Exception:
                if not self._was_offline:
                    self.offline.emit()
                    self._was_offline = True
            self.msleep(self.interval_ms)


class LogTail(QThread):
    """Lectura continua del stream SSE /api/logs/stream."""
    line = pyqtSignal(str, str)  # (evento, mensaje)

    def __init__(self, client: ApiClient):
        super().__init__()
        self.client = client

    def run(self):
        while not self.isInterruptionRequested():
            try:
                with requests.get(f"{self.client.base}/api/logs/stream", stream=True, timeout=None) as r:
                    for raw in r.iter_lines(decode_unicode=True):
                        if self.isInterruptionRequested():
                            return
                        if raw and raw.startswith("data: "):
                            data = json.loads(raw[6:])
                            self.line.emit(data.get("event", ""), data.get("message", ""))
            except Exception:
                time.sleep(3)  # daemon caído: reintentar


class ImportQueue(QThread):
    """Worker persistente que importa ISOs de forma secuencial.

    Evita crear un QThread por archivo (que al ser recolectado por el GC
    mientras corre bloquea el hilo GUI en su destructor -> congela la UI).
    """
    file_started = pyqtSignal(str)
    file_done = pyqtSignal(dict)
    file_failed = pyqtSignal(str, str)

    def __init__(self, client: ApiClient):
        super().__init__()
        self.client = client
        self._q: queue.Queue[str] = queue.Queue()

    def enqueue(self, path: str) -> None:
        self._q.put(path)

    def run(self):
        while not self.isInterruptionRequested():
            try:
                path = self._q.get(timeout=0.3)
            except queue.Empty:
                continue
            self.file_started.emit(path)
            try:
                self.file_done.emit(self.client.add_iso(path))
            except Exception as e:
                self.file_failed.emit(path, str(e))


class Action(QThread):
    """Ejecuta una llamada al API sin bloquear la GUI.

    El llamador debe mantener referencia hasta que emita finished/done;
    destruir un QThread en ejecución bloquea el hilo que lo destruye.
    """
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self):
        try:
            self.done.emit(self._fn())
        except Exception as e:
            self.failed.emit(str(e))
