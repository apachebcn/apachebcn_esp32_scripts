#!/usr/bin/env bash
#
# export_build_files
#
# Copia a ./build/export/ los ficheros generados por la compilación (listos
# para flashear/distribuir) y genera PARTICIONES.txt con el mapeo
# "Filename   Dirección" a partir de build/flasher_args.json (la fuente de
# verdad de las direcciones de flasheo que usa esptool).
#
# Uso:
#   ./export_build_files
#

set -euo pipefail

# ── Ruta raíz del proyecto (carpeta padre de scripts/) ───────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="$SCRIPT_DIR/build"
EXPORT_DIR="$BUILD_DIR/export"
INFO_DIR="$EXPORT_DIR/INFO"
FLASHER_ARGS="$BUILD_DIR/flasher_args.json"
VERSION_FILE="$SCRIPT_DIR/VERSION.h"
CONFIG_FILE="$SCRIPT_DIR/CONFIG.h"
ESP_IDF_ENV_HELPER="$SCRIPT_DIR/scripts/_esp_idf_env.py"

# ── Cargar entorno ESP-IDF (según esp32path.txt y la shell) ───────────────
ENV_EXPORTS_FILE="$(mktemp)"
trap 'rm -f "$ENV_EXPORTS_FILE"' EXIT

if ! python3 "$ESP_IDF_ENV_HELPER" --write-env-exports "$ENV_EXPORTS_FILE"; then
    exit 1
fi

# shellcheck disable=SC1090
. "$ENV_EXPORTS_FILE"
rm -f "$ENV_EXPORTS_FILE"
trap - EXIT

# ── Nombre del firmware/config ────────────────────────────────────────────
FIRMWARE_NAME="$(python3 "$ESP_IDF_ENV_HELPER" --get-firmware-name)"
echo "📌 Firmware: ${FIRMWARE_NAME}"

# ── Comprobación de que el proyecto está compilado ────────────────────────
if [ ! -f "$FLASHER_ARGS" ]; then
    echo "❌ No encuentro build/flasher_args.json. Compila primero (idf.py build)." >&2
    exit 1
fi

# ── Limpiar y crear la carpeta de exportación ─────────────────────────────
# Se elimina por completo para garantizar que los ficheros exportados son
# siempre los recientes y no quedan restos de exportaciones anteriores.
echo "🧹 Eliminando carpeta de exportación anterior: $EXPORT_DIR"
rm -rf "$EXPORT_DIR"
mkdir -p "$EXPORT_DIR"
# Subcarpeta INFO donde se alojan los ficheros de información (*.txt)
mkdir -p "$INFO_DIR"

echo "📦 Exportando ficheros de build/ → build/export/"
echo "📄 Ficheros de información (*.txt) → build/export/INFO/"

# ── Copiar ficheros de firmware ───────────────────────────────────────────
SOURCE_BIN="${BUILD_DIR}/${FIRMWARE_NAME}.bin"
if [ ! -f "$SOURCE_BIN" ]; then
    echo "❌ No encuentro el binario del firmware: ${SOURCE_BIN}" >&2
    exit 1
fi
cp "$SOURCE_BIN" "$EXPORT_DIR/$(basename "$SOURCE_BIN")"
cp "$BUILD_DIR/bootloader/bootloader.bin"           "$EXPORT_DIR/bootloader.bin"
cp "$BUILD_DIR/partition_table/partition-table.bin" "$EXPORT_DIR/partition-table.bin"
cp "$BUILD_DIR/ota_data_initial.bin"                "$EXPORT_DIR/ota_data_initial.bin"

# ── Generar Firmware.version.txt ─────────────────────────────────────────
# NO se copia del build: build/Firmware.version.txt solo se regenera al subir
# al VPS y puede estar desactualizado. Se genera desde VERSION.h y
# CONFIG.h con la MISMA lógica que upload_firmware_visor.py.
python3 - "$VERSION_FILE" "$CONFIG_FILE" "$INFO_DIR/Firmware.version.txt" <<'PY'
import re
import sys

version_file, config_file, out_path = sys.argv[1], sys.argv[2], sys.argv[3]

def extract_define_value(file_path, define_name):
    """Extrae el valor de un #define simple (ignora indentación)."""
    with open(file_path, 'r') as f:
        for line in f:
            match = re.match(rf'^\s*#define\s+{define_name}\s+(.*)', line)
            if match:
                value = match.group(1).strip()
                if value.startswith('"') and value.endswith('"'):
                    value = value[1:-1]
                return value
    return None


def extract_unconditional_define(file_path, define_name):
    """Extrae el valor de un #define fuera de bloques condicionales."""
    with open(file_path, 'r') as f:
        for line in f:
            stripped = line.strip()
            if stripped.startswith(f'#define {define_name}'):
                value = stripped.split(maxsplit=2)[2].strip()
                if value.startswith('"') and value.endswith('"'):
                    value = value[1:-1]
                return value
    return None

def resolve_string_value(raw_value, macros=None):
    """Resuelve un #define tipo string: sustituye macros y concatena literales."""
    value = raw_value or ""
    if macros:
        for name, resolved in macros.items():
            value = re.sub(rf'\b{re.escape(name)}\b', resolved, value)
    literals = re.findall(r'"([^"]*)"', value)
    return ''.join(literals) if literals else value


# ── Lógica de versión (misma que upload_firmware_server.py) ──
version_basename = extract_unconditional_define(version_file, 'VERSION_BASENAME')

version_raw = extract_define_value(version_file, 'VERSION')

version_macros = {
    'VERSION_BASENAME': f'"{version_basename}"',
}

version = resolve_string_value(version_raw, macros=version_macros)

with open(out_path, 'w') as f:
    f.write(version + '\n\r')

print(f"✅ Generado Firmware.version.txt con: {version}")
print(f"ℹ️  Información de la versión exportada:")
print(f"   Versión: {version}")
PY

# ── Generar PARTICIONES.txt (Filename   Dirección) ────────────────────────
python3 - "$FLASHER_ARGS" "$INFO_DIR/PARTICIONES.txt" <<'PY'
import json
import os
import sys

args_path, out_path = sys.argv[1], sys.argv[2]

with open(args_path) as f:
    data = json.load(f)

# flash_files: { "0x1000": "bootloader/bootloader.bin", ... }
entries = [(os.path.basename(rel), off) for off, rel in data["flash_files"].items()]
# Orden por dirección (numérica) para que PARTICIONES.txt siga el orden de flasheo
entries.sort(key=lambda e: int(e[1], 16))

lines = ["Filename   Dirección"]
lines += [f"{name}   {off}" for name, off in entries]

with open(out_path, "w") as f:
    f.write("\n".join(lines) + "\n")

print(f"✅ Generado PARTICIONES.txt con {len(entries)} particiones")
PY

# ── Generar readme.txt con indicaciones de uso ────────────────────────────
cat > "$INFO_DIR/readme.txt" <<EOF
============================================================
  ${FIRMWARE_NAME} - Guía rápida de uso
============================================================


SUBIENDO EL FIRMWARE AL ESP32
-----------------------------
Puedes subir (flashear) el firmware al ESP32 usando la versión
web de esptool, sin necesidad de instalar nada en tu equipo:

https://esptool.spacehuhn.com/
ó
https://espflasher.app/

En esas webs tienes que introducir cada fichero en el mismo orden, con el mismo nombre y dirección que aparecen en PARTICIONES.txt.


MONITORIZANDO / CONFIGURANDO EL ESP32
-------------------------------------
Para ver la salida del ESP32 durante su arranque (monitor serie)
y para interactuar con él y configurarlo, usa esta otra web:

https://terminal.spacehuhn.com/

NOTA: en ambos casos necesitarás tener el ESP32 conectado por
USB a tu equipo y disponer de un navegador compatible con
WebSerial (Chrome, Edge u Opera).
============================================================
EOF

echo "✅ Generado readme.txt con indicaciones de uso"

echo "✅ Exportación completada en: $EXPORT_DIR"
ls -l "$EXPORT_DIR"
echo "📄 Ficheros de información en: $INFO_DIR"
ls -l "$INFO_DIR"
