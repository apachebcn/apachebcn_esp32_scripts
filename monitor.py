#!/usr/bin/env python3
"""Abre el monitor serie del firmware sin compilar ni flashear."""

from _common import (
    PROJECT_ROOT,
    check_required_config_files,
    get_serial_port_args,
)
from _esp_idf_env import (
    ESP32PATH_FILE,
    run_idf_command,
    setup_esp_idf_environment,
)

# Puerto serie: --port/-p, variable ESP32_PORT/ESPPORT o fichero opcional
# scripts/config/esp32port.txt. Si no se indica, idf.py lo autodetecta.


def main():
    check_required_config_files([ESP32PATH_FILE])
    setup_esp_idf_environment()

    monitor_args = get_serial_port_args() + ["monitor"]
    print("\n\r📟 Abriendo el monitor serie (Ctrl+] para salir)...")
    run_idf_command(monitor_args, cwd=PROJECT_ROOT)


if __name__ == '__main__':
    main()
