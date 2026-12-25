#!/usr/bin/env python3
"""Rutas y utilidades comunes a los scripts del proyecto."""

import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from _esp_idf_env import (
    CONFIG_DIR,
    read_first_config_line,
    run_idf_command,
)

PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
ESP32PORT_FILE = os.path.join(CONFIG_DIR, 'esp32port.txt')
SERVER_TXT_FILE = os.path.join(CONFIG_DIR, 'ota_server.txt')


def check_required_config_files(paths):
    """Comprueba que existan todos los ficheros de configuración indicados."""
    missing = [path for path in paths if not os.path.isfile(path)]
    if missing:
        print("\n❌ ERROR: Faltan ficheros de configuración:")
        for path in missing:
            print(f"   - {path}")
        print("   Crea los ficheros necesarios en scripts/config/ antes de ejecutar el script.\n")
        sys.exit(1)


def load_key_value_config(path):
    """Carga un fichero de configuración simple con líneas KEY=VALUE.
    Ignora líneas vacías y comentarios (#).
    """
    if not os.path.isfile(path):
        return {}
    cfg = {}
    with open(path, 'r') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if '=' not in line:
                continue
            k, v = line.split('=', 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def resolve_serial_port(argv=None):
    """Obtiene el puerto serie desde la línea de comandos, entorno o config."""
    args = sys.argv[1:] if argv is None else list(argv)
    port = None

    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ('-p', '--port'):
            if i + 1 >= len(args):
                print(f"❌ ERROR: Falta el puerto después de {arg}.")
                sys.exit(1)
            port = args[i + 1]
            break
        if arg.startswith('--port='):
            port = arg.split('=', 1)[1]
            break
        i += 1

    if not port:
        port = os.environ.get('ESP32_PORT') or os.environ.get('ESPPORT')
    if not port and os.path.isfile(ESP32PORT_FILE):
        port = read_first_config_line(ESP32PORT_FILE)

    if port:
        port = os.path.expandvars(os.path.expanduser(port.strip()))
    return port or None


def get_serial_port_args():
    """Resuelve el puerto serie y devuelve ['-p', puerto] o [] si es autodetección."""
    port = resolve_serial_port()
    if port:
        print(f"\n\r🔌 Puerto serie: {port}")
        return ["-p", port]
    print("\n\r🔌 Puerto serie: autodetección de idf.py")
    return []


def build_firmware(apply_fullclean=False):
    """Limpia (opcional) y compila el firmware con idf.py."""
    if apply_fullclean:
        print("\n\r🧹 Limpiando build anterior (idf.py fullclean)...")
        run_idf_command(["fullclean"], cwd=PROJECT_ROOT)

    print("\n\r🔨 Compilando firmware (idf.py build)...")
    run_idf_command(["build"], cwd=PROJECT_ROOT)
