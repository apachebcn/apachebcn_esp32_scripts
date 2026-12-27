#!/usr/bin/env python3
"""Rutas y utilidades comunes a los scripts del proyecto."""

import os
import re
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

_EXPR_TOKEN_RE = re.compile(
    r'\s*(?:(?P<number>0[xX][0-9a-fA-F]+[uUlL]*|\d+[uUlL]*)'
    r'|(?P<ident>[A-Za-z_]\w*)'
    r'|(?P<op>\|\||&&|==|!=|<=|>=|<<|>>|[()!~+\-*/%<>&|^?:]))'
)
_DEFINED_PAREN_RE = re.compile(r'\bdefined\s*\(\s*([A-Za-z_]\w*)\s*\)')
_DEFINED_PLAIN_RE = re.compile(r'\bdefined\s+([A-Za-z_]\w*)')


def _strip_c_comments(text):
    """Elimina comentarios C/Bash preservando literales y saltos de línea."""
    out = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c in '"\'':
            quote = c
            j = i + 1
            while j < n:
                if text[j] == '\\':
                    j += 2
                    continue
                if text[j] == quote:
                    j += 1
                    break
                j += 1
            out.append(text[i:j])
            i = j
        elif text.startswith('//', i):
            j = text.find('\n', i)
            if j == -1:
                break
            out.append('\n')
            i = j + 1
        elif text.startswith('/*', i):
            j = text.find('*/', i + 2)
            chunk = text[i:j + 2] if j != -1 else text[i:]
            out.append('\n' * chunk.count('\n'))
            i = j + 2 if j != -1 else n
        else:
            out.append(c)
            i += 1
    return ''.join(out)


class HeaderDefines:
    """Macros resultantes de preprocesar headers C del proyecto.

    Evalúa directivas (#include "local", #pragma once, #define, #undef,
    #if/#ifdef/#ifndef/#elif/#else/#endif) y expande macros objeto, para poder
    obtener valores condicionales (p. ej. VERSION según CONFIG.h) igual que los
    compiló el firmware, sin depender de regex sobre la primera definición.
    """

    def __init__(self):
        self.macros = {}
        self._once = set()

    def process_file(self, path):
        path = os.path.abspath(path)
        if path in self._once:
            return
        with open(path, 'r', encoding='utf-8') as f:
            text = re.sub(r'\\\r?\n', '', f.read())
        lines = _strip_c_comments(text).splitlines()
        active = True
        stack = []
        for line in lines:
            stripped = line.strip()
            if not stripped.startswith('#'):
                continue
            match = re.match(r'#\s*(\w+)(.*)', stripped)
            if not match:
                continue
            directive, rest = match.group(1), match.group(2).strip()
            if directive in ('if', 'ifdef', 'ifndef'):
                if not active:
                    cond = False
                elif directive == 'if':
                    cond = self._eval_expr(rest)
                elif directive == 'ifdef':
                    cond = rest.split()[0] in self.macros
                else:
                    cond = rest.split()[0] not in self.macros
                frame = {'parent': active, 'taken': bool(cond) if active else True,
                         'active': active and bool(cond)}
                stack.append(frame)
                active = frame['active']
            elif directive == 'elif':
                frame = stack[-1]
                if not frame['parent'] or frame['taken']:
                    frame['active'] = False
                else:
                    cond = self._eval_expr(rest)
                    frame['active'] = frame['taken'] = cond
                active = frame['active']
            elif directive == 'else':
                frame = stack[-1]
                if not frame['parent'] or frame['taken']:
                    frame['active'] = False
                else:
                    frame['active'] = frame['taken'] = True
                active = frame['active']
            elif directive == 'endif':
                if stack:
                    stack.pop()
                active = stack[-1]['active'] if stack else True
            elif not active:
                continue
            elif directive == 'define':
                self._handle_define(rest)
            elif directive == 'undef':
                self.macros.pop(rest.split()[0], None)
            elif directive == 'include':
                inc = re.match(r'["<]([^">]+)[">]', rest)
                if inc and rest.startswith('"'):
                    candidate = os.path.join(os.path.dirname(path), inc.group(1))
                    if os.path.isfile(candidate):
                        self.process_file(candidate)
            elif directive == 'pragma' and rest == 'once':
                self._once.add(path)

    def _handle_define(self, rest):
        match = re.match(r'([A-Za-z_]\w*)(\()?', rest)
        if not match:
            return
        name = match.group(1)
        value = rest[match.end():].strip()
        # Las macros función (p. ej. VPS_ASSETS) no se usan como valor simple.
        if not match.group(2):
            self.macros[name] = value

    def _expand_text(self, text, depth=0):
        if depth > 32:
            return text
        out = []
        i = 0
        n = len(text)
        while i < n:
            c = text[i]
            if c in '"\'':
                quote = c
                j = i + 1
                while j < n:
                    if text[j] == '\\':
                        j += 2
                        continue
                    if text[j] == quote:
                        j += 1
                        break
                    j += 1
                out.append(text[i:j])
                i = j
            elif c.isalpha() or c == '_':
                j = i + 1
                while j < n and (text[j].isalnum() or text[j] == '_'):
                    j += 1
                ident = text[i:j]
                if ident in self.macros:
                    out.append(self._expand_text(self.macros[ident], depth + 1))
                else:
                    out.append(ident)
                i = j
            else:
                out.append(c)
                i += 1
        return ''.join(out)

    @staticmethod
    def _parse_int(token):
        digits = token.rstrip('uUlL')
        try:
            return int(digits, 0)
        except ValueError:
            return int(digits, 10)

    @staticmethod
    def _c_div(a, b):
        if b == 0:
            return 0
        q = abs(a) // abs(b)
        return -q if (a < 0) != (b < 0) else q

    @classmethod
    def _c_mod(cls, a, b):
        return a - cls._c_div(a, b) * b

    def _eval_expr(self, expr):
        """Evalúa una expresión entera de #if/#elif como el preprocesador C."""
        expr = _DEFINED_PAREN_RE.sub(
            lambda m: '1' if m.group(1) in self.macros else '0', expr)
        expr = _DEFINED_PLAIN_RE.sub(
            lambda m: '1' if m.group(1) in self.macros else '0', expr)
        expr = self._expand_text(expr)

        tokens = []
        pos = 0
        while pos < len(expr):
            match = _EXPR_TOKEN_RE.match(expr, pos)
            if not match:
                if expr[pos:].strip():
                    raise ValueError(f'expresión #if no soportada: {expr!r}')
                break
            tokens.append((match.lastgroup, match.group(match.lastgroup)))
            pos = match.end()

        idx = 0

        def peek():
            return tokens[idx] if idx < len(tokens) else (None, None)

        def accept(*ops):
            nonlocal idx
            if idx < len(tokens) and tokens[idx][0] == 'op' and tokens[idx][1] in ops:
                idx += 1
                return tokens[idx - 1][1]
            return None

        def apply_binary(op, a, b):
            if op == '*': return a * b
            if op == '/': return self._c_div(a, b)
            if op == '%': return self._c_mod(a, b)
            if op == '+': return a + b
            if op == '-': return a - b
            if op == '<<': return a << b
            if op == '>>': return a >> b
            if op == '<': return 1 if a < b else 0
            if op == '<=': return 1 if a <= b else 0
            if op == '>': return 1 if a > b else 0
            if op == '>=': return 1 if a >= b else 0
            if op == '==': return 1 if a == b else 0
            if op == '!=': return 1 if a != b else 0
            if op == '&': return a & b
            if op == '^': return a ^ b
            if op == '|': return a | b
            raise ValueError(f'operador no soportado en #if: {op!r}')

        def primary(ev):
            nonlocal idx
            kind, value = peek()
            if kind == 'op' and value == '(':
                idx += 1
                result = ternary(ev)
                if accept(')') is None:
                    raise ValueError(f'falta ")" en #if: {expr!r}')
                return result
            idx += 1
            if kind == 'number':
                return self._parse_int(value) if ev else 0
            if kind == 'ident':
                return 0
            raise ValueError(f'token inesperado en #if: {(kind, value)!r}')

        def unary(ev):
            op = accept('!', '~', '+', '-')
            if op is None:
                return primary(ev)
            val = unary(ev)
            if not ev:
                return 0
            if op == '!': return 0 if val else 1
            if op == '~': return ~val
            if op == '+': return val
            return -val

        def make_binary(ops, next_fn):
            def parse(ev):
                left = next_fn(ev)
                while True:
                    op = accept(*ops)
                    if op is None:
                        return left
                    right = next_fn(ev)
                    if ev:
                        left = apply_binary(op, left, right)
            return parse

        level = unary
        for ops in (
            ('*', '/', '%'),
            ('+', '-'),
            ('<<', '>>'),
            ('<', '<=', '>', '>='),
            ('==', '!='),
            ('&',),
            ('^',),
            ('|',),
        ):
            level = make_binary(ops, level)

        def logical_and(ev):
            left = level(ev)
            while accept('&&') is not None:
                right = level(ev and bool(left))
                left = 1 if (ev and left and right) else 0
            return left

        def logical_or(ev):
            left = logical_and(ev)
            while accept('||') is not None:
                right = logical_and(ev and not left)
                left = 1 if (ev and (left or right)) else 0
            return left

        def ternary(ev):
            cond = logical_or(ev)
            if accept('?') is not None:
                when_true = ternary(ev and bool(cond))
                if accept(':') is None:
                    raise ValueError(f'falta ":" en #if: {expr!r}')
                when_false = ternary(ev and not cond)
                return when_true if cond else when_false
            return cond

        return bool(ternary(True))

    def get_raw(self, name):
        """Devuelve el valor del macro con sus referencias expandidas."""
        if name not in self.macros:
            return None
        return self._expand_text(self.macros[name])

    def get_string(self, name):
        """Resuelve un macro de cadena concatenando literales adyacentes."""
        raw = self.get_raw(name)
        if raw is None:
            return None
        literals = re.findall(r'"((?:\\.|[^"\\])*)"', raw)
        return ''.join(literals) if literals else raw.strip()

    def is_defined(self, name):
        return name in self.macros


def load_header_defines(*paths):
    """Preprocesa los headers indicados (en orden) y devuelve sus macros."""
    defines = HeaderDefines()
    for path in paths:
        defines.process_file(path)
    return defines


def resolve_firmware_version(version_file, config_file=None):
    """Resuelve la versión compilada del firmware desde VERSION.h.

    Preprocesa CONFIG.h (si existe) y VERSION.h para evaluar condicionales y
    expandir macros, sin asumir que el proyecto defina PRO, PROFILE u otras
    variantes. Si no existe el macro VERSION usa VERSION_BASENAME.
    """
    headers = []
    if config_file and os.path.isfile(config_file):
        headers.append(config_file)
    headers.append(version_file)
    defines = load_header_defines(*headers)
    return defines.get_string('VERSION') or defines.get_string('VERSION_BASENAME')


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
