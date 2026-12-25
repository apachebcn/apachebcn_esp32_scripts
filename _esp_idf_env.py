#!/usr/bin/env python3
"""Carga común del entorno de ESP-IDF para los scripts del proyecto."""

import glob
import json
import os
import shlex
import shutil
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(SCRIPT_DIR, 'config')
ESP32PATH_FILE = os.path.join(CONFIG_DIR, 'esp32path.txt')
FIRMWARE_NAME_FILE = os.path.join(CONFIG_DIR, 'firmware_name.txt')

EXPORT_SCRIPT_NAMES = ('export.sh', 'export.fish', 'export.ps1', 'export.bat')

# Variables propias de la shell que no deben importarse desde otro proceso
SHELL_INTERNAL_KEYS = {'PWD', 'OLDPWD', 'SHLVL', '_'}


def read_first_config_line(path):
    """Devuelve la primera línea no vacía ni comentario de un fichero de config."""
    with open(path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#'):
                return line.strip('"').strip("'")
    return ''


def get_firmware_name():
    """Devuelve el nombre del firmware desde scripts/config/firmware_name.txt."""
    if not os.path.isfile(FIRMWARE_NAME_FILE):
        print(f"\n❌ ERROR: No existe {FIRMWARE_NAME_FILE}.\n"
              "   Crea scripts/config/firmware_name.txt con el nombre del firmware\n"
              "   (el mismo usado en project(<nombre>) de CMakeLists.txt).\n",
              file=sys.stderr)
        sys.exit(1)

    name = read_first_config_line(FIRMWARE_NAME_FILE)
    if not name:
        print(f"\n❌ ERROR: {FIRMWARE_NAME_FILE} está vacío.\n"
              "   Escribe el nombre del firmware, p. ej. domoenchufes.\n",
              file=sys.stderr)
        sys.exit(1)

    return name


def _is_esp_idf_root(path):
    """True si la carpeta contiene alguno de los scripts de export de ESP-IDF."""
    return os.path.isdir(path) and any(
        os.path.isfile(os.path.join(path, name)) for name in EXPORT_SCRIPT_NAMES
    )


def resolve_esp32_path(raw_value):
    """Resuelve la ruta de ESP-IDF admitiendo ~, $VARIABLES y comodines (* ? [])."""
    pattern = os.path.expandvars(os.path.expanduser(raw_value.strip()))
    matches = sorted(glob.glob(pattern, recursive=True))

    candidates = [os.path.abspath(match) for match in matches if _is_esp_idf_root(match)]

    if not candidates:
        # Permitir apuntar a la carpeta que contiene ESP-IDF (p. ej. $HOME/esp
        # cuando el repositorio está en $HOME/esp/esp-idf).
        for match in matches:
            if not os.path.isdir(match):
                continue
            for child in sorted(glob.glob(os.path.join(match, '*'))):
                if _is_esp_idf_root(child):
                    candidates.append(os.path.abspath(child))

    if not candidates:
        return None, pattern
    if len(candidates) > 1:
        print(f"⚠️  '{raw_value}' coincide con varias rutas de ESP-IDF; se usa: {candidates[0]}")
    return candidates[0], pattern


def _parent_process_name():
    """Nombre del proceso padre, para detectar la shell desde la que se ejecuta."""
    try:
        with open(f'/proc/{os.getppid()}/comm', 'r', encoding='utf-8') as f:
            return f.read().strip()
    except OSError:
        pass
    try:
        out = subprocess.check_output(
            ['ps', '-p', str(os.getppid()), '-o', 'comm='],
            text=True, stderr=subprocess.DEVNULL
        )
        return out.strip()
    except Exception:
        return ''


def detect_shell_name():
    """Detecta la shell (fish, bash, zsh, sh, pwsh...) del proceso actual."""
    known = {'fish', 'bash', 'zsh', 'sh', 'dash', 'ksh', 'mksh', 'ash',
             'pwsh', 'powershell', 'cmd'}

    candidates = []
    parent = _parent_process_name()
    if parent:
        candidates.append(parent)
    shell_env = os.environ.get('SHELL') or os.environ.get('COMSPEC')
    if shell_env:
        candidates.append(shell_env)

    for raw in candidates:
        name = os.path.basename(raw.strip()).lower().lstrip('-')
        if name.endswith('.exe'):
            name = name[:-4]
        if name in known:
            return name

    return 'sh'


def select_export_script(idf_path, shell_name):
    """Elige el script de export de ESP-IDF según la shell."""
    if shell_name == 'fish':
        preferred = ('export.fish', 'export.sh')
    elif shell_name in ('pwsh', 'powershell'):
        preferred = ('export.ps1', 'export.bat')
    elif shell_name == 'cmd':
        preferred = ('export.bat', 'export.ps1')
    else:
        preferred = ('export.sh', 'export.fish')

    for name in preferred:
        candidate = os.path.join(idf_path, name)
        if os.path.isfile(candidate):
            return candidate
    return None


def capture_exported_environment(export_script, idf_path, shell_name):
    """Sourcea el export de ESP-IDF y devuelve el entorno resultante."""
    json_snippet = 'import json,os,sys; sys.stdout.write(json.dumps(dict(os.environ)))'

    if shell_name == 'fish':
        shell_bin = shutil.which('fish') or 'fish'
        cmd = [
            shell_bin, '-c',
            f'source $argv[1] &>/dev/null; or exit 1; '
            f'exec {shlex.quote(sys.executable)} -c "{json_snippet}"',
            export_script,
        ]
    elif shell_name in ('pwsh', 'powershell'):
        shell_bin = shutil.which('pwsh') or shutil.which('powershell')
        if not shell_bin:
            print("❌ ERROR: No se encontró pwsh/powershell para cargar export.ps1.")
            return None
        ps_export = export_script.replace("'", "''")
        ps_python = sys.executable.replace("'", "''")
        cmd = [
            shell_bin, '-NoProfile', '-Command',
            f". '{ps_export}' >$null 2>&1; & '{ps_python}' -c '{json_snippet}'",
        ]
    elif shell_name == 'cmd':
        shell_bin = os.environ.get('COMSPEC') or 'cmd.exe'
        cmd = [
            shell_bin, '/c',
            f'call "{export_script}" >nul 2>&1 && "{sys.executable}" -c "{json_snippet}"',
        ]
    else:
        shell_bin = shutil.which(shell_name) or shutil.which('sh') or 'sh'
        cmd = [
            shell_bin, '-c',
            f'. "$1" >/dev/null 2>&1 || exit 1; exec "$2" -c "{json_snippet}"',
            shell_bin, export_script, sys.executable,
        ]

    try:
        result = subprocess.run(
            cmd,
            cwd=idf_path,
            env=os.environ.copy(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
        )
    except FileNotFoundError as e:
        print(f"❌ ERROR: No se pudo ejecutar la shell '{shell_name}': {e}")
        return None
    except subprocess.TimeoutExpired:
        print("❌ ERROR: Tiempo agotado al ejecutar el script export de ESP-IDF.")
        return None

    if result.returncode != 0:
        print(f"❌ ERROR: Falló {os.path.basename(export_script)} (código {result.returncode}).")
        if result.stderr.strip():
            print(result.stderr.strip())
        return None

    try:
        env = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        print(f"❌ ERROR: Salida no válida al cargar el entorno ESP-IDF: {e}")
        if result.stderr.strip():
            print(result.stderr.strip())
        return None

    if not isinstance(env, dict):
        print("❌ ERROR: El entorno capturado de ESP-IDF no es válido.")
        return None

    return env


def setup_esp_idf_environment():
    """Carga el entorno de ESP-IDF en os.environ según la shell y esp32path.txt."""
    if not os.path.isfile(ESP32PATH_FILE):
        print(f"\n❌ ERROR: No existe {ESP32PATH_FILE}.\n"
              "   Crea scripts/config/esp32path.txt con la ruta del ESP-IDF.\n")
        sys.exit(1)

    raw_value = read_first_config_line(ESP32PATH_FILE)
    if not raw_value:
        print(f"\n❌ ERROR: {ESP32PATH_FILE} está vacío.\n"
              "   Escribe la ruta del ESP-IDF (admite ~, $VARIABLES y comodines).\n")
        sys.exit(1)

    idf_path, expanded = resolve_esp32_path(raw_value)
    if not idf_path:
        print(f"\n❌ ERROR: No se encontró ESP-IDF para '{raw_value}' (patrón: '{expanded}').\n"
              "   Revisa scripts/config/esp32path.txt: debe ser la carpeta que contiene\n"
              "   export.sh (o una carpeta que la contenga). Admite ~, $VARIABLES y comodines * ? [].\n")
        sys.exit(1)

    shell_name = detect_shell_name()
    export_script = select_export_script(idf_path, shell_name)
    if not export_script:
        print(f"\n❌ ERROR: No se encontró ningún export.{{sh,fish,ps1,bat}} en {idf_path}.\n")
        sys.exit(1)

    print(f"\n⚙️  Cargando entorno ESP-IDF con {os.path.basename(export_script)} (shell: {shell_name})...")
    env = capture_exported_environment(export_script, idf_path, shell_name)
    if env is None:
        sys.exit(1)

    for key in list(os.environ.keys()):
        if key not in env:
            del os.environ[key]
    os.environ.update({k: v for k, v in env.items() if k not in SHELL_INTERNAL_KEYS})
    print(f"✅ Entorno ESP-IDF cargado: IDF_PATH={os.environ.get('IDF_PATH', idf_path)}")

    return idf_path, export_script


def find_idf_command():
    """Devuelve el comando para ejecutar idf.py, o None si no está disponible."""
    idf_py = shutil.which('idf.py')
    if idf_py:
        return [idf_py]

    idf_path = os.environ.get('IDF_PATH')
    if idf_path:
        candidate = os.path.join(idf_path, 'tools', 'idf.py')
        if os.path.isfile(candidate):
            return [sys.executable, candidate]

    return None


def run_idf_command(args, cwd=None):
    """Ejecuta idf.py con los argumentos indicados, heredando la terminal."""
    idf_cmd = find_idf_command()
    if not idf_cmd:
        print("❌ ERROR: No se encontró idf.py. Comprueba el entorno ESP-IDF.")
        sys.exit(1)

    cmd = idf_cmd + [str(arg) for arg in args]
    printable = ' '.join(shlex.quote(part) for part in cmd)
    print(f"\n▶️  Ejecutando: {printable}", flush=True)

    try:
        result = subprocess.run(cmd, cwd=cwd)
    except FileNotFoundError as e:
        print(f"❌ ERROR: No se pudo ejecutar idf.py: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n⚠️  Ejecución interrumpida por el usuario.")
        sys.exit(130)

    if result.returncode != 0:
        print(f"❌ ERROR: 'idf.py {' '.join(args)}' terminó con código {result.returncode}.")
        sys.exit(result.returncode)

    return result


def write_env_exports(out_path):
    """Carga el entorno y escribe sentencias export/unset para la shell actual."""
    before = os.environ.copy()
    setup_esp_idf_environment()

    lines = []
    for key in sorted(set(before) | set(os.environ)):
        if key in SHELL_INTERNAL_KEYS:
            continue
        if key not in os.environ:
            lines.append(f'unset {key}')
        elif before.get(key) != os.environ[key]:
            lines.append(f'export {key}={shlex.quote(os.environ[key])}')

    with open(out_path, 'w', encoding='utf-8') as f:
        if lines:
            f.write('\n'.join(lines) + '\n')


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--write-env-exports':
        write_env_exports(sys.argv[2])
    elif len(sys.argv) == 2 and sys.argv[1] == '--get-firmware-name':
        print(get_firmware_name())
    else:
        print('Uso: _esp_idf_env.py --write-env-exports <fichero> | --get-firmware-name',
              file=sys.stderr)
        sys.exit(2)
