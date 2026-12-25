#!/usr/bin/env python3
"""Compila, flashea y abre el monitor serie del firmware."""

from _common import (
    PROJECT_ROOT,
    build_firmware,
    check_required_config_files,
    get_serial_port_args,
)
from _esp_idf_env import (
    ESP32PATH_FILE,
    run_idf_command,
    setup_esp_idf_environment,
)

# ─────────────────────────────────────────────────────────────
# 🎯 CONFIGURACIÓN GENERAL
# ─────────────────────────────────────────────────────────────

# Si True, ejecuta 'idf.py fullclean' antes de compilar para forzar un build
# limpio y evitar binarios obsoletos.
apply_fullclean = False

# Puerto serie: --port/-p, variable ESP32_PORT/ESPPORT o fichero opcional
# scripts/config/esp32port.txt. Si no se indica, idf.py lo autodetecta.


def main():
    check_required_config_files([ESP32PATH_FILE])
    setup_esp_idf_environment()

    build_firmware(apply_fullclean)

    flash_monitor_args = get_serial_port_args() + ["flash", "monitor"]
    print("\n\r🔥 Flasheando y abriendo el monitor serie (Ctrl+] para salir)...")
    run_idf_command(flash_monitor_args, cwd=PROJECT_ROOT)

    print("\n\r✅ Proceso completado.")


if __name__ == '__main__':
    main()
