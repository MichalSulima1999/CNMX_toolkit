"""Bezpieczna obsluga plikow `.cif` przez `mapper tools/cif2txt.exe C/T`.

`cif2txt C` dekoduje binarny `.cif` do tekstu CIF (CP1250, CRLF) z naglowkiem
`<CULTURES_CIF_BEGIN><...><XXXXXXXX>` i stopka `<CULTURES_CIF_END>`.
`cif2txt T` koduje tekst z powrotem. Round-trip bez zmian jest bajt w bajt
identyczny (sprawdzone na `landscapetypes.cif` i `goodgraphics.cif`).

`CifEditor` laczy dekodowanie z `IniFile` (edycja linii z zachowaniem bajtow)
oraz automatycznym przeliczeniem licznika linii w naglowku przy zapisie.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from .inifile import DEFAULT_ENCODING, IniFile
from .safeio import Change

CIF2TXT_REL = Path("mapper tools") / "cif2txt.exe"


class CifError(RuntimeError):
    """Blad wywolania cif2txt lub niepoprawny wynik konwersji."""


def find_cif2txt(game_dir: Path | str, cif2txt: Path | str | None = None) -> Path:
    exe = Path(cif2txt) if cif2txt is not None else Path(game_dir) / CIF2TXT_REL
    if not exe.is_file():
        raise FileNotFoundError(f"brak cif2txt: {exe}")
    return exe


def _run_cif2txt(
    exe: Path,
    mode: str,
    src: Path,
    dst: Path,
    *,
    cwd: Path,
) -> None:
    if dst.exists():
        dst.unlink()
    try:
        proc = subprocess.run(
            [str(exe), mode, str(src), str(dst)],
            capture_output=True,
            cwd=str(cwd),
        )
    except OSError as exc:
        raise CifError(f"nie mozna uruchomic cif2txt ({exe}): {exc}") from exc
    if proc.returncode != 0 or not dst.is_file():
        out = (proc.stdout or b"") + b"\n" + (proc.stderr or b"")
        raise CifError(
            f"cif2txt {mode} ({src}) nie powiodlo sie, rc={proc.returncode}: "
            f"{out.decode('cp1250', errors='replace').strip()}"
        )


def decode_cif_bytes(
    game_dir: Path | str,
    src: Path | str,
    *,
    cif2txt: Path | str | None = None,
    tmp_dir: Path | str | None = None,
    encoding: str = DEFAULT_ENCODING,
) -> bytes:
    """Dekoduje `.cif` do surowych bajtow tekstu CIF (przez `cif2txt C`)."""
    game = Path(game_dir)
    source = Path(src)
    if not source.is_file():
        raise FileNotFoundError(f"brak pliku cif: {source}")
    exe = find_cif2txt(game, cif2txt)
    with tempfile.TemporaryDirectory(prefix="cnmx-cif-", dir=tmp_dir) as td:
        out = Path(td) / "decoded.txt"
        _run_cif2txt(exe, "C", source, out, cwd=game)
        return out.read_bytes()


def encode_cif_bytes(
    game_dir: Path | str,
    text_bytes: bytes,
    *,
    cif2txt: Path | str | None = None,
    tmp_dir: Path | str | None = None,
    encoding: str = DEFAULT_ENCODING,
    verify_roundtrip: bool = True,
) -> bytes:
    """Koduje tekst CIF (CP1250) z powrotem do binarnych bajtow `.cif`."""
    game = Path(game_dir)
    exe = find_cif2txt(game, cif2txt)
    with tempfile.TemporaryDirectory(prefix="cnmx-cif-", dir=tmp_dir) as td:
        tmp = Path(td)
        in_txt = tmp / "input.txt"
        out_cif = tmp / "output.cif"
        in_txt.write_bytes(text_bytes)
        _run_cif2txt(exe, "T", in_txt, out_cif, cwd=game)
        result = out_cif.read_bytes()
        if verify_roundtrip:
            rt_txt = tmp / "roundtrip.txt"
            _run_cif2txt(exe, "C", out_cif, rt_txt, cwd=game)
            rt = rt_txt.read_bytes()
            if rt != text_bytes:
                raise CifError(
                    "round-trip cif2txt nie jest identyczny z tekstem wejsciowym "
                    f"({len(rt)} B vs {len(text_bytes)} B)"
                )
        return result


class CifEditor:
    """Edytor pliku `.cif`: dekoduje do `IniFile`, koduje z powrotem z weryfikacja."""

    def __init__(
        self,
        game_dir: Path | str,
        path: Path | str,
        *,
        cif2txt: Path | str | None = None,
        tmp_dir: Path | str | None = None,
        encoding: str = DEFAULT_ENCODING,
    ):
        self.game_dir = Path(game_dir)
        self.path = Path(path)
        self.cif2txt = cif2txt
        self.tmp_dir = tmp_dir
        self.encoding = encoding
        if not self.path.is_file():
            raise FileNotFoundError(f"brak pliku cif: {self.path}")
        self.source_bytes = self.path.read_bytes()
        self.text_bytes = decode_cif_bytes(
            self.game_dir,
            self.path,
            cif2txt=cif2txt,
            tmp_dir=tmp_dir,
            encoding=encoding,
        )
        self.ini = IniFile.from_bytes(
            self.text_bytes,
            encoding=encoding,
            source=str(self.path),
        )

    def to_text_bytes(self) -> bytes:
        """Tekst CIF po edycji z przeliczonym licznikiem naglowka."""
        self.ini.update_cif_header_count()
        return self.ini.to_bytes()

    def build_bytes(self, *, verify_roundtrip: bool = True) -> bytes:
        """Zwraca nowe binarne bajty `.cif` (nie zapisuje pliku)."""
        return encode_cif_bytes(
            self.game_dir,
            self.to_text_bytes(),
            cif2txt=self.cif2txt,
            tmp_dir=self.tmp_dir,
            encoding=self.encoding,
            verify_roundtrip=verify_roundtrip,
        )

    def make_change(self, *, verify_roundtrip: bool = True) -> Change:
        """Zwraca `Change` z diffem tekstowym (tekst CIF przed/po edycji)."""
        new_text_bytes = self.to_text_bytes()
        new_cif = encode_cif_bytes(
            self.game_dir,
            new_text_bytes,
            cif2txt=self.cif2txt,
            tmp_dir=self.tmp_dir,
            encoding=self.encoding,
            verify_roundtrip=verify_roundtrip,
        )
        old_text = self.text_bytes.decode(self.encoding, errors="strict")
        new_text = new_text_bytes.decode(self.encoding, errors="strict")
        return Change(
            self.path,
            self.source_bytes,
            new_cif,
            diff_old_text=old_text,
            diff_new_text=new_text,
        )
