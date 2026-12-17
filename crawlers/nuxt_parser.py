"""Pure-Python safe parser for Nuxt 2 `window.__NUXT__` IIFE payloads.

Parses `window.__NUXT__=(function(a,b,...){return <expr>}(arg1,arg2,...))`
without ever calling eval() or executing JavaScript.
"""

from __future__ import annotations

import re
from typing import Any


class NuxtParseError(ValueError):
    """Raised when a window.__NUXT__ payload cannot be parsed."""


_HEX4_RE = re.compile(r"^[0-9a-fA-F]{4}$")
_HEX2_RE = re.compile(r"^[0-9a-fA-F]{2}$")


class _JSExprParser:
    """Minimal recursive-descent parser for Nuxt devalue JS expressions."""

    def __init__(self, src: str, env: dict[str, Any] | None = None) -> None:
        self.s = src
        self.n = len(src)
        self.i = 0
        self.env = env or {}

    def skip_ws(self) -> None:
        s = self.s
        n = self.n
        i = self.i
        while i < n and s[i] in " \t\r\n":
            i += 1
        self.i = i

    def peek(self) -> str:
        self.skip_ws()
        return self.s[self.i] if self.i < self.n else ""

    def parse_value(self) -> Any:
        self.skip_ws()
        if self.i >= self.n:
            raise NuxtParseError("Unexpected end of input")
        ch = self.s[self.i]
        if ch == "{":
            return self.parse_object()
        if ch == "[":
            return self.parse_array()
        if ch in ('"', "'"):
            return self.parse_string()
        if ch == "-" or ch == "+" or ch.isdigit() or ch == ".":
            return self.parse_number_or_signed()
        return self.parse_keyword_or_ident()

    def parse_string(self) -> str:
        quote = self.s[self.i]
        self.i += 1
        out: list[str] = []
        s = self.s
        n = self.n
        while self.i < n:
            ch = s[self.i]
            if ch == quote:
                self.i += 1
                return "".join(out)
            if ch == "\\":
                self.i += 1
                if self.i >= n:
                    raise NuxtParseError("Unterminated escape in string")
                esc = s[self.i]
                self.i += 1
                if esc == "n":
                    out.append("\n")
                elif esc == "r":
                    out.append("\r")
                elif esc == "t":
                    out.append("\t")
                elif esc == "b":
                    out.append("\b")
                elif esc == "f":
                    out.append("\f")
                elif esc == "v":
                    out.append("\v")
                elif esc == "0":
                    out.append("\x00")
                elif esc == "u":
                    hx = s[self.i : self.i + 4]
                    if not _HEX4_RE.match(hx):
                        raise NuxtParseError(f"Invalid \\u escape: {hx!r}")
                    out.append(chr(int(hx, 16)))
                    self.i += 4
                elif esc == "x":
                    hx = s[self.i : self.i + 2]
                    if not _HEX2_RE.match(hx):
                        raise NuxtParseError(f"Invalid \\x escape: {hx!r}")
                    out.append(chr(int(hx, 16)))
                    self.i += 2
                else:
                    out.append(esc)
            else:
                # Fast scan to next quote or backslash
                start = self.i
                self.i += 1
                while self.i < n and s[self.i] != quote and s[self.i] != "\\":
                    self.i += 1
                out.append(s[start : self.i])
        raise NuxtParseError("Unterminated string literal")

    def parse_number_or_signed(self) -> int | float | None:
        start = self.i
        s = self.s
        n = self.n
        if s[self.i] in "+-":
            sign = s[self.i]
            self.i += 1
            self.skip_ws()
            if s.startswith("Infinity", self.i):
                self.i += len("Infinity")
                return float("-inf") if sign == "-" else float("inf")
        while self.i < n and (s[self.i].isdigit() or s[self.i] in ".eE+-"):
            # Stop if + or - is not preceded by e/E
            if s[self.i] in "+-" and self.i > start and s[self.i - 1] not in "eE":
                break
            self.i += 1
        token = s[start : self.i]
        try:
            if "." in token or "e" in token or "E" in token:
                return float(token)
            return int(token)
        except ValueError as exc:
            raise NuxtParseError(f"Invalid number {token!r} at {start}") from exc

    def _read_ident(self) -> str:
        start = self.i
        s = self.s
        n = self.n
        while self.i < n and (s[self.i].isalnum() or s[self.i] in "_$"):
            self.i += 1
        return s[start : self.i]

    def parse_keyword_or_ident(self) -> Any:
        ident = self._read_ident()
        if not ident:
            raise NuxtParseError(f"Unexpected char {self.s[self.i : self.i + 10]!r} at {self.i}")
        if ident == "true":
            return True
        if ident == "false":
            return False
        if ident == "null" or ident == "undefined":
            return None
        if ident == "NaN":
            return None
        if ident == "Infinity":
            return float("inf")
        if ident == "void":
            # Consume the operand of `void 0`
            self.parse_value()
            return None
        if ident == "new":
            self.skip_ws()
            ctor = self._read_ident()
            self.skip_ws()
            if self.i < self.n and self.s[self.i] == "(":
                args = self.parse_arg_list()
                if ctor == "Date" and args:
                    return args[0]
                return None
            return None
        if ident == "Array":
            self.skip_ws()
            if self.i < self.n and self.s[self.i] == "(":
                args = self.parse_arg_list()
                if len(args) == 1 and isinstance(args[0], int):
                    return [None] * args[0]
                return args
        if ident in self.env:
            return self.env[ident]
        raise NuxtParseError(f"Unknown identifier {ident!r} at {self.i}")

    def parse_array(self) -> list[Any]:
        self.i += 1  # skip '['
        out: list[Any] = []
        while True:
            self.skip_ws()
            if self.i >= self.n:
                raise NuxtParseError("Unterminated array")
            if self.s[self.i] == "]":
                self.i += 1
                return out
            if self.s[self.i] == ",":
                # Sparse array hole
                out.append(None)
                self.i += 1
                continue
            out.append(self.parse_value())
            self.skip_ws()
            if self.i < self.n and self.s[self.i] == ",":
                self.i += 1
            elif self.i < self.n and self.s[self.i] == "]":
                self.i += 1
                return out
            else:
                raise NuxtParseError(f"Expected ',' or ']' in array at {self.i}")

    def parse_object(self) -> dict[str, Any]:
        self.i += 1  # skip '{'
        out: dict[str, Any] = {}
        while True:
            self.skip_ws()
            if self.i >= self.n:
                raise NuxtParseError("Unterminated object")
            if self.s[self.i] == "}":
                self.i += 1
                return out
            ch = self.s[self.i]
            if ch in ('"', "'"):
                key = self.parse_string()
            elif ch.isdigit():
                key = str(self.parse_number_or_signed())
            else:
                key = self._read_ident()
                if not key:
                    raise NuxtParseError(f"Invalid object key at {self.i}: {self.s[self.i : self.i + 20]!r}")
            self.skip_ws()
            if self.i >= self.n or self.s[self.i] != ":":
                raise NuxtParseError(f"Expected ':' after key {key!r} at {self.i}")
            self.i += 1
            out[key] = self.parse_value()
            self.skip_ws()
            if self.i < self.n and self.s[self.i] == ",":
                self.i += 1
            elif self.i < self.n and self.s[self.i] == "}":
                self.i += 1
                return out
            else:
                raise NuxtParseError(f"Expected ',' or '}}' in object at {self.i}")

    def parse_arg_list(self) -> list[Any]:
        if self.i >= self.n or self.s[self.i] != "(":
            raise NuxtParseError(f"Expected '(' at {self.i}")
        self.i += 1
        out: list[Any] = []
        while True:
            self.skip_ws()
            if self.i >= self.n:
                raise NuxtParseError("Unterminated argument list")
            if self.s[self.i] == ")":
                self.i += 1
                return out
            out.append(self.parse_value())
            self.skip_ws()
            if self.i < self.n and self.s[self.i] == ",":
                self.i += 1
            elif self.i < self.n and self.s[self.i] == ")":
                self.i += 1
                return out
            else:
                raise NuxtParseError(f"Expected ',' or ')' in arg list at {self.i}")


    def parse_body(self) -> Any:
        """Parse devalue statements (`a.b=v; a[0]=v;`) followed by `return <expr>`."""
        while True:
            self.skip_ws()
            if self.i >= self.n:
                raise NuxtParseError("Missing `return` in window.__NUXT__ function body")
            if self.s.startswith("return", self.i) and (
                self.i + 6 >= self.n or not (self.s[self.i + 6].isalnum() or self.s[self.i + 6] in "_$")
            ):
                self.i += 6
                val = self.parse_value()
                return val

            # Parse LHS: ident (.prop | [index])+
            root_name = self._read_ident()
            if not root_name or root_name not in self.env:
                raise NuxtParseError(f"Unknown assignment target {root_name!r} at {self.i}")
            target = self.env[root_name]
            steps: list[Any] = []
            while True:
                self.skip_ws()
                if self.i < self.n and self.s[self.i] == ".":
                    self.i += 1
                    prop = self._read_ident()
                    if not prop:
                        raise NuxtParseError(f"Invalid property name at {self.i}")
                    steps.append(prop)
                elif self.i < self.n and self.s[self.i] == "[":
                    self.i += 1
                    idx_val = self.parse_value()
                    self.skip_ws()
                    if self.i >= self.n or self.s[self.i] != "]":
                        raise NuxtParseError(f"Expected ']' at {self.i}")
                    self.i += 1
                    steps.append(idx_val)
                else:
                    break
            self.skip_ws()
            if self.i >= self.n or self.s[self.i] != "=":
                raise NuxtParseError(f"Expected '=' in statement at {self.i}")
            self.i += 1
            rhs = self.parse_value()
            if steps:
                cur = target
                for step in steps[:-1]:
                    cur = cur[step]
                last = steps[-1]
                if isinstance(cur, list) and isinstance(last, int):
                    while len(cur) <= last:
                        cur.append(None)
                    cur[last] = rhs
                elif isinstance(cur, dict):
                    cur[str(last)] = rhs
            else:
                self.env[root_name] = rhs
            self.skip_ws()
            if self.i < self.n and self.s[self.i] == ";":
                self.i += 1


def _find_matching_brace(src: str, open_pos: int) -> int:
    """Find matching '}' for '{' at open_pos, respecting string literals."""
    depth = 0
    i = open_pos
    n = len(src)
    in_str: str | None = None
    while i < n:
        ch = src[i]
        if in_str is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
        else:
            if ch in ('"', "'"):
                in_str = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    raise NuxtParseError("Unmatched '{' in window.__NUXT__")


def extract_nuxt_payload(html: str) -> Any:
    """Extract and safely parse `window.__NUXT__` from an SSR HTML document."""
    marker = "window.__NUXT__="
    start = html.find(marker)
    if start < 0:
        raise NuxtParseError("window.__NUXT__ marker not found")
    end = html.find("</script>", start)
    if end < 0:
        raise NuxtParseError("Closing </script> tag not found after window.__NUXT__")

    code = html[start + len(marker) : end].strip()
    if code.endswith(";"):
        code = code[:-1].strip()

    # Plain object case: window.__NUXT__={...}
    if code.startswith("{"):
        return _JSExprParser(code).parse_value()

    # IIFE case: (function(a,b,...){return {...}}(v1,v2,...))
    m = re.match(r"^\(function\(([^)]*)\)\s*\{", code)
    if not m:
        raise NuxtParseError("Unsupported window.__NUXT__ wrapper format")

    params = [p.strip() for p in m.group(1).split(",") if p.strip()]
    body_open = m.end() - 1  # position of '{'
    body_close = _find_matching_brace(code, body_open)
    body = code[body_open + 1 : body_close].strip()

    # Locate the argument list `(...)` immediately after `}`
    rest = code[body_close + 1 :].strip()
    if not rest.startswith("("):
        raise NuxtParseError("Missing IIFE argument list after function body")
    arg_parser = _JSExprParser(rest)
    args = arg_parser.parse_arg_list()

    env: dict[str, Any] = {}
    for idx, name in enumerate(params):
        env[name] = args[idx] if idx < len(args) else None

    return _JSExprParser(body, env=env).parse_body()
