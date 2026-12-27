# Scripts del firmware

Scripts de apoyo para compilar, flashear, exportar y publicar el firmware.
Los scripts ejecutables ([`build_flash_monitor.py`](build_flash_monitor.py),
[`monitor.py`](monitor.py), [`build_upload_to_ota_server.py`](build_upload_to_ota_server.py)
y [`export_build_files.py`](export_build_files.py)) pueden ejecutarse desde
cualquier directorio: calculan la raíz del proyecto a partir de su propia
ubicación.

Los ficheros con prefijo `_` ([`_common.py`](_common.py) y
[`_esp_idf_env.py`](_esp_idf_env.py)) son módulos internos de apoyo que importan
los scripts anteriores; no están pensados para ejecutarse directamente.

## Requisito común: ESP-IDF

Los scripts que usan `idf.py` leen la ruta de ESP-IDF desde
[`config/esp32path.txt`](config/esp32path.txt). Si el fichero falta o la ruta no
resuelve a un directorio con `export.sh`/`export.fish`/`export.ps1`/`export.bat`,
el script muestra el error y se detiene.

Puedes partir de [`config/esp32path.txt.example`](config/esp32path.txt.example).
El valor puede ser la propia raíz de ESP-IDF (la carpeta que contiene
`export.sh`) o una carpeta que la contenga (p. ej. `$HOME/esp` si ESP-IDF está
en `$HOME/esp/esp-idf`). Admite:

- `~` y variables de entorno: `$HOME/esp/esp-idf`, `${HOME}/esp/esp-idf`
- comodines: `$HOME/esp/esp*`, `/opt/esp-idf-*`

Según la shell detectada se carga el export correspondiente
(`EXPORT_SCRIPT_NAMES`): `export.sh`, `export.fish`, `export.ps1` o `export.bat`.

---

## `build_flash_monitor.py`

Compila el firmware, lo flashea por USB y abre el monitor serie.

```bash
python3 scripts/build_flash_monitor.py
python3 scripts/build_flash_monitor.py -p /dev/ttyUSB0
python3 scripts/build_flash_monitor.py --port /dev/ttyACM0
```

Qué hace el script (no necesitas ejecutar `idf.py` a mano):

1. Comprueba que exista `scripts/config/esp32path.txt` y carga el entorno ESP-IDF.
2. Compila el firmware (`idf.py build`).
3. Flashea y abre el monitor serie (`idf.py [-p PUERTO] flash monitor`).

Puerto serie:

- `-p` / `--port` en la línea de comandos.
- Variables de entorno `ESP32_PORT` o `ESPPORT`.
- Fichero opcional `scripts/config/esp32port.txt` (primera línea no comentario).
- Si no se indica ninguno, `idf.py` lo autodetecta.

Para salir del monitor serie: `Ctrl+]`.

Solo necesita [`config/esp32path.txt`](config/esp32path.txt).
No requiere `ota_server.txt`.

---

## `monitor.py`

Abre el monitor serie del firmware sin compilar ni flashear.

```bash
python3 scripts/monitor.py
python3 scripts/monitor.py -p /dev/ttyUSB0
python3 scripts/monitor.py --port /dev/ttyACM0
```

Qué hace el script (no necesitas ejecutar `idf.py` a mano):

1. Comprueba que exista `scripts/config/esp32path.txt` y carga el entorno ESP-IDF.
2. Abre el monitor serie (`idf.py [-p PUERTO] monitor`).

El puerto serie se resuelve igual que en `build_flash_monitor.py` (`-p`/`--port`,
`ESP32_PORT`/`ESPPORT` o `config/esp32port.txt`); si no se indica, `idf.py` lo
autodetecta.

Para salir del monitor serie: `Ctrl+]`.

Solo necesita [`config/esp32path.txt`](config/esp32path.txt).

---

## `build_upload_to_ota_server.py`

Compila el firmware y lo publica en el servidor OTA.

```bash
python3 scripts/build_upload_to_ota_server.py
```

Qué hace el script (no necesitas ejecutar `idf.py` a mano):

1. Comprueba que existan `scripts/config/esp32path.txt`,
   `scripts/config/ota_server.txt` y `scripts/config/firmware_name.txt`.
2. Carga el entorno ESP-IDF y lee la configuración del servidor.
3. Limpia (`idf.py fullclean`, controlado por `apply_fullclean = True`) y
   compila (`idf.py build`).
4. Copia `build/<firmware_name>.bin` a `build/Firmware.bin`, comprueba que contiene
   la versión de `VERSION.h` y genera `build/Firmware.version.txt`.
5. Sube `Firmware.bin` y `Firmware.version.txt` por `rsync` (SSH) a
   `UPLOAD_REMOTE_OTA_PATH` (la ruta OTA sale de `ota_server.txt`). Si el
   proyecto define `CONFIG_FIRMWARE_VERSION_PRO` a 1, se sustituye `Server`
   por `ServerPro` en esa ruta.
6. Muestra la URL pública del firmware.

Variables ajustables al inicio del script:

- `only_print_variables = True`: muestra las variables detectadas y termina sin
  compilar ni subir.
- `apply_fullclean = False`: omite `idf.py fullclean` antes de compilar.
- `force_upload_without_version_check = True`: permite subir aunque el binario no
  contenga la versión esperada (solo para diagnosticar un falso negativo).

### `scripts/config/ota_server.txt`

Copia [`config/ota_server.txt.example`](config/ota_server.txt.example) y rellena
los datos (admite líneas `KEY=VALUE` y comentarios `#`):

```ini
UPLOAD_REMOTE_HOST=XX.XXX.XXX.XXX
UPLOAD_REMOTE_USER=XXXXXXXXXX
UPLOAD_REMOTE_PORT=XX
UPLOAD_REMOTE_OTA_PATH="/ruta/remota/del/servidor"
```

También se pueden definir como variables de entorno; tienen prioridad sobre el
fichero: `UPLOAD_REMOTE_HOST`, `UPLOAD_REMOTE_USER`, `UPLOAD_REMOTE_PORT` y
`UPLOAD_REMOTE_OTA_PATH`.

Requiere `rsync`, `ssh` y `python3` disponibles.

---

## `export_build_files.py`

Empaqueta en `build/export/` los binarios para flashear/distribuir y genera los
ficheros de información. Es un script de Bash aunque su extensión sea `.py`.

```bash
bash scripts/export_build_files.py
./scripts/export_build_files.py
```

Requiere:

- `scripts/config/esp32path.txt` para cargar el entorno ESP-IDF.
- `scripts/config/firmware_name.txt` con el nombre del firmware.
- Haber compilado antes (`build/flasher_args.json` y los binarios en `build/`).

Salida:

- `build/export/<firmware_name>.bin`
- `build/export/bootloader.bin`
- `build/export/partition-table.bin`
- `build/export/ota_data_initial.bin`
- `build/export/INFO/Firmware.version.txt`
- `build/export/INFO/PARTICIONES.txt`
- `build/export/INFO/readme.txt`

La carpeta `build/export/` se elimina y se vuelve a crear en cada ejecución.

---

## `_common.py`

Módulo compartido por `build_flash_monitor.py`, `monitor.py` y
`build_upload_to_ota_server.py`; no hace falta ejecutarlo a mano. Se apoya en
`_esp_idf_env.py` para el entorno y la ejecución de `idf.py`. Contiene:

- `PROJECT_ROOT`, `ESP32PORT_FILE` y `SERVER_TXT_FILE`: rutas comunes.
- `check_required_config_files(paths)`: comprueba que existan los ficheros de
  configuración indicados.
- `load_key_value_config(path)`: carga ficheros `KEY=VALUE` (comentarios `#`).
- `load_header_defines(*paths)`: preprocesa headers C del proyecto (`#define`,
  `#if`/`#ifdef`/`#elif`/`#else`, `#include "..."`, `#pragma once`, `defined()`,
  expansión de macros objeto y concatenación de literales) y devuelve un
  `HeaderDefines` para resolver valores condicionales como `VERSION` u
  `OTA_SERVER_URL_DEFAULT` igual que los compila el firmware. No asume macros
  específicas de un proyecto (p. ej. PRO o PROFILE): soporta cualquier
  `#define` condicional.
- `resolve_firmware_version(version_file, config_file=None)`: devuelve la
  versión compilada desde `VERSION.h` (preprocesando `CONFIG.h` si existe) y
  usa `VERSION_BASENAME` como fallback si no hay `VERSION`.
- `resolve_serial_port(argv=None)`: obtiene el puerto serie desde la línea de
  comandos, variables de entorno o `config/esp32port.txt`.
- `get_serial_port_args()`: resuelve el puerto, lo muestra y devuelve los
  argumentos `['-p', puerto]` para `idf.py` (o `[]` si es autodetección).
- `build_firmware(apply_fullclean=False)`: ejecuta `idf.py fullclean` (opcional)
  y `idf.py build`.

---

## `_esp_idf_env.py`

Módulo base compartido por el resto de scripts; no hace falta ejecutarlo a mano.
Contiene:

- `CONFIG_DIR`, `ESP32PATH_FILE` y `FIRMWARE_NAME_FILE`: rutas y ficheros de
  configuración.
- `EXPORT_SCRIPT_NAMES`: nombres de los scripts de export de ESP-IDF.
- `read_first_config_line()` y `get_firmware_name()`: lectura de la primera
  línea útil de un fichero de configuración y del nombre del firmware.
- `setup_esp_idf_environment()`: resuelve `esp32path.txt` (con `~`, variables y
  comodines), detecta la shell y carga el entorno del export correspondiente.
- `find_idf_command()` y `run_idf_command()`: localizan `idf.py` y lo ejecutan
  con el entorno cargado y la terminal heredada.
- `write_env_exports()`: escribe las sentencias `export`/`unset` del entorno en
  un fichero para aplicarlo desde shell.
- Modo CLI para scripts de shell:

```bash
python3 scripts/_esp_idf_env.py --write-env-exports /tmp/env_exports.sh
```

Escribe las sentencias `export`/`unset` necesarias para aplicar el entorno
ESP-IDF en la shell actual. Lo usa `export_build_files.py`.

---

## `fix_permission.sh`

Corrige permisos dentro del proyecto:

- Directorios: `755`
- Ficheros: `644`
- Scripts `*.sh` y `*.py`: `+x`

```bash
cd scripts
./fix_permission.sh
```

Ejecútalo **desde** la carpeta `scripts/`: el script usa `find ..`, por lo que
desde otra ubicación afectaría a la carpeta padre equivocada.

---

## Ficheros de configuración

| Fichero | Obligatorio en | Descripción |
|---|---|---|
| [`config/esp32path.txt`](config/esp32path.txt) | `build_flash_monitor.py`, `monitor.py`, `build_upload_to_ota_server.py`, `export_build_files.py` | Ruta de ESP-IDF; admite `~`, variables y comodines |
| [`config/firmware_name.txt`](config/firmware_name.txt) | `build_upload_to_ota_server.py`, `export_build_files.py` | Nombre del binario del firmware; debe coincidir con `project(<nombre>)` en `CMakeLists.txt` |
| [`config/ota_server.txt`](config/ota_server.txt) | `build_upload_to_ota_server.py` | Credenciales SSH y ruta remota OTA |
| [`config/esp32port.txt`](config/esp32port.txt) | No (opcional) | Puerto serie para `build_flash_monitor.py` y `monitor.py` |

Para los scripts que localizan el binario, crea `config/firmware_name.txt` a partir
de [`config/firmware_name.txt.example`](config/firmware_name.txt.example) con el
nombre del proyecto, por ejemplo:

```text
domoenchufes
```

Este nombre se usa para localizar `build/<firmware_name>.bin` y nombrar el
binario exportado.

Los ficheros reales de `config/` no se versionan (ver `.gitignore`); usa los
`*.example` como plantilla.
