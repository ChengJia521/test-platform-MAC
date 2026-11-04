"""Minimal ``multipart/form-data`` parser — the ``cgi`` replacement.

Python 3.13 removed the stdlib ``cgi`` module (PEP 594), and the platform used
``cgi.FieldStorage`` to read the PRD upload. This module re-implements only the
slice that ``web/server2.py`` and the views actually rely on:

    form.getfirst(name, default)   -> str | default
    form.getlist(name)             -> list[str]
    form[name]                     -> Field  (uploads: .filename / .file)
    name in form                   -> bool

Keeping it local avoids a new third-party dependency (python-multipart) for
what is a single file field on a single-viewer local server.
"""

from __future__ import annotations

import io
import re
import urllib.parse


def _decode(raw: bytes) -> str:
    return raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)


def _param(header: str, key: str) -> str:
    """Read a Content-Disposition parameter, e.g. name="file".

    ``filename*=UTF-8''%E4%B8%AD`` (RFC 5987) is preferred over plain
    ``filename``, which browsers still send as latin-1 in some builds.
    """
    m = re.search(rf"{key}\*=([^;]+)", header, re.I)
    if m:
        value = m.group(1).strip()
        charset, _, rest = value.partition("''")
        if rest:
            return urllib.parse.unquote(rest, encoding=charset or "utf-8",
                                        errors="replace")
        return urllib.parse.unquote(value, encoding="utf-8", errors="replace")
    m = re.search(rf'{key}="([^"]*)"', header, re.I) or \
        re.search(rf"{key}=([^;]+)", header, re.I)
    return m.group(1).strip() if m else ""


class Field:
    """One form value. Uploads also carry ``filename`` and ``file``."""

    def __init__(self, name: str, value: bytes, filename: str | None = None):
        self.name = name
        self.value = value
        self.filename = filename
        self.file = io.BytesIO(value)

    def __str__(self) -> str:
        return _decode(self.value)


class Form:
    """Lookup helper with the ``cgi.FieldStorage`` surface used by the views."""

    def __init__(self) -> None:
        self._fields: dict[str, list[Field]] = {}

    def add(self, field: Field) -> None:
        self._fields.setdefault(field.name, []).append(field)

    def getlist(self, name: str) -> list[str]:
        return [_decode(f.value) for f in self._fields.get(name, [])]

    def getfirst(self, name: str, default=None):
        fields = self._fields.get(name)
        if not fields:
            return default
        return _decode(fields[0].value)

    def get(self, name: str, default=None):
        return self.getfirst(name, default)

    def keys(self):
        return self._fields.keys()

    def __getitem__(self, name: str) -> Field:
        fields = self._fields.get(name)
        if not fields:
            raise KeyError(name)
        return fields[0]

    def __contains__(self, name: str) -> bool:
        return name in self._fields


def parse_multipart(fp, headers) -> Form:
    """Parse a multipart body read from ``fp`` (the request's ``rfile``)."""
    form = Form()
    ctype = headers.get("Content-Type", "")
    m = re.search(r'boundary=(?:"([^"]+)"|([^;]+))', ctype)
    if not m:
        return form
    boundary = (m.group(1) or m.group(2)).strip().encode("latin-1")

    length = int(headers.get("Content-Length") or 0)
    raw = fp.read(length) if length > 0 else b""

    for chunk in raw.split(b"--" + boundary):
        chunk = chunk.removeprefix(b"\r\n").removesuffix(b"\r\n")
        if not chunk or chunk == b"--":
            continue
        head, sep, body = chunk.partition(b"\r\n\r\n")
        if not sep:
            continue
        disp = ""
        for line in _decode(head).split("\r\n"):
            if line.lower().startswith("content-disposition"):
                disp = line
                break
        name = _param(disp, "name")
        if not name:
            continue
        filename = _param(disp, "filename")
        form.add(Field(name, body, filename or None))
    return form
