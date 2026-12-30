"""Edytor plikow liniowych (.ini / tekst CIF) z zachowaniem niezmienionych bajtow.

Zasady (standard danych CNMX):
* kodowanie domyslnie CP1250, bez BOM, konce linii CRLF,
* niezmienione linie sa zapisywane z oryginalnych bajtow (raw bytes), wiec nawet
  nietypowe biale znaki czy uklad znakow pozostaja bajt w bajt,
* zmienione/nowe linie sa kodowane scisle CP1250 i dostaja koniec linii pliku
  (preferowany CRLF; jesli plik mial tylko LF, zostaje LF),
* naglowek CIF `<CULTURES_CIF_BEGIN><...><XXXXXXXX>` mozna automatycznie
  przeliczyc (`update_cif_header_count`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ENCODING = "cp1250"
DEFAULT_EOL = b"\r\n"

_CIF_HEADER_RE = re.compile(
    r"^(<CULTURES_CIF_BEGIN><[0-9A-Fa-f]+><)([0-9A-Fa-f]{8})(>.*)$"
)
_CIF_FOOTER_RE = re.compile(r"^<CULTURES_CIF_END>")
_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_CIF_SECTION_RE = re.compile(r"^\s*%01%(\S+)\s*$")
_ENTRY_RE = re.compile(r"^(\s*(?:%02%)?)(\S+)(?:([ \t]+)(.*))?$")


class IniError(ValueError):
    """Blad formatu/kodowania pliku liniowego."""


@dataclass
class Section:
    """Zakres sekcji w pliku: `start` = linia naglowka, `end` = wykluczajaco."""

    name: str
    start: int
    end: int
    style: str  # "ini" ([sekcja]) albo "cif" (%01%sekcja)
    header: str


@dataclass
class Entry:
    """Wpis `klucz wartosc` (opcjonalnie z prefiksem `%02%`)."""

    line: int
    key: str
    value: str
    prefix: str
    separator: str


class _Line:
    __slots__ = ("text", "eol", "raw")

    def __init__(self, text: str, eol: bytes, raw: bytes | None = None):
        self.text = text
        self.eol = eol
        self.raw = raw

    def to_bytes(self, encoding: str) -> bytes:
        if self.raw is not None:
            return self.raw
        return self.text.encode(encoding, errors="strict") + self.eol


def _split_lines(raw: bytes) -> list[tuple[bytes, bytes]]:
    """Dzieli bajty na (tresc_bajty, koniec_linii), zachowujac CRLF/LF/brak."""
    out: list[tuple[bytes, bytes]] = []
    i = 0
    n = len(raw)
    while i < n:
        j = raw.find(b"\n", i)
        if j < 0:
            out.append((raw[i:], b""))
            break
        if j > i and raw[j - 1] == 0x0D:
            out.append((raw[i : j - 1], b"\r\n"))
        else:
            out.append((raw[i:j], b"\n"))
        i = j + 1
    return out


def _validate_text(text: str, encoding: str) -> str:
    if "\r" in text or "\n" in text:
        raise IniError(f"tekst linii nie moze zawierac CR/LF: {text!r}")
    if "\ufffd" in text:
        raise IniError("tekst linii nie moze zawierac znaku U+FFFD")
    try:
        text.encode(encoding, errors="strict")
    except UnicodeEncodeError as exc:
        raise IniError(
            f"znak nie da sie zakodowac w {encoding}: {text!r} ({exc})"
        ) from exc
    return text


def _parse_entry_text(text: str) -> Entry | None:
    stripped = text.strip()
    if not stripped or stripped.startswith((";", "//", "<", "%01%", "[")):
        return None
    match = _ENTRY_RE.match(text)
    if not match:
        return None
    prefix = match.group(1)
    key = match.group(2)
    sep = match.group(3) or ""
    value = (match.group(4) or "").strip()
    return Entry(line=-1, key=key, value=value, prefix=prefix, separator=sep)


class IniFile:
    """Plik liniowy z edycja po indeksach linii i sekcjach.

    Instancje tworz przez `IniFile.from_path(...)` lub `IniFile.from_bytes(...)`.
    """

    def __init__(
        self,
        raw: bytes = b"",
        *,
        encoding: str = DEFAULT_ENCODING,
        source: str | None = None,
        allow_bom: bool = False,
    ):
        self.encoding = encoding
        self.source = source
        self._original_bytes = raw
        if raw.startswith(b"\xef\xbb\xbf") and not allow_bom:
            raise IniError(f"niedozwolony BOM w pliku {source or '<bytes>'}")
        parts = _split_lines(raw)
        lines: list[_Line] = []
        for content_bytes, eol in parts:
            try:
                text = content_bytes.decode(encoding, errors="strict")
            except UnicodeDecodeError as exc:
                raise IniError(
                    f"blad dekodowania {encoding} w {source or '<bytes>'}: {exc}"
                ) from exc
            lines.append(_Line(text, eol, content_bytes + eol))
        self._lines = lines
        eols = {ln.eol for ln in lines if ln.eol}
        self.mixed_newlines = len(eols) > 1
        if b"\r\n" in eols or not eols:
            self.newline = b"\r\n"
        else:
            self.newline = b"\n"

    # ---------- konstruktory / odczyt ----------

    @classmethod
    def from_bytes(
        cls,
        raw: bytes,
        *,
        encoding: str = DEFAULT_ENCODING,
        source: str | None = None,
        allow_bom: bool = False,
    ) -> "IniFile":
        return cls(raw, encoding=encoding, source=source, allow_bom=allow_bom)

    @classmethod
    def from_path(
        cls,
        path: str | Path,
        *,
        encoding: str = DEFAULT_ENCODING,
        allow_bom: bool = False,
    ) -> "IniFile":
        p = Path(path)
        return cls.from_bytes(
            p.read_bytes(),
            encoding=encoding,
            source=str(p),
            allow_bom=allow_bom,
        )

    @property
    def original_bytes(self) -> bytes:
        return self._original_bytes

    @property
    def bytes(self) -> bytes:
        return self.to_bytes()

    @property
    def changed(self) -> bool:
        return self.to_bytes() != self._original_bytes

    def __len__(self) -> int:
        return len(self._lines)

    def line_text(self, index: int) -> str:
        return self._lines[index].text

    def line_eol(self, index: int) -> bytes:
        return self._lines[index].eol

    @property
    def lines(self) -> list[str]:
        return [ln.text for ln in self._lines]

    def to_bytes(self) -> bytes:
        return b"".join(ln.to_bytes(self.encoding) for ln in self._lines)

    def to_text(self) -> str:
        return self.to_bytes().decode(self.encoding, errors="strict")

    # ---------- sekcje / wpisy ----------

    def sections(self, name: str | None = None) -> list[Section]:
        """Zwraca sekcje (opcjonalnie tylko o danej nazwie)."""
        raw_sections: list[Section] = []
        current: Section | None = None
        for i, ln in enumerate(self._lines):
            text = ln.text
            m_ini = _SECTION_RE.match(text)
            if m_ini:
                if current is not None:
                    current.end = i
                    raw_sections.append(current)
                current = Section(
                    name=m_ini.group(1).strip(),
                    start=i,
                    end=len(self._lines),
                    style="ini",
                    header=text,
                )
                continue
            m_cif = _CIF_SECTION_RE.match(text)
            if m_cif:
                if current is not None:
                    current.end = i
                    raw_sections.append(current)
                current = Section(
                    name=m_cif.group(1).strip(),
                    start=i,
                    end=len(self._lines),
                    style="cif",
                    header=text,
                )
                continue
            if _CIF_FOOTER_RE.match(text.lstrip()):
                if current is not None:
                    current.end = i
                    raw_sections.append(current)
                    current = None
        if current is not None:
            raw_sections.append(current)
        if name is not None:
            raw_sections = [s for s in raw_sections if s.name == name]
        return raw_sections

    def entries(self, section: Section) -> list[Entry]:
        out: list[Entry] = []
        for i in range(section.start + 1, min(section.end, len(self._lines))):
            text = self._lines[i].text
            parsed = _parse_entry_text(text)
            if parsed is None:
                continue
            parsed.line = i
            out.append(parsed)
        return out

    def find_entries(self, section: Section, key: str) -> list[Entry]:
        return [e for e in self.entries(section) if e.key == key]

    def find_entry(self, section: Section, key: str) -> Entry | None:
        found = self.find_entries(section, key)
        return found[0] if found else None

    def find_sections(
        self,
        name: str,
        key: str | None = None,
        value: str | int | None = None,
    ) -> list[Section]:
        """Sekcje o nazwie `name`; opcjonalnie z wpisem `key` rownym `value`."""
        result = self.sections(name)
        if key is None:
            return result
        wanted = None if value is None else str(value).strip()
        matched: list[Section] = []
        for sec in result:
            for entry in self.entries(sec):
                if entry.key == key and (wanted is None or entry.value == wanted):
                    matched.append(sec)
                    break
        return matched

    def find_section(
        self,
        name: str,
        key: str | None = None,
        value: str | int | None = None,
    ) -> Section | None:
        found = self.find_sections(name, key, value)
        return found[0] if found else None

    # ---------- mutacje ----------

    def _check_index(self, index: int, allow_end: bool = False) -> None:
        limit = len(self._lines) + (1 if allow_end else 0)
        if index < 0 or index >= limit:
            raise IndexError(f"indeks linii poza zakresem: {index}")

    def set_line_text(self, index: int, text: str) -> None:
        self._check_index(index)
        _validate_text(text, self.encoding)
        line = self._lines[index]
        if line.text == text and line.raw is not None:
            return
        line.text = text
        line.raw = None

    def set_entry_value(self, line_index: int, new_value: str) -> None:
        self._check_index(line_index)
        text = self._lines[line_index].text
        entry = _parse_entry_text(text)
        if entry is None:
            raise IniError(
                f"linia {line_index + 1} nie jest wpisem klucz/wartosc: {text!r}"
            )
        _validate_text(str(new_value), self.encoding)
        value = str(new_value)
        sep = entry.separator or (" " if value else "")
        new_text = entry.prefix + entry.key + (sep + value if value else "")
        self.set_line_text(line_index, new_text)

    def set_value(self, section: Section, key: str, value: str) -> None:
        """Podmienia wartosc pierwszego wpisu `key` w sekcji; brak => IniError."""
        entry = self.find_entry(section, key)
        if entry is None:
            raise IniError(
                f"sekcja {section.name!r} (linia {section.start + 1}) nie ma klucza {key!r}"
            )
        self.set_entry_value(entry.line, value)

    def insert_lines(self, index: int, texts: list[str] | tuple[str, ...], *, eol: bytes | None = None) -> None:
        self._check_index(index, allow_end=True)
        use_eol = self.newline if eol is None else eol
        checked = [_validate_text(t, self.encoding) for t in texts]
        if not checked:
            return
        if index > 0 and index == len(self._lines):
            last = self._lines[-1]
            if last.eol == b"":
                last.eol = use_eol
                last.raw = None
        new_lines = [_Line(t, use_eol, None) for t in checked]
        self._lines[index:index] = new_lines

    def append_lines(self, texts: list[str] | tuple[str, ...]) -> None:
        self.insert_lines(len(self._lines), texts)

    def insert_section(
        self,
        index: int,
        name: str,
        entries: list[tuple[str, str]] | tuple[tuple[str, str], ...],
        *,
        style: str = "ini",
    ) -> Section:
        if "\r" in name or "\n" in name or not name.strip():
            raise IniError(f"niedozwolona nazwa sekcji: {name!r}")
        lines: list[str] = []
        if style == "ini":
            lines.append(f"[{name}]")
        elif style == "cif":
            lines.append(f"%01%{name}")
        else:
            raise IniError(f"nieznany styl sekcji: {style!r}")
        for key, value in entries:
            _validate_text(str(key), self.encoding)
            value_str = "" if value is None else str(value)
            if value_str != "":
                _validate_text(value_str, self.encoding)
            prefix = "%02%" if style == "cif" else ""
            lines.append(prefix + key + ((" " + value_str) if value_str != "" else ""))
        self.insert_lines(index, lines)
        for sec in self.sections(name):
            if sec.start == index:
                return sec
        raise IniError("nie udalo sie dodac sekcji")  # pragma: no cover

    def content_end_index(self) -> int:
        """Indeks przed stopka `<CULTURES_CIF_END>` (albo len(lines))."""
        for i, ln in enumerate(self._lines):
            if _CIF_FOOTER_RE.match(ln.text.lstrip()):
                return i
        return len(self._lines)

    def append_section(
        self,
        name: str,
        entries: list[tuple[str, str]] | tuple[tuple[str, str], ...],
        *,
        style: str = "ini",
    ) -> Section:
        return self.insert_section(self.content_end_index(), name, entries, style=style)

    def append_entries_to_section(
        self,
        section: Section,
        lines: list[tuple[str, str]] | tuple[tuple[str, str], ...],
        *,
        insert_at: int | None = None,
    ) -> None:
        """Dopisuje wpisy na koncu sekcji (lub pod wskazanym indeksem)."""
        if insert_at is None:
            index = section.end
        else:
            index = insert_at
        style = section.style
        prefix = "%02%" if style == "cif" else ""
        out: list[str] = []
        for key, value in lines:
            _validate_text(str(key), self.encoding)
            value_str = "" if value is None else str(value)
            if value_str != "":
                _validate_text(value_str, self.encoding)
            out.append(prefix + key + ((" " + value_str) if value_str != "" else ""))
        self.insert_lines(index, out)

    def delete_lines(self, start: int, end: int | None = None) -> None:
        if end is None:
            end = start + 1
        if start < 0 or end < start or end > len(self._lines):
            raise IndexError(f"zakres linii poza plikiem: {start}..{end}")
        del self._lines[start:end]

    def delete_section(self, section: Section) -> None:
        self.delete_lines(section.start, section.end)

    # ---------- naglowek CIF ----------

    def cif_header(self) -> tuple[int, int, int]:
        """Zwraca (indeks_linii_naglowka, zadeklarowana_liczba, rzeczywista)."""
        header_idx: int | None = None
        footer_idx: int | None = None
        declared: int | None = None
        for i, ln in enumerate(self._lines):
            if header_idx is None:
                m = _CIF_HEADER_RE.match(ln.text)
                if m:
                    header_idx = i
                    declared = int(m.group(2), 16)
            if _CIF_FOOTER_RE.match(ln.text.lstrip()):
                footer_idx = i
                break
        if header_idx is None:
            raise IniError("brak naglowka <CULTURES_CIF_BEGIN>")
        if footer_idx is None:
            raise IniError("brak stopki <CULTURES_CIF_END>")
        actual = footer_idx - header_idx - 1
        assert declared is not None
        return header_idx, declared, actual

    def update_cif_header_count(self) -> int:
        """Przelicza 8-heksadecymalne pole licznika linii w naglowku CIF."""
        header_idx, declared, actual = self.cif_header()
        if declared == actual:
            return actual
        text = self._lines[header_idx].text
        m = _CIF_HEADER_RE.match(text)
        assert m is not None
        new_text = f"{m.group(1)}{actual:08X}{m.group(3)}"
        self.set_line_text(header_idx, new_text)
        return actual
