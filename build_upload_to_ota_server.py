#!/usr/bin/env python3

import os
import sys
import re
import shutil
import shlex
import subprocess

# ─────────────────────────────────────────────────────────────
# 📁 RUTA RAÍZ DEL PROYECTO
# ─────────────────────────────────────────────────────────────
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from _common import (
    PROJECT_ROOT,
    SERVER_TXT_FILE,
    build_firmware,
    check_required_config_files,
    load_key_value_config,
)
from _esp_idf_env import (
    ESP32PATH_FILE,
    FIRMWARE_NAME_FILE,
    get_firmware_name,
    setup_esp_idf_environment,
)

check_required_config_files([ESP32PATH_FILE, SERVER_TXT_FILE, FIRMWARE_NAME_FILE])

firmware_name = get_firmware_name()

# ─────────────────────────────────────────────────────────────
# 🎯 CONFIGURACIÓN GENERAL — Variables definidas por el user para el servidor
# ─────────────────────────────────────────────────────────────

only_print_variables = False

# Si True, ejecuta 'idf.py fullclean' antes de compilar para forzar un build
# limpio y evitar binarios obsoletos.
apply_fullclean = True

# Si True, sube el .bin sin comprobar que contenga la versión de VERSION.h.
# Útil solo si la comprobación diera un falso negativo. Por defecto se comprueba.
force_upload_without_version_check = False

# La ruta física en el servidor remoto donde se alojan los archivos OTA
# Se obtiene desde la variable de entorno `UPLOAD_REMOTE_OTA_PATH` o desde
# `scripts/config/ota_server.txt` (clave `UPLOAD_REMOTE_OTA_PATH`). No hay valor por
# defecto en el script para evitar subir rutas hardcodeadas.

# Datos de conexión SSH — se leen primero de variables de entorno, luego de
# scripts/config/ota_server.txt (no versionado), y si no existen lanzamos error.
remote_host = os.environ.get('UPLOAD_REMOTE_HOST')
remote_user = os.environ.get('UPLOAD_REMOTE_USER')
remote_port = os.environ.get('UPLOAD_REMOTE_PORT')
# Leer ruta OTA desde variable de entorno (si está definida).
remote_path = os.environ.get('UPLOAD_REMOTE_OTA_PATH')


# ─────────────────────────────────────────────────────────────
# 🧰 ENTORNO ESP-IDF (cargado desde _esp_idf_env.py)
# ─────────────────────────────────────────────────────────────

# Intentar cargar scripts/config/ota_server.txt y usar valores allí como
# fallback para cualquier variable que no venga de las variables de entorno.
cfg = load_key_value_config(SERVER_TXT_FILE)
remote_host = remote_host or cfg.get('UPLOAD_REMOTE_HOST')
remote_user = remote_user or cfg.get('UPLOAD_REMOTE_USER')
remote_port = remote_port or cfg.get('UPLOAD_REMOTE_PORT')
remote_path = remote_path or cfg.get('UPLOAD_REMOTE_OTA_PATH')

if not (remote_host and remote_user and remote_port):
    print('\n❌ ERROR: No se han configurado las credenciales de subida.\n'
          '   Define las variables de entorno UPLOAD_REMOTE_HOST/USER/PORT o\n'
          "   crea scripts/config/ota_server.txt con las claves (no versionar).\n")
    sys.exit(1)

# Verificar que la ruta remota para OTA esté configurada
if not remote_path:
    print('\n❌ ERROR: No se ha configurado la ruta remota OTA.\n'
        '   Define la variable de entorno UPLOAD_REMOTE_OTA_PATH o\n'
        "   añade UPLOAD_REMOTE_OTA_PATH en scripts/config/ota_server.txt (no versionar).\n")
    sys.exit(1)

# Archivos locales generados por la compilación
local_pathfile_built_bin = os.path.join(PROJECT_ROOT, 'build', f'{firmware_name}.bin')
target_server_desired_file_bin = 'Firmware.bin'
target_server_desired_file_version_txt = 'Firmware.version.txt'


# ─────────────────────────────────────────────────────────────
# 🎯 CONFIGURACIÓN GENERAL — Variables de entorno y rutas
# ─────────────────────────────────────────────────────────────

# Ficheros fuente del proyecto (rutas absolutas desde la raíz del proyecto)
version_file = os.path.join(PROJECT_ROOT, 'VERSION.h')
config_file = os.path.join(PROJECT_ROOT, 'CONFIG.h')
ota_file = os.path.join(PROJECT_ROOT, 'main', 'ota_update', 'custom', 'config.h')

# ─────────────────────────────────────────────────────────────
# 🧠 FUNCIONES DE EXTRACCIÓN DE VARIABLES
# ─────────────────────────────────────────────────────────────

# Archivos locales generados por la compilación
local_pathfile_bin = os.path.join(PROJECT_ROOT, 'build', target_server_desired_file_bin)
local_pathfile_version_txt = os.path.join(PROJECT_ROOT, 'build', target_server_desired_file_version_txt)

def extract_define_value(file_path, define_name):
    """Extrae el valor de un #define simple (ignora indentación, ej. dentro de #if/#endif)."""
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
    """Extrae el valor de un #define fuera de bloques condicionales"""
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
    """Resuelve un valor de #define tipo string: sustituye macros referenciadas
    (ej. VERSION_BASENAME) y concatena literales adyacentes, como el
    preprocesador C."""
    value = raw_value or ""
    if macros:
        for name, resolved in macros.items():
            value = re.sub(rf'\b{re.escape(name)}\b', resolved, value)
    literals = re.findall(r'"([^"]*)"', value)
    return ''.join(literals) if literals else value


def join_path_parts(*parts):
    """Une partes de ruta con '/' colapsando barras duplicadas (evita '//').

    Conserva la '/' inicial (rutas absolutas) y el '//' de un esquema (http://).
    """
    cleaned = []
    for p in parts:
        s = str(p).strip()
        if s:
            cleaned.append(s)
    joined = '/'.join(cleaned)
    return re.sub(r'(?<!:)/{2,}', '/', joined)

def run_rsync(local_file, remote_file, remote_dir, remote_host, remote_user, remote_port):
    """Ejecuta rsync y muestra salida en tiempo real (subida completa, no incremental)"""
    remote_full_path = f"{remote_user}@{remote_host}:{join_path_parts(remote_dir, remote_file)}"
    # Use non-interactive ssh and accept host key automatically to avoid prompts.
    ssh_cmd = f"ssh -p {remote_port} -o StrictHostKeyChecking=no"
    cmd = [
        "rsync", "-avz",
        "-e", ssh_cmd,
        local_file,
        remote_full_path
    ]
    print(f"\n\r📦 Ejecutando rsync:")
    print(' '.join(cmd))
    try:
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in process.stdout:
            print(line.strip())
        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            process.kill()
            print("❌ rsync timed out and was killed.")
            sys.exit(1)
        if process.returncode == 0:
            print("✅ rsync completado con éxito.")
        else:
            print(f"❌ Error en rsync. Código de salida: {process.returncode}")
            sys.exit(1)
    except Exception as e:
        print(f"❌ Excepción durante rsync: {e}")
        sys.exit(1)


def check_bin_contains_version(bin_path, version):
    """Comprueba que el .bin a subir contiene la versión esperada (VERSION.h).

    El string de versión se compila dentro del firmware (webserver.cpp la usa en
    vars['VERSION']), por lo que debe aparecer literalmente en el binario. Se busca
    la cadena TAL COMO SE COMPILA. Si no aparece, el .bin es de una compilación
    anterior (bin desactualizado) y se aborta la subida.
    """
    version_bytes = version.encode('utf-8')
    try:
        with open(bin_path, 'rb') as f:
            data = f.read()
    except OSError as e:
        print(f"❌ No se pudo leer {bin_path}: {e}")
        sys.exit(1)

    if version_bytes in data:
        print(f"✅ El binario contiene la versión esperada: '{version}'")
        return True

    print(f"❌ ERROR: El binario {bin_path} NO contiene la versión compilada '{version}'.")
    print("   El .bin es de una compilación anterior (no se regeneró al compilar).")
    print("   Causas probables:")
    print("   - VERSION.h cambió pero CMake no recompiló los fuentes que lo incluyen.")
    print("   - La compilación falló o no se ejecutó (bin antiguo en build/).")
    print("   Acciones recomendadas: 'idf.py fullclean' + 'idf.py build' y reintenta.")
    if not force_upload_without_version_check:
        print("   Subida ABORTADA. Si es un falso negativo, usa force_upload_without_version_check = True.")
        sys.exit(1)
    print("   ⚠️  Continuando con force_upload_without_version_check = True.")
    return False


def delete_remote_files(remote_dir, filenames, remote_host, remote_user, remote_port):
    """Borra los ficheros indicados en el servidor remoto antes de subir.

    Así la subida no es incremental: se eliminan los ficheros remotos y
    después se vuelven a subir completos desde cero.
    """
    remote_paths = " ".join(shlex.quote(join_path_parts(remote_dir, name)) for name in filenames)
    # Use non-interactive ssh and accept host key automatically to avoid prompts.
    cmd = [
        "ssh", "-p", str(remote_port),
        "-o", "StrictHostKeyChecking=no",
        f"{remote_user}@{remote_host}",
        f"rm -f {remote_paths}"
    ]
    print(f"\n\r🗑️ Borrando ficheros remotos:")
    print(' '.join(cmd))
    try:
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in process.stdout:
            print(line.strip())
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()
            print("❌ SSH delete timed out and was killed. Check connectivity and auth (keys).")
            sys.exit(1)
        if process.returncode == 0:
            print("✅ Borrado remoto completado.")
        else:
            print(f"❌ Error al borrar ficheros remotos. Código de salida: {process.returncode}")
            sys.exit(1)
    except Exception as e:
        print(f"❌ Excepción durante el borrado remoto: {e}")
        sys.exit(1)

# ─────────────────────────────────────────────────────────────
# 🚧 VERIFICACIÓN DE ENTORNO
# ─────────────────────────────────────────────────────────────

setup_esp_idf_environment()

# ─────────────────────────────────────────────────────────────
# 📤 EXTRACCIÓN DE VARIABLES DEL PROYECTO
# ─────────────────────────────────────────────────────────────

# VERSION_BASENAME (base de la versión)
version_basename = extract_define_value(version_file, 'VERSION_BASENAME')

# VERSION efectiva (VERSION.h la compone a partir de VERSION_BASENAME).
version_raw = extract_define_value(version_file, 'VERSION')
version_macros = {
    'VERSION_BASENAME': f'"{version_basename}"',
}
version = resolve_string_value(version_raw, macros=version_macros)

# La versión ya está compuesta en precompilación: el binario contiene el string
# final ("30.08.2026 PRO") igual que version. No hay reemplazo en runtime.
version_compiled = version
ota_url = extract_unconditional_define(ota_file, 'OTA_SERVER_URL')
ota_filename = extract_unconditional_define(ota_file, 'OTA_FILENAME')
ota_path = extract_unconditional_define(ota_file, 'OTA_SERVER_PATH')


# ─────────────────────────────────────────────────────────────
# 📋 MOSTRAR TODAS LAS VARIABLES DEFINIDAS ANTES DE LAS FUNCIONES (con colores)
# ─────────────────────────────────────────────────────────────

GREEN = "\033[92m"
RED = "\033[31m"
RESET = "\033[0m"

print("\n\r🔍 Variables capturadas del proyecto:")
print(f"{GREEN}FIRMWARE_NAME:{RESET} {firmware_name}")
print(f"{GREEN}VERSION:{RESET} {version}")
print(f"{GREEN}OTA_SERVER_URL:{RESET} {ota_url}")
print(f"{GREEN}OTA_SERVER_PATH:{RESET} {ota_path}")
print(f"{GREEN}OTA_FILENAME:{RESET} {ota_filename}")
print(f"{GREEN}REMOTE_PATH:{RESET} {join_path_parts(remote_path, ota_path)}")
if (only_print_variables):
    print(f"{RED}END WITH ONLY PRINT VARIABLES{RESET}")
    sys.exit(0)

# ─────────────────────────────────────────────────────────────
# 🏗️ COMPILACIÓN DEL FIRMWARE
# ─────────────────────────────────────────────────────────────

build_firmware(apply_fullclean)

# ─────────────────────────────────────────────────────────────
# 🛠️ PREPARACIÓN DE ARCHIVOS LOCALES
# ─────────────────────────────────────────────────────────────

print("\n\r🛠️ Preparando archivos locales...")
shutil.copy(local_pathfile_built_bin, local_pathfile_bin)
print(f"✅ Copiado: {local_pathfile_built_bin} → {local_pathfile_bin}")

# Verificar que el .bin a subir contiene la versión indicada en VERSION.h
# (evita subir un binario desactualizado aunque idf.py build haya terminado OK).
# Se busca la cadena literal tal como se compila (version_compiled).
print("\n\r🔎 Verificando versión dentro del binario...")
check_bin_contains_version(local_pathfile_bin, version_compiled)

version_text = version

with open(local_pathfile_version_txt, 'w') as f:
    f.write(version_text + '\n\r')

print(f"✅ Generado: {local_pathfile_version_txt} con versión {version}")


# ─────────────────────────────────────────────────────────────
# 📦 EJECUCIÓN DE RSYNC CON SALIDA EN TIEMPO REAL
# ─────────────────────────────────────────────────────────────

print("\n\r📤 Subiendo firmware:")
print(f"{GREEN}  Versión:{RESET} {version}")

remote_upload_dir = join_path_parts(remote_path, ota_path)
print("\n\r📤 Subiendo archivos con rsync (sobrescribiendo en servidor, sin borrar previamente):")
run_rsync(local_pathfile_bin, "Firmware.bin", remote_upload_dir, remote_host, remote_user, remote_port)
run_rsync(local_pathfile_version_txt, "Firmware.version.txt", remote_upload_dir, remote_host, remote_user, remote_port)


# ─────────────────────────────────────────────────────────────
# 🌐 MOSTRAR URL PÚBLICA DEL FIRMWARE
# ─────────────────────────────────────────────────────────────

print("\n\r🌐 URL pública del firmware:")
print(join_path_parts(ota_url, ota_path, ota_filename))
