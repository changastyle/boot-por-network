# NetBoot Studio — PXE / iPXE Server

![NetBoot Studio](readme/readme.png)

App de escritorio (daemon + UI web local) para arrancar máquinas por red
**sin pendrive**, orquestando herramientas existentes:

| Pieza              | Herramienta                       | Rol                                    |
|--------------------|-----------------------------------|----------------------------------------|
| ProxyDHCP + TFTP   | `dnsmasq`                         | oferta de arranque PXE, primer stage   |
| iPXE               | `undionly.kpxe` / `ipxe.efi`      | menú y arranque por HTTP               |
| HTTP assets        | `netbootd` (FastAPI)              | `/menu.ipxe`, `/isos/*`, `/assets/*`   |
| UI + API           | `netbootd` + web estática         | power, drag&drop de ISOs, logs SSE     |
| Permisos           | `systemd` + `polkit`              | la UI nunca corre como root            |

## Arquitectura de carpetas

```
BOOT-X-RED/
├── netbootd/                 # backend Python
│   ├── main.py               # FastAPI: UI(:8081) + assets(:8080)
│   ├── config.py             # netbootd.toml + defaults
│   ├── network.py            # detección de interfaz/IP (`ip -j`)
│   ├── dnsmasq.py            # render de conf + start/stop via systemctl
│   ├── iso.py                # escaneo, clasificación, importación de ISOs
│   ├── menu.py               # generación dinámica de menu.ipxe
│   └── logs.py               # SSE: journal/tail del log de dnsmasq
├── web/                      # UI estática (vanilla JS, sin build)
├── netboot_tray/             # app de bandeja PyQt6 (drag&drop de ISOs)
│   ├── api.py                # cliente REST + hilos polling/SSE
│   └── main.py               # QSystemTrayIcon + ventana principal
├── systemd/                  # netbootd.service + netboot-dnsmasq.service
├── polkit/50-netboot.rules   # user netboot solo gestiona unidades netboot-*
├── config/netbootd.toml      # ejemplo de configuración
├── scripts/
│   ├── install.sh            # instalación completa del daemon
│   ├── install-tray.sh       # instala el tray Qt (usuario, sin sudo)
│   ├── netboot-tray.desktop  # .desktop / autostart
│   ├── fetch-ipxe.sh         # binarios iPXE (paquete distro o build)
│   └── extract-wimboot.sh    # assets de Windows para wimboot
├── requirements.txt          # daemon
└── requirements-tray.txt     # PyQt6 + requests
```

## Instalación

```bash
sudo ./scripts/install.sh          # instala deps, usuario netboot, units, polkit
./scripts/install-tray.sh          # app de bandeja PyQt6 (sin sudo) + autostart
```

Dos frontends equivalentes sobre la misma API:

- **Tray Qt** (recomendado en escritorio): icono en la bandeja, ventana con
  botón de encendido, lista de ISOs que acepta drag&drop desde el gestor de
  archivos y logs en vivo. Ejecutar: `env PYTHONPATH=/opt/netboot \
  /opt/netboot/tray-venv/bin/python -m netboot_tray.main`
- **Web local**: `xdg-open http://127.0.0.1:8081`

El drag&drop del tray usa `POST /api/isos/import` (el daemon copia el fichero
local directamente, sin subir GBs por HTTP; si no puede leer la ruta por
permisos, cae atrás a `/api/isos/upload`).

El daemon corre como usuario **`netboot` sin privilegios**. Sólo puede
arrancar/parar las unidades `netboot-*.service` gracias a la regla polkit;
dnsmasq corre como servicio systemd aparte (root, como es habitual).

### Desarrollo sin root

```bash
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
NETBOOTD_CONFIG=config/dev.toml ./venv/bin/python -m netbootd.main
# con `mock_services = true` en dev.toml el botón funciona sin dnsmasq real
```

## Configuración dnsmasq generada (ProxyDHCP)

`netbootd` escribe `/var/lib/netboot/dnsmasq.conf` al arrancar el servicio:

```
port=0
interface=eth0
bind-dynamic
dhcp-range=192.168.1.0,proxy,255.255.255.0   # no reparte IPs: coexiste con el router
dhcp-match=set:ipxe,175
dhcp-match=set:efi64,option:client-arch,7
dhcp-match=set:bios,option:client-arch,0
dhcp-boot=tag:bios,tag:!ipxe,undionly.kpxe   # Legacy BIOS
dhcp-boot=tag:efi64,tag:!ipxe,ipxe.efi       # UEFI x86_64
dhcp-boot=tag:ipxe,http://192.168.1.10:8080/menu.ipxe  # ya es iPXE -> menú
enable-tftp
tftp-root=/var/lib/netboot/tftp
```

## Qué SÍ y qué NO arranca por HTTP directo

| Tipo de ISO                        | Método            | Resultado real                                |
|------------------------------------|-------------------|-----------------------------------------------|
| Ubuntu/Debian live (casper)        | kernel extraído   | ✅ fiable: `boot=casper fetch=<url-de-la-iso>` |
| Utilidades pequeñas (<1 GiB, BIOS) | `memdisk`         | ✅ si cabe en RAM del cliente                  |
| Otras live distros                 | `sanboot`         | ⚠️ best-effort; muchas no encuentran el medio |
| Windows (`sources/*.wim`)          | `wimboot`         | ⚠️ requiere `extract-wimboot.sh` + wimlib      |
| Instaladores con media check duro  | `sanboot`         | ❌ normalmente NO bootean sin reglas propias   |

La clase "kernel" extrae `vmlinuz`/`initrd` a `assets/<slug>/` y sirve la
ISO íntegra por HTTP para `fetch=`. Es el camino correcto para live distros;
`sanboot` de una ISO completa sólo funciona si el bootloader del medio
entiende el disco SAN iBFT/aBFT que inyecta iPXE.

## Firewall

```bash
sudo ufw allow 67/udp    # DHCP proxy (broadcasts del cliente)
sudo ufw allow 69/udp    # TFTP
sudo ufw allow 8080/tcp  # HTTP assets PXE
# el puerto 8081 (UI) NO se abre: sólo escucha en 127.0.0.1
```

## Limitaciones reales

- **Secure Boot**: `ipxe.efi` no está firmado por Microsoft. Opciones:
  desactivar Secure Boot (recomendado para laboratorio) o una cadena
  `shim.efi`+`grubx64.efi` firmada por la distro que cargue el menú.
- **Wi-Fi**: PXE precarga drivers de Ethernet del propio firmware; salvo
  UEFI con `Wi-Fi PxE` raro, **sólo funciona por cable**. La UI avisa si la
  interfaz activa es wireless.
- **Controladoras de red en instaladores**: que el firmware arranque por PXE
  no implica que el instalador/kernel tenga el driver de la NIC (p.ej. NICs
  Realtek nuevas en medios Windows viejos).
- **Windows**: bootear el instalador completo por red requiere wimboot +
  un share o HTTP para el `install.wim`/`install.esd`; el esqueleto prepara
  la entrada pero hay que ejecutar `extract-wimboot.sh`.
- **memdisk** carga la ISO entera en RAM: impensable para una ISO de 5 GB y
  sólo disponible en modo BIOS (en UEFI no aplica).
- **Rendimiento**: `FileResponse` de Python sirve ISOs correctamente pero sin
  sendfile async sofisticado; para producción pon `nginx`/`darkhttpd` delante
  de `/isos` y `/assets`.

## Licencia

MIT (ver `LICENSE`). dnsmasq e iPXE tienen sus propias licencias GPL;
NetBoot Studio se distribuye como MIT, compatible al enlazarse por procesos.
