"""NetBoot Studio — app de bandeja (PyQt6).

Corre como usuario de escritorio y habla con netbootd (127.0.0.1:8081).
Arrastra .iso desde tu gestor de archivos a la lista para importarlas.

Ejecutar:  python -m netboot_tray.main
"""
from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMainWindow, QMenu, QPlainTextEdit, QPushButton, QSystemTrayIcon,
    QTableWidget, QTableWidgetItem, QTextBrowser, QHeaderView,
    QVBoxLayout, QWidget, QMessageBox, QAbstractItemView,
)

from .api import Action, ApiClient, ImportQueue, LogTail, Poller

ISO_EXT = (".iso", ".img")

QSS = """
* { font-family: 'Inter', 'Segoe UI', 'Noto Sans', sans-serif; font-size: 13px; }
QMainWindow, QWidget { background: #14161f; color: #d7dbe7; }
QFrame#panel, QFrame#card {
    background: #1d2030; border: 1px solid #2e3450; border-radius: 10px;
}
QFrame#dropzone {
    background: #1d2030; border: 2px dashed #2e3450; border-radius: 10px;
}
QFrame#dropzone[over="true"] { border-color: #3ddc84; background: #1a2b21; }
QLabel#title { font-size: 16px; font-weight: 700; }
QLabel#muted { color: #8b91a8; }
QLabel#section {
    color: #8b91a8; font-size: 11px; font-weight: 600;
    letter-spacing: 1px; text-transform: uppercase;
}
QLabel#statusOn  { color: #3ddc84; font-weight: 700; font-size: 14px; }
QLabel#statusOff { color: #8b91a8; font-weight: 700; font-size: 14px; }
QLabel#factKey { color: #8b91a8; }
QLabel#factVal {
    font-family: ui-monospace, 'Cascadia Mono', monospace; font-size: 12px;
    color: #e8ecf5; font-weight: 600;
}
QLabel#urlVal {
    font-family: ui-monospace, 'Cascadia Mono', monospace; font-size: 13px;
    color: #6fe3a5; font-weight: 700;
}
QPushButton#copy {
    background: #232840; border: 1px solid #2e3450; border-radius: 5px;
    color: #8b91a8; font-size: 13px; padding: 2px 7px;
}
QPushButton#copy:hover { color: #d7dbe7; border-color: #3ddc84; }
QLabel#warn { color: #f4c86b; background: #3a2f14;
              border: 1px solid #6b5322; border-radius: 6px; padding: 6px; }

QTableWidget {
    background: #1d2030; alternate-background-color: #232840;
    border: 1px solid #2e3450; border-radius: 8px;
    gridline-color: transparent;
}
QTableWidget::item { padding: 6px; border: none; }
QTableWidget::item:selected { background: #2e3450; }
QHeaderView::section {
    background: #1d2030; color: #8b91a8; border: none;
    border-bottom: 1px solid #2e3450;
    padding: 6px; font-size: 11px; font-weight: 600;
}
QTableCornerButton::section { background: #1d2030; border: none; }

QPlainTextEdit {
    background: #0e1018; color: #9fb0d0;
    border: 1px solid #2e3450; border-radius: 8px;
    font-family: ui-monospace, 'Cascadia Mono', monospace; font-size: 12px;
}

QMenu { background: #1d2030; border: 1px solid #2e3450; padding: 4px; }
QMenu::item { padding: 6px 20px; border-radius: 4px; }
QMenu::item:selected { background: #2e3450; }
QToolTip { background: #232840; color: #d7dbe7; border: 1px solid #2e3450; }

QPushButton#link {
    background: transparent; border: none; color: #6fb3ff;
    text-decoration: underline; padding: 2px;
}
QPushButton#link:hover { color: #9ecbff; }
QTextBrowser { background: #1d2030; border: 1px solid #2e3450; border-radius: 8px; }
"""

BADGE = {
    "linux":       ("#1d3f2c", "#6fe3a5"),
    "windows":     ("#1c3a5e", "#6fb3ff"),
    "util":        ("#4a3a14", "#ffd76f"),
    "desconocido": ("#3a3d55", "#8b91a8"),
}

INSTRUCTIONS_HTML = """
<style>
  body { color:#d7dbe7; font-size:13px; }
  h3 { color:#3ddc84; margin-bottom:4px; }
  h4 { color:#8b91a8; margin:12px 0 4px; }
  table { border-collapse:collapse; }
  td,th { border:1px solid #2e3450; padding:4px 10px; }
  th { color:#8b91a8; }
  code { color:#6fe3a5; font-family:monospace; }
  .warn { color:#f4c86b; }
  li { margin:4px 0; }
</style>

<h3>Cómo arrancar un PC por red</h3>
<p><b>Requisito previo:</b> conecta la PC cliente por <b>cable Ethernet</b> a la
misma red que este equipo. <span class="warn">PXE no funciona por Wi-Fi</span>
en la práctica (los firmwares sólo traen driver de la NIC cableada).</p>

<h4>1. Enciende el servidor aquí</h4>
<p>Pulsa el botón de encendido: el estado debe quedar
<b style="color:#3ddc84">Servidor ACTIVO</b> (arranca dnsmasq en modo
ProxyDHCP + TFTP).</p>

<h4>2. Entra al setup de la PC cliente</h4>
<table>
  <tr><th>Marca</th><th>Tecla setup</th><th>Menú de arranque rápido</th></tr>
  <tr><td>Dell</td><td>F2</td><td>F12</td></tr>
  <tr><td>HP</td><td>F10 / Esc</td><td>F9</td></tr>
  <tr><td>Lenovo</td><td>F1 / F2</td><td>F12</td></tr>
  <tr><td>ASUS</td><td>F2 / Del</td><td>Esc / F8</td></tr>
  <tr><td>Acer</td><td>F2 / Del</td><td>F12</td></tr>
  <tr><td>Genérica</td><td>Del / F2</td><td>F11 / F12</td></tr>
</table>

<h4>3. Dentro del setup</h4>
<ul>
  <li><b>Desactiva Secure Boot</b> — los binarios iPXE no están firmados por
      Microsoft (la alternativa es una cadena shim+grub de la distro).</li>
  <li><b>Activa el arranque por red</b>: aparece como
      <code>Network Boot</code> / <code>PXE Boot</code> / <code>Boot from LAN</code>
      / <code>Network Stack</code> (UEFI) o <code>PXE ROM</code> (Legacy).</li>
  <li>Modo <b>UEFI</b> recomendado; Legacy BIOS también funciona
      (usa <code>undionly.kpxe</code>).</li>
</ul>

<h4>4. Arranca por red</h4>
<p>Guarda y sal del setup, o usa el <b>menú de arranque rápido</b>
(F12/F9/Esc) y elige la entrada <code>IPv4 Network</code> / <code>PXE</code> /
el nombre de la tarjeta de red.</p>

<h4>Qué debería pasar</h4>
<ul>
  <li>La PC pide IP por DHCP → el router se la da + este equipo ofrece el
      arranque PXE (en los logs verás <code>DHCPDISCOVER</code>).</li>
  <li>Descarga <code>ipxe.efi</code>/<code>undionly.kpxe</code> por TFTP.</li>
  <li>iPXE carga <code>menu.ipxe</code> por HTTP → aparece el menú con tus ISOs.</li>
  <li>Eliges una ISO → se sirve por HTTP (sanboot / memdisk / wimboot).</li>
</ul>

<h4>Problemas comunes</h4>
<ul>
  <li><b>"No bootable device"</b> → PXE deshabilitado o Secure Boot activo.</li>
  <li><b>Coge IP pero no descarga</b> → firewall de este equipo:
      <code>sudo ufw allow 67/udp &amp;&amp; sudo ufw allow 69/udp &amp;&amp;
      sudo ufw allow 8080/tcp</code></li>
  <li><b>El menú carga pero la ISO no arranca</b> → <code>sanboot</code> es
      best-effort; distros live tipo Ubuntu/Mint funcionan mejor con kernel
      extraído (<code>casper</code>), y Windows requiere
      <code>scripts/extract-wimboot.sh</code>.</li>
  <li><b>Cliente por Wi-Fi</b> → no funcionará; usa cable.</li>
</ul>
"""


class InstructionsDialog(QDialog):
    """Popup no modal con las instrucciones de arranque por red."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Instrucciones de uso — NetBoot Studio")
        self.resize(560, 640)
        browser = QTextBrowser()
        browser.setHtml(INSTRUCTIONS_HTML)
        browser.setOpenExternalLinks(False)
        close = QPushButton("Cerrar")
        close.setStyleSheet(
            "background:#232840; border:1px solid #2e3450; border-radius:6px;"
            "padding:6px 18px;")
        close.clicked.connect(self.accept)
        lay = QVBoxLayout(self)
        lay.addWidget(browser)
        lay.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)


def make_icon(active: bool) -> QIcon:
    """Icono de bandeja dibujado al vuelo: pendrive USB con el símbolo ⏻.
    Verde = servidor activo, rojo = apagado."""
    px = QPixmap(64, 64)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor("#3ddc84" if active else "#ff5c6c")

    # conector USB (metal)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#9aa2b8"))
    p.drawRoundedRect(QRectF(25, 4, 14, 12), 2, 2)
    p.setBrush(QColor("#6c7490"))           # contactos
    p.drawRect(QRectF(28, 7, 3, 4))
    p.drawRect(QRectF(33, 7, 3, 4))

    # cuerpo del pendrive
    body = QRectF(18, 14, 28, 44)
    pen = QPen(color)
    pen.setWidth(3)
    p.setPen(pen)
    p.setBrush(QColor("#232840"))
    p.drawRoundedRect(body, 7, 7)

    # símbolo de encendido (arco + línea vertical)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(32, 21, 32, 31)                              # "I"
    p.drawArc(QRectF(25, 26, 14, 14), 115 * 16, 310 * 16)   # "O" abierta arriba
    p.end()
    return QIcon(px)


def _iso_urls(mime) -> list[str]:
    return [u.toLocalFile() for u in mime.urls()
            if u.isLocalFile() and u.toLocalFile().lower().endswith(ISO_EXT)]


class DropZone(QFrame):
    """Zona punteada que acepta soltar .iso/.img desde el gestor de archivos."""
    filesDropped = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName("dropzone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(90)
        lbl = QLabel("Arrastra y suelta tus archivos .iso aquí\n"
                     "se añaden a la carpeta de imágenes")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("color: #8b91a8; border: none; background: transparent;")
        lay = QVBoxLayout(self)
        lay.addWidget(lbl)

    def _over(self, on: bool):
        self.setProperty("over", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if _iso_urls(e.mimeData()):
            self._over(True)
            e.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dragLeaveEvent(self, e):
        self._over(False)

    def dropEvent(self, e):
        self._over(False)
        if paths := _iso_urls(e.mimeData()):
            self.filesDropped.emit(paths)
            e.acceptProposedAction()


class IsoTable(QTableWidget):
    """Tabla de ISOs que también acepta drag&drop."""
    filesDropped = pyqtSignal(list)

    def __init__(self):
        super().__init__(0, 5)
        self.setHorizontalHeaderLabels(["Nombre", "Tamaño", "Tipo", "Arranque", ""])
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(4, 36)
        self.verticalHeader().setVisible(False)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.verticalHeader().setDefaultSectionSize(34)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e):
        if _iso_urls(e.mimeData()):
            e.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        if paths := _iso_urls(e.mimeData()):
            self.filesDropped.emit(paths)
            e.acceptProposedAction()


def badge(text: str, kind: str) -> QWidget:
    bg, fg = BADGE.get(kind, BADGE["desconocido"])
    lbl = QLabel(text)
    lbl.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:9px;"
                      "padding:2px 10px; font-weight:600; font-size:11px;")
    w = QWidget()
    w.setStyleSheet("background: transparent;")
    lay = QHBoxLayout(w)
    lay.setContentsMargins(4, 0, 0, 0)
    lay.addWidget(lbl)
    lay.addStretch()
    return w


class MainWindow(QMainWindow):
    def __init__(self, client: ApiClient):
        super().__init__()
        self.client = client
        self.active = False
        self.setWindowTitle("NetBoot Studio — PXE / iPXE Server")
        self.resize(860, 620)

        # ---- panel lateral ------------------------------------------------
        self.power = QPushButton("⏻")
        self.power.setFixedSize(110, 110)
        self.power.setCursor(Qt.CursorShape.PointingHandCursor)
        self.power.setToolTip("Encender / apagar el servidor PXE")
        self.power.clicked.connect(self.toggle_power)
        self._style_power(False)

        self.status_label = QLabel("Servidor APAGADO")
        self.status_label.setObjectName("statusOff")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = QLabel("ProxyDHCP · TFTP · HTTP")
        sub.setObjectName("muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # tarjeta RED LOCAL
        self.facts: dict[str, QLabel] = {}
        card = QFrame()
        card.setObjectName("card")
        grid = QGridLayout(card)
        grid.setContentsMargins(14, 10, 14, 14)
        grid.setVerticalSpacing(8)
        grid.setHorizontalSpacing(12)
        grid.addWidget(self._section("Red local"), 0, 0, 1, 3)

        # URL del servidor HTTP que usan los clientes PXE (con copiar)
        url_k = QLabel("URL servidor")
        url_k.setObjectName("factKey")
        self.url_val = QLabel("—")
        self.url_val.setObjectName("urlVal")
        copy_btn = QPushButton("⧉")
        copy_btn.setObjectName("copy")
        copy_btn.setFixedWidth(30)
        copy_btn.setToolTip("Copiar URL")
        copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_btn.clicked.connect(self._copy_url)
        grid.addWidget(url_k, 1, 0)
        grid.addWidget(self.url_val, 2, 0, 1, 2)
        grid.addWidget(copy_btn, 2, 2)

        for row, key in enumerate(
                ["dnsmasq", "HTTP", "TFTP", "Interfaz", "IP"], start=3):
            k = QLabel(key)
            k.setObjectName("factKey")
            v = QLabel("—")
            v.setObjectName("factVal")
            v.setAlignment(Qt.AlignmentFlag.AlignRight)
            grid.addWidget(k, row, 0)
            grid.addWidget(v, row, 1, 1, 2)
            self.facts[key] = v

        # tarjeta carpeta de imágenes
        card2 = QFrame()
        card2.setObjectName("card")
        gl2 = QVBoxLayout(card2)
        gl2.setContentsMargins(14, 10, 14, 14)
        gl2.setSpacing(6)
        gl2.addWidget(self._section("Carpeta de imágenes"))
        self.isodir = QLabel("—")
        self.isodir.setObjectName("factVal")
        self.isodir.setWordWrap(True)
        gl2.addWidget(self.isodir)

        # tarjeta clientes PXE vistos
        card3 = QFrame()
        card3.setObjectName("card")
        gl3 = QVBoxLayout(card3)
        gl3.setContentsMargins(14, 10, 14, 14)
        gl3.setSpacing(6)
        gl3.addWidget(self._section("Clientes PXE"))
        self.clients_list = QLabel("ninguno visto aún")
        self.clients_list.setObjectName("factVal")
        self.clients_list.setStyleSheet(
            "font-family:ui-monospace,monospace; font-size:11px; color:#e8ecf5;")
        self.clients_list.setWordWrap(True)
        self.clients_list.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        gl3.addWidget(self.clients_list)

        self.wifi_warn = QLabel("Interfaz Wi-Fi: PXE suele requerir Ethernet — "
                                "ver Instrucciones de uso")
        self.wifi_warn.setObjectName("warn")
        self.wifi_warn.setWordWrap(True)
        self.wifi_warn.hide()

        side = QVBoxLayout()
        side.addWidget(self.power, alignment=Qt.AlignmentFlag.AlignCenter)
        side.addWidget(self.status_label)
        side.addWidget(sub)
        side.addSpacing(8)
        side.addWidget(card)
        side.addWidget(card2)
        side.addWidget(card3)
        side.addWidget(self.wifi_warn)
        side.addStretch()
        side_w = QWidget()
        side_w.setLayout(side)
        side_w.setFixedWidth(250)

        # ---- contenido ----------------------------------------------------
        header = QHBoxLayout()
        t = QLabel("NetBoot Studio")
        t.setObjectName("title")
        s = QLabel("PXE / iPXE Server")
        s.setObjectName("muted")
        header.addWidget(t)
        header.addWidget(s)
        header.addStretch()
        link = QPushButton("Instrucciones de uso")
        link.setObjectName("link")
        link.setCursor(Qt.CursorShape.PointingHandCursor)
        link.clicked.connect(self.show_instructions)
        header.addWidget(link)

        self.dropzone = DropZone()
        self.dropzone.filesDropped.connect(self.import_files)

        self.table = IsoTable()
        self.table.filesDropped.connect(self.import_files)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._iso_menu)

        self.logs = QPlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.setMaximumBlockCount(1000)

        right = QVBoxLayout()
        right.addLayout(header)
        right.addWidget(self.dropzone)
        right.addWidget(self._section("Imágenes disponibles"))
        right.addWidget(self.table, stretch=3)
        right.addWidget(self._section("Logs del servidor"))
        right.addWidget(self.logs, stretch=2)
        right_w = QWidget()
        right_w.setLayout(right)

        body = QHBoxLayout()
        body.addWidget(side_w)
        body.addSpacing(6)
        body.addWidget(right_w)
        w = QWidget()
        w.setLayout(body)
        self.setCentralWidget(w)

        # ---- estado + hilos ----------------------------------------------
        self._tasks: list[Action] = []
        self._pending: set[str] = set()   # nombres de ISOs importándose ahora
        self._last_isos: list[dict] = []

        # Cola de importación: UN worker persistente procesa los ficheros
        # soltados de uno en uno -> la GUI nunca se bloquea copiando GBs.
        self.importer = ImportQueue(client)
        self.importer.file_started.connect(self._import_started)
        self.importer.file_done.connect(self._import_done)
        self.importer.file_failed.connect(self._import_failed)
        self.importer.start()

        self.poller = Poller(client)
        self.poller.status.connect(self.on_status)
        self.poller.isos.connect(self.on_isos)
        self.poller.clients.connect(self.on_clients)
        self.poller.offline.connect(lambda: self._set_status("daemon no responde", False))
        self.poller.start()

        self.logtail = LogTail(client)
        self.logtail.line.connect(lambda ev, msg: self.log(f"[{ev}] {msg}"))
        self.logtail.start()

    @staticmethod
    def _section(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("section")
        return lbl

    # ---- acciones ---------------------------------------------------------

    def _run(self, fn, ok=None):
        act = Action(fn)
        self._tasks.append(act)
        act.done.connect(lambda r: ok and ok(r))
        act.failed.connect(lambda e: (self.log(f"error: {e}"),
                                      QMessageBox.warning(self, "NetBoot", e)))
        act.finished.connect(lambda: self._tasks.remove(act))
        act.finished.connect(act.deleteLater)
        act.start()

    def show_instructions(self):
        dlg = InstructionsDialog(self)
        dlg.exec()

    def toggle_power(self):
        self.power.setEnabled(False)
        self._run(lambda: self.client.power("stop" if self.active else "start"),
                  ok=lambda r: (self.log(f"power: {r.get('message')}"),
                                self.power.setEnabled(True)))

    def import_files(self, paths: list[str]):
        for p in paths:
            self.log(f"en cola: {Path(p).name}")
            self.importer.enqueue(p)

    def _import_started(self, path: str):
        name = Path(path).name
        self._pending.add(name)
        self.log(f"importando {name}…")
        self.on_isos(self._last_isos)

    def _import_done(self, info: dict):
        self._pending.discard(info["name"])
        self.log(f"OK: {info['name']} → {info['type']} ({info['boot_method']})")
        self.on_isos(self._last_isos)

    def _import_failed(self, path: str, err: str):
        self._pending.discard(Path(path).name)
        self.log(f"error importando {Path(path).name}: {err}")

    def delete_iso(self, name: str):
        if QMessageBox.question(self, "Eliminar",
                                f"¿Eliminar {name}?") != QMessageBox.StandardButton.Yes:
            return
        self._run(lambda: self.client.delete(name), ok=lambda _: self.log(f"eliminada {name}"))

    def _iso_menu(self, pos):
        item = self.table.itemAt(pos)
        if not item:
            return
        menu = QMenu(self)
        act = QAction("Eliminar", self)
        act.triggered.connect(lambda: self.delete_iso(item.data(Qt.ItemDataRole.UserRole)))
        menu.addAction(act)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ---- actualización ----------------------------------------------------

    def _style_power(self, on: bool):
        color = "#3ddc84" if on else "#ff5c6c"
        self.power.setStyleSheet(f"""
            QPushButton {{
                border: 3px solid {color}; border-radius: 55px;
                color: {color}; font-size: 44px;
                background: {'#1f5c3d' if on else '#232840'};
            }}
            QPushButton:hover {{ background: {'#26714c' if on else '#2c3252'}; }}
        """)

    def _set_status(self, text: str, active: bool):
        self.status_label.setText(text)
        self.status_label.setObjectName("statusOn" if active else "statusOff")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _copy_url(self):
        if url := self.url_val.text():
            QApplication.clipboard().setText(url)
            self.log(f"URL copiada: {url}")

    def on_status(self, s: dict):
        self.active = s.get("active", False)
        self._style_power(self.active)
        self._set_status("Servidor ACTIVO" if self.active else "Servidor APAGADO",
                         self.active)
        on_css = "color:#3ddc84; font-family:ui-monospace,monospace; font-size:12px; font-weight:700;"
        off_css = "color:#8b91a8; font-family:ui-monospace,monospace; font-size:12px; font-weight:600;"
        for key, text in (
            ("dnsmasq", "activo" if self.active else "detenido"),
            ("HTTP", f":{s.get('http_port')} activo" if self.active else "detenido"),
            ("TFTP", "activo (udp/69)" if self.active else "detenido"),
        ):
            self.facts[key].setText(text)
            self.facts[key].setStyleSheet(on_css if self.active else off_css)
        iface = s.get("interface")
        kind = "Wi-Fi" if s.get("wireless") else "Ethernet cable"
        self.facts["Interfaz"].setText(f"{iface} ({kind})" if iface else "—")
        self.facts["IP"].setText(s.get("ip") or "—")
        ip, port = s.get("ip"), s.get("http_port", 8080)
        self.url_val.setText(f"http://{ip}:{port}" if ip else "—")
        self.isodir.setText(s.get("iso_dir") or "—")
        self.wifi_warn.setVisible(bool(s.get("wireless")))

        # sincroniza el icono de bandeja
        if tray := getattr(self, "_tray", None):
            tray.setIcon(make_icon(self.active))
            tray.setToolTip("NetBoot Studio — " + ("ACTIVO" if self.active else "apagado"))

    def on_isos(self, isos: list[dict]):
        self._last_isos = isos
        known_names = {i["name"] for i in isos}
        pending = self._pending - known_names
        current = [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole)
                   for r in range(self.table.rowCount())]
        if set(current) == (known_names | pending):
            return
        self.table.setRowCount(0)
        for i in isos:
            self._add_row(i["name"], i["size_human"], i["type"],
                          i["boot_method"], i.get("note") or "")
        for name in pending:
            self._add_row(name, "…", "desconocido", "importando…", "copiando a la carpeta de imágenes")

    def _add_row(self, name, size, itype, method, note):
        r = self.table.rowCount()
        self.table.insertRow(r)
        cell = QTableWidgetItem(name)
        cell.setData(Qt.ItemDataRole.UserRole, name)
        cell.setToolTip(note)
        self.table.setItem(r, 0, cell)
        self.table.setItem(r, 1, QTableWidgetItem(size))
        self.table.setCellWidget(r, 2, badge(itype, itype))
        self.table.setItem(r, 3, QTableWidgetItem(method))
        btn = QPushButton("✕")
        btn.setStyleSheet("background:none; border:none; color:#ff5c6c; font-size:14px;")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _, n=name: self.delete_iso(n))
        self.table.setCellWidget(r, 4, btn)

    def on_clients(self, clients: list[dict]):
        if not clients:
            self.clients_list.setText("ninguno visto aún")
            self.clients_list.setToolTip("")
            return
        lines = []
        for c in clients[:5]:
            if not isinstance(c, dict):
                continue
            who = c["mac"] or c["ip"] or "?"
            ago = f"{c['ago_s']}s" if c["ago_s"] < 60 else f"{c['ago_s']//60}min"
            dot = "●" if c["active"] else "○"
            action = c["last_action"][:26]
            lines.append(f"{dot} {who}\n   {action} · {ago}")
        self.clients_list.setText("\n".join(lines))
        self.clients_list.setToolTip("\n".join(
            f"{c['mac'] or '?'} / {c['ip'] or '?'}: " + ", ".join(c["events"])
            for c in clients))

    def log(self, msg: str):
        self.logs.appendPlainText(msg)

    def closeEvent(self, e):
        # cerrar la ventana no mata la app: sigue viva en la bandeja
        e.ignore()
        self.hide()


def main() -> int:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("NetBoot Studio")
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)

    client = ApiClient()
    win = MainWindow(client)

    tray = QSystemTrayIcon(make_icon(False), app)
    win._tray = tray
    menu = QMenu()
    act_show = QAction("Mostrar ventana", app)
    act_show.triggered.connect(win.showNormal)
    act_power = QAction("Encender / apagar", app)
    act_power.triggered.connect(win.toggle_power)
    act_help = QAction("Instrucciones de uso", app)
    act_help.triggered.connect(win.show_instructions)
    act_quit = QAction("Salir", app)
    act_quit.triggered.connect(app.quit)
    for a in (act_show, act_power, act_help, act_quit):
        menu.addAction(a)
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda r: win.setVisible(not win.isVisible())
        if r == QSystemTrayIcon.ActivationReason.Trigger else None)
    tray.show()

    def shutdown():
        for t in (win.poller, win.logtail, win.importer):
            t.requestInterruption()
        for t in (win.poller, win.logtail, win.importer):
            t.wait(2000)

    app.aboutToQuit.connect(shutdown)

    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
