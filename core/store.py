"""Odczyt plikow danych gry: kodowanie, parser INI/CIF, dekodowanie .cif.

Kod przeniesiony z zamrozonego prototypu `.ai/scripts/modkit.py` (patrz README).
"""

from __future__ import annotations

import hashlib
import re
import shlex
import subprocess
from pathlib import Path

CIF2TXT_REL = Path("mapper tools") / "cif2txt.exe"


def sniff_encoding(data: bytes) -> str:
    """UTF-8, gdy bajty sa poprawnym UTF-8; inaczej CP1250 (ANSI gier Cultures)."""
    try:
        data.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "cp1250"


def decode_bytes(data: bytes) -> str:
    enc = sniff_encoding(data)
    try:
        return data.decode(enc)
    except UnicodeDecodeError:
        return data.decode(enc, errors="replace")


class Section:
    """Jedna sekcja pliku: nazwa + lista par (klucz, tokeny)."""

    __slots__ = ("name", "entries", "line")

    def __init__(self, name: str, line: int = 0):
        self.name = name
        self.entries: list[tuple[str, list[str]]] = []
        self.line = line

    def add(self, key: str, rest: str):
        try:
            toks = shlex.split(rest)
        except ValueError:
            toks = rest.split()
        self.entries.append((key, toks))

    def items(self) -> dict[str, list[list[str]]]:
        out: dict[str, list[list[str]]] = {}
        for key, toks in self.entries:
            out.setdefault(key, []).append(toks)
        return out


def parse_text(text: str) -> list[Section]:
    """Parsuje `[sekcja]` oraz CIF-text `%01%sekcja` / `%02%klucz wartosc`."""
    sections: list[Section] = []
    cur: Section | None = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("//") or line.startswith("<"):
            continue
        if line.startswith("[") and "]" in line:
            cur = Section(line[1:line.index("]")].strip(), lineno)
            sections.append(cur)
            continue
        if line.startswith("%01%"):
            cur = Section(line[4:].strip(), lineno)
            sections.append(cur)
            continue
        m = re.match(r"%02%(\S+)(?:\s+(.*))?$", line)
        if m:
            if cur is None:
                cur = Section("", lineno)
                sections.append(cur)
            cur.add(m.group(1), m.group(2) or "")
            continue
        m = re.match(r"(\S+)(?:\s+(.*))?$", line)
        if m:
            if cur is None:
                cur = Section("", lineno)
                sections.append(cur)
            cur.add(m.group(1), m.group(2) or "")
    return sections


def read_text(path: Path) -> str:
    return decode_bytes(path.read_bytes())


def decode_cif(
    game_dir: Path,
    src: Path,
    cache_dir: Path,
    cif2txt: Path | None = None,
) -> str:
    """Dekoduje .cif przez `mapper tools/cif2txt.exe`; wynik cache'owany po mtime."""
    exe = cif2txt or (game_dir / CIF2TXT_REL)
    if not exe.is_file():
        raise FileNotFoundError(f"brak cif2txt: {exe}")
    if not src.is_file():
        raise FileNotFoundError(f"brak pliku cif: {src}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    h = hashlib.md5(str(src).encode("utf-8", "replace")).hexdigest()[:8]
    dst = cache_dir / f"{src.stem}_{h}.txt"
    if not dst.is_file() or src.stat().st_mtime > dst.stat().st_mtime:
        proc = subprocess.run(
            [str(exe), "C", str(src), str(dst)],
            capture_output=True,
            cwd=str(game_dir),
        )
        if proc.returncode != 0 or not dst.is_file():
            out = (proc.stdout or b"") + (proc.stderr or b"")
            raise RuntimeError(
                f"cif2txt nie powiodlo sie dla {src}: {out.decode('cp1250', 'replace')}"
            )
    return read_text(dst)
