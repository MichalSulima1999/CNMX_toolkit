"""Szablony PNG: eksport istniejacych sprite'ow gry jako wzorow do przerysowania.

* sterty surowcow: klatki 15..19 `ls_goods.bmd` (kamien 1..5) z paleta `goods_stone`,
* budynki: klatka i paleta wybranego budynku z jego bloku `[GfxHouse]`.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import bmd
from .cif import decode_cif_bytes
from .goods import BOBS_DIR_REL
from .graphics import PALETTES_CIF_REL, extract_pcx_palette
from .houses import HOUSE_GFX_REL
from .inifile import IniFile

_QUOTED_RE = re.compile(r'"([^"]+)"')

# Klatki sterty kamienia w `ls_goods.bmd` (GfxFrames 1..5 -> 15..19).
PILE_TEMPLATE_FRAMES = [
    (1, 15, "Sterta kamienia — rozmiar 1/5"),
    (2, 16, "Sterta kamienia — rozmiar 2/5"),
    (3, 17, "Sterta kamienia — rozmiar 3/5"),
    (4, 18, "Sterta kamienia — rozmiar 4/5"),
    (5, 19, "Sterta kamienia — rozmiar 5/5"),
]

_PALETTE_CACHE: dict[tuple[str, str], list[tuple[int, int, int]]] = {}


def _unquote(value: str) -> str:
    v = value.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        return v[1:-1]
    return v


def resolve_bob_library(game_dir: str | Path, filename: str) -> Path:
    """Bezpiecznie rozwiazuje nazwe biblioteki `.bmd` w katalogu bobs."""
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise FileNotFoundError(f"niepoprawna nazwa biblioteki: {filename!r}")
    path = Path(game_dir) / BOBS_DIR_REL / filename
    if not path.is_file():
        raise FileNotFoundError(f"brak biblioteki sprite'ow: {filename}")
    return path


def load_palette_by_name(
    game_dir: str | Path,
    name: str,
    *,
    cif2txt: Path | None = None,
) -> list[tuple[int, int, int]]:
    """Zwraca 256 kolorow palety `GfxPalette256` o `editname` = `name`."""
    game = Path(game_dir)
    cache_key = (str(game), name.lower())
    if cache_key in _PALETTE_CACHE:
        return _PALETTE_CACHE[cache_key]
    path = game / PALETTES_CIF_REL
    if not path.is_file():
        raise FileNotFoundError(f"brak palettes.cif: {path}")
    text = decode_cif_bytes(game, path, cif2txt=cif2txt).decode("cp1250", errors="replace")
    ini = IniFile.from_bytes(text.encode("cp1250", errors="replace"))
    target = name.strip().lower()
    for sec in ini.sections("GfxPalette256"):
        en = ini.find_entry(sec, "editname")
        if not en or _unquote(en.value).lower() != target:
            continue
        gf = ini.find_entry(sec, "gfxfile")
        if not gf:
            raise FileNotFoundError(f"paleta '{name}' nie ma gfxfile")
        rel = _unquote(gf.value).replace("\\", "/")
        pcx_path = game / rel
        if not pcx_path.is_file():
            raise FileNotFoundError(f"brak pliku palety: {rel}")
        pal = extract_pcx_palette(pcx_path.read_bytes())
        _PALETTE_CACHE[cache_key] = pal
        return pal
    raise FileNotFoundError(f"paleta '{name}' nie istnieje w palettes.cif")


def render_frame_png(
    game_dir: str | Path,
    filename: str,
    frame_index: int,
    palette_name: str | None = None,
    *,
    cif2txt: Path | None = None,
) -> bytes:
    """Renderuje klatke biblioteki `.bmd` do bajtow PNG (z opcjonalna paleta)."""
    lib = bmd.load_bmd_file(resolve_bob_library(game_dir, filename))
    if frame_index < 0 or frame_index >= len(lib.frames):
        raise IndexError(
            f"klatka {frame_index} poza zakresem {filename} (0..{len(lib.frames) - 1})"
        )
    palette = (
        load_palette_by_name(game_dir, palette_name, cif2txt=cif2txt) if palette_name else None
    )
    rgba = bmd.frame_to_rgba(lib, frame_index, palette)
    return bmd.encode_png(rgba)


def list_pile_templates(game_dir: str | Path) -> list[dict]:
    """Szablony stert (5 rozmiarow kamienia) z gotowymi URL-ami pobierania."""
    game = Path(game_dir)
    lib_path = game / BOBS_DIR_REL / "ls_goods.bmd"
    if not lib_path.is_file():
        return []
    out: list[dict] = []
    for valency, frame, label in PILE_TEMPLATE_FRAMES:
        out.append(
            {
                "valency": valency,
                "frame": frame,
                "label": label,
                "file": "ls_goods.bmd",
                "palette": "goods_stone",
                "filename": f"szablon_sterta_kamien_{valency}.png",
                "url": f"/api/template/frame.png?file=ls_goods.bmd&index={frame}&palette=goods_stone",
            }
        )
    return out


def house_template_spec(game_dir: str | Path, house_id: int) -> dict:
    """Odczytuje biblioteke, klatke i palete budynku z jego bloku `[GfxHouse]`."""
    game = Path(game_dir)
    path = game / HOUSE_GFX_REL
    if not path.is_file():
        raise FileNotFoundError(f"brak pliku [GfxHouse]: {path}")
    ini = IniFile.from_path(path)
    for sec in ini.sections("GfxHouse"):
        matched = False
        for entry in ini.find_entries(sec, "LogicType"):
            parts = entry.value.split()
            if len(parts) >= 2:
                try:
                    if int(parts[0]) == 0 and int(parts[1]) == house_id:
                        matched = True
                        break
                except ValueError:
                    continue
        if not matched:
            continue
        libs = ini.find_entry(sec, "GfxBobLibs")
        if not libs:
            raise FileNotFoundError(f"budynek {house_id} nie ma GfxBobLibs")
        quoted = _QUOTED_RE.findall(libs.value)
        if not quoted:
            raise FileNotFoundError(f"budynek {house_id}: pusty GfxBobLibs")
        first_path = quoted[0].replace("/", "\\")
        filename = first_path.split("\\")[-1]
        bobid = ini.find_entry(sec, "GfxBobId")
        frame = 0
        if bobid:
            parts = bobid.value.split()
            if len(parts) >= 2:
                try:
                    frame = int(parts[1])
                except ValueError:
                    frame = 0
        pal_entry = ini.find_entry(sec, "GfxPalette")
        palette = ""
        if pal_entry:
            pq = _QUOTED_RE.findall(pal_entry.value)
            if pq:
                palette = pq[0]
        en = ini.find_entry(sec, "EditName")
        edit_name = _unquote(en.value) if en else f"budynek {house_id}"
        return {
            "house_id": house_id,
            "edit_name": edit_name,
            "file": filename,
            "frame": frame,
            "palette": palette,
            "url": f"/api/template/house.png?id={house_id}",
        }
    raise FileNotFoundError(f"brak bloku [GfxHouse] dla LogicType 0 {house_id}")


def render_house_template_png(
    game_dir: str | Path,
    house_id: int,
    *,
    cif2txt: Path | None = None,
) -> bytes:
    spec = house_template_spec(game_dir, house_id)
    return render_frame_png(
        game_dir,
        spec["file"],
        spec["frame"],
        spec["palette"] or None,
        cif2txt=cif2txt,
    )
