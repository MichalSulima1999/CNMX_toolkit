"""Obsluga palet `.pcx` (256 kolorow), `palettes.cif`, `randompalette.cif` i stert.

W silniku Cultures istniejace modele `.bmd` (dobra, sterty na ziemi, budynki)
sa kolorowane przez 8-bitowe pliki `.pcx` (901 B: 128 B naglowek + 4 B piksele
2x2 + marker `0x0C` + 768 B paleta RGB 256x3). Ten modul operuje wylacznie na
bibliotece standardowej Pythona (bez PIL).
"""

from __future__ import annotations

import re
from pathlib import Path

from .cif import CifEditor, decode_cif_bytes
from .inifile import IniFile, Section

PALETTES_CIF_REL = Path("Data") / "engine2d" / "inis" / "palettes" / "palettes.cif"
LANDSCAPES_CIF_REL = Path("Data") / "engine2d" / "inis" / "landscapes" / "landscapes.cif"
LANDSCAPETYPES_CIF_REL = Path("Data") / "logic" / "landscapetypes.cif"
RANDOMPALETTE_CIF_REL = Path("Data") / "engine2d" / "inis" / "humans" / "randompalette.cif"
GOODS_PAL_DIR_REL = Path("Data") / "engine2d" / "bin" / "palettes" / "goods"
LANDSCAPES_PAL_DIR_REL = Path("Data") / "engine2d" / "bin" / "palettes" / "landscapes"
HOUSE_GFX_REL = Path("CN.PLMOD") / "budynki12" / "houses" / "houses.ini"

MAX_PCX_UPLOAD_BYTES = 256 * 1024
_HEX_COLOR_RE = re.compile(r"^#?([0-9A-Fa-f]{6})$")
_SLUG_BAD_RE = re.compile(r"[^a-z0-9_]+")


class GraphicsError(ValueError):
    """Blad walidacji palety/pliku graficznego."""


def _strip_quotes(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return value[1:-1]
    return value


def sanitize_slug(name: str, fallback: str = "custom") -> str:
    text = str(name or "").strip().lower().replace(" ", "_").replace("-", "_")
    text = _SLUG_BAD_RE.sub("", text).strip("_")
    return text or fallback


def parse_hex_color(value: str) -> tuple[int, int, int]:
    match = _HEX_COLOR_RE.match(str(value or "").strip())
    if not match:
        raise GraphicsError(f"niepoprawny kolor hex (oczekiwano #RRGGBB): {value!r}")
    raw = match.group(1)
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)


def validate_pcx_bytes(data: bytes) -> bytes:
    """Sprawdza, czy dane sa poprawnym 8-bitowym plikiem PCX z paleta 256 kolorow."""
    if not isinstance(data, (bytes, bytearray)):
        raise GraphicsError("dane PCX musza byc bajtami")
    raw = bytes(data)
    if len(raw) < 128 + 1 + 768:
        raise GraphicsError(f"plik PCX jest za krotki ({len(raw)} B)")
    if len(raw) > MAX_PCX_UPLOAD_BYTES:
        raise GraphicsError(f"plik PCX przekracza limit {MAX_PCX_UPLOAD_BYTES} B")
    if raw[0] != 0x0A:
        raise GraphicsError("brak naglowka PCX (bajt 0 != 0x0A)")
    if raw[3] != 8:
        raise GraphicsError(f"obslugiwane sa tylko 8-bitowe pliki PCX (bitsPerPixel={raw[3]})")
    if raw[-769] != 0x0C:
        raise GraphicsError("brak markera palety 256 kolorow (bajt -769 != 0x0C)")
    return raw


def extract_pcx_palette(data: bytes) -> list[tuple[int, int, int]]:
    """Zwraca 256 trojek (R, G, B) z poprawnego pliku PCX."""
    raw = validate_pcx_bytes(data)
    pal = raw[-768:]
    return [(pal[i * 3], pal[i * 3 + 1], pal[i * 3 + 2]) for i in range(256)]


def recolor_pcx_bytes(
    source_pcx: bytes,
    hex_color: str,
    *,
    strength: float = 0.85,
    brightness: float = 1.0,
) -> bytes:
    """Tworzy nowa palete PCX na bazie `source_pcx`, zachowujac cieniowanie.

    Indeks 0 pozostaje bez zmian (klucz przezroczystosci silnika).
    Dla kazdego pozostalego koloru obliczana jest luminancja bazowa i mieszana
    z kolorem docelowym (`strength` 0..1, `brightness` 0.1..2.0).
    """
    raw = validate_pcx_bytes(source_pcx)
    tr, tg, tb = parse_hex_color(hex_color)
    s = max(0.0, min(1.0, float(strength)))
    b = max(0.1, min(2.0, float(brightness)))

    out = bytearray(raw)
    pal_start = len(out) - 768
    for i in range(1, 256):
        off = pal_start + i * 3
        r, g, bl = out[off], out[off + 1], out[off + 2]
        lum = (0.299 * r + 0.587 * g + 0.114 * bl) / 255.0
        # Zachowaj cieniowanie oryginalnej palety (skalowane jasnoscia).
        nr = tr * lum * b
        ng = tg * lum * b
        nb = tb * lum * b
        out[off] = max(0, min(255, round(r * (1.0 - s) + nr * s)))
        out[off + 1] = max(0, min(255, round(g * (1.0 - s) + ng * s)))
        out[off + 2] = max(0, min(255, round(bl * (1.0 - s) + nb * s)))
    return bytes(out)


def list_pcx_files(game_dir: Path, kind: str) -> list[dict]:
    """Lista dostepnych plikow bazowych `.pcx` (`kind`: 'goods' lub 'houses')."""
    if kind == "goods":
        base = game_dir / GOODS_PAL_DIR_REL
        rel_dir = GOODS_PAL_DIR_REL
    elif kind == "houses":
        base = game_dir / LANDSCAPES_PAL_DIR_REL
        rel_dir = LANDSCAPES_PAL_DIR_REL
    else:
        return []
    if not base.is_dir():
        return []
    out: list[dict] = []
    for path in sorted(base.glob("*.pcx")):
        if kind == "houses" and not path.name.lower().startswith("haus"):
            continue
        out.append(
            {
                "name": path.name,
                "stem": path.stem,
                "rel_path": (rel_dir / path.name).as_posix(),
            }
        )
    return out


def resolve_pcx_path(game_dir: Path, kind: str, filename: str) -> Path:
    """Bezpiecznie rozwiazuje nazwe pliku `.pcx` w katalogu bazowym."""
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        raise GraphicsError(f"niepoprawna nazwa pliku PCX: {filename!r}")
    base = game_dir / (GOODS_PAL_DIR_REL if kind == "goods" else LANDSCAPES_PAL_DIR_REL)
    path = (base / filename).resolve()
    try:
        path.relative_to(base.resolve())
    except ValueError as exc:
        raise GraphicsError("sciezka PCX poza dozwolonym katalogiem") from exc
    if not path.is_file():
        raise FileNotFoundError(f"brak pliku PCX: {filename}")
    return path


def list_registered_palettes(
    game_dir: Path,
    *,
    cif2txt: Path | None = None,
) -> list[dict]:
    """Odczytuje `GfxPalette256` z `palettes.cif`."""
    path = game_dir / PALETTES_CIF_REL
    if not path.is_file():
        return []
    text = decode_cif_bytes(game_dir, path, cif2txt=cif2txt).decode("cp1250", errors="replace")
    ini = IniFile.from_bytes(text.encode("cp1250", errors="replace"))
    out: list[dict] = []
    seen: set[str] = set()
    for sec in ini.sections("GfxPalette256"):
        en = ini.find_entry(sec, "editname")
        gf = ini.find_entry(sec, "gfxfile")
        if not en:
            continue
        name = _strip_quotes(en.value)
        if name in seen:
            continue
        seen.add(name)
        out.append({"name": name, "file": _strip_quotes(gf.value) if gf else ""})
    return out


def list_house_palette_names(game_dir: Path) -> list[str]:
    """Zwraca nazwy palet uzywanych w `[GfxHouse]` (pojedyncze)."""
    path = game_dir / HOUSE_GFX_REL
    if not path.is_file():
        return []
    ini = IniFile.from_path(path)
    seen: set[str] = set()
    for sec in ini.sections("GfxHouse"):
        for entry in ini.find_entries(sec, "GfxPalette"):
            for part in re.findall(r'"([^"]+)"', entry.value):
                seen.add(part)
    return sorted(seen)


def list_randompalette_patch_colors(
    game_dir: Path,
    *,
    cif2txt: Path | None = None,
) -> list[str]:
    """Zwraca liste nazw kolorow do `Patch 14/15` w `randompalette.cif`."""
    path = game_dir / RANDOMPALETTE_CIF_REL
    if not path.is_file():
        return []
    text = decode_cif_bytes(game_dir, path, cif2txt=cif2txt).decode("cp1250", errors="replace")
    ini = IniFile.from_bytes(text.encode("cp1250", errors="replace"))
    refs: set[str] = set()
    for sec in ini.sections("RandomPalette"):
        for entry in ini.find_entries(sec, "Patch"):
            m = re.search(r'"([^"]+)"', entry.value)
            if not m:
                continue
            name = m.group(1)
            if name.startswith(("colors", "hair", "special")):
                refs.add(name)
    return sorted(refs)


def list_pile_templates(
    game_dir: Path,
    *,
    cif2txt: Path | None = None,
) -> list[dict]:
    """Zwraca szablony stert towarow z `landscapes.cif`."""
    path = game_dir / LANDSCAPES_CIF_REL
    if not path.is_file():
        return []
    text = decode_cif_bytes(game_dir, path, cif2txt=cif2txt).decode("cp1250", errors="replace")
    ini = IniFile.from_bytes(text.encode("cp1250", errors="replace"))
    out: list[dict] = []
    for sec in ini.sections("GfxLandscape"):
        en = ini.find_entry(sec, "EditName")
        lt = ini.find_entry(sec, "LogicType")
        pal = ini.find_entry(sec, "GfxPalette")
        if not en:
            continue
        name = _strip_quotes(en.value)
        if "pile" not in name.lower():
            continue
        out.append(
            {
                "editname": name,
                "logictype": int(lt.value) if lt and lt.value.strip().isdigit() else None,
                "palette": _strip_quotes(pal.value) if pal else "",
            }
        )
    return out


def find_palette_entry(ini: IniFile, editname: str) -> Section | None:
    target = editname.strip().lower()
    for sec in ini.sections("GfxPalette256"):
        en = ini.find_entry(sec, "editname")
        if en and _strip_quotes(en.value).lower() == target:
            return sec
    return None


def append_palette_cif_entry(editor: CifEditor, editname: str, rel_gfxfile: str) -> None:
    if find_palette_entry(editor.ini, editname) is not None:
        raise GraphicsError(f"paleta '{editname}' juz istnieje w palettes.cif")
    win_path = rel_gfxfile.replace("/", "\\").lower()
    editor.ini.append_section(
        "GfxPalette256",
        [
            ("editname", f'"{editname}"'),
            ("gfxfile", f'"{win_path}"'),
            ("gfxpreshade", "1"),
        ],
        style="cif",
    )


def find_randompalette_entry(ini: IniFile, name: str) -> Section | None:
    target = name.strip().lower()
    for sec in ini.sections("RandomPalette"):
        nm = ini.find_entry(sec, "Name")
        if nm and _strip_quotes(nm.value).lower() == target:
            return sec
    return None


def append_randompalette_good(editor: CifEditor, name: str, patch_color: str) -> None:
    if find_randompalette_entry(editor.ini, name) is not None:
        raise GraphicsError(f"RandomPalette '{name}' juz istnieje w randompalette.cif")
    editor.ini.append_section(
        "RandomPalette",
        [
            ("Name", f'"{name}"'),
            ("Patch", f'14 "{patch_color}" 10'),
            ("Patch", f'15 "{patch_color}" 10'),
        ],
        style="cif",
    )


def append_landscape_type(
    editor: CifEditor,
    lt_id: int,
    name: str,
    good_id: int,
    *,
    debugcolor: tuple[int, int, int] = (120, 120, 120),
) -> None:
    for sec in editor.ini.sections("landscapetype"):
        te = editor.ini.find_entry(sec, "type")
        if te and te.value.strip() == str(lt_id):
            raise GraphicsError(f"landscapetype {lt_id} juz istnieje w landscapetypes.cif")
    r, g, b = debugcolor
    editor.ini.append_section(
        "landscapetype",
        [
            ("type", str(lt_id)),
            ("name", f'"{name}"'),
            ("allowedonland", "1"),
            ("maximumValency", "6"),
            ("transition", f"3 {lt_id} 2 -1 {good_id}"),
            ("transition", f"4 {lt_id} 2 +1 0"),
            ("debugcolor", f"{r} {g} {b}"),
        ],
        style="cif",
    )


def append_landscape_pile(
    editor: CifEditor,
    template_editname: str,
    new_editname: str,
    lt_id: int,
    gfx_palette: str,
    *,
    bob_libs: tuple[str, str] | None = None,
    frames: list[tuple[int, int]] | None = None,
) -> None:
    """Klonuje stertę z szablonu.

    `bob_libs` = para (kolor, cien) sciezek Windows do `GfxBobLibs`;
    `frames` = lista (valency, indeks_klatki) do `GfxFrames`.
    """
    source_sec: Section | None = None
    for sec in editor.ini.sections("GfxLandscape"):
        en = editor.ini.find_entry(sec, "EditName")
        if not en:
            continue
        cur = _strip_quotes(en.value)
        if cur.lower() == new_editname.lower():
            raise GraphicsError(f"obiekt krajobrazu '{new_editname}' juz istnieje w landscapes.cif")
        if cur.lower() == template_editname.lower():
            source_sec = sec
    if source_sec is None:
        raise GraphicsError(f"brak szablonu sterty '{template_editname}' w landscapes.cif")

    entries: list[tuple[str, str]] = []
    frames_written = False
    for entry in editor.ini.entries(source_sec):
        if entry.key == "EditName":
            entries.append(("EditName", f'"{new_editname}"'))
        elif entry.key == "LogicType":
            entries.append(("LogicType", str(lt_id)))
        elif entry.key == "GfxPalette":
            entries.append(("GfxPalette", f'"{gfx_palette}"'))
        elif entry.key == "GfxBobLibs" and bob_libs is not None:
            entries.append(("GfxBobLibs", f'"{bob_libs[0]}" "{bob_libs[1]}"'))
        elif entry.key == "GfxFrames" and frames is not None:
            if not frames_written:
                for val, fidx in frames:
                    entries.append(("GfxFrames", f"{val} {fidx}"))
                frames_written = True
        elif entry.key == "GfxTransition":
            parts = entry.value.split(None, 1)
            code = parts[0] if parts else "3"
            entries.append(("GfxTransition", f'{code} "{new_editname}"'))
        else:
            entries.append((entry.key, entry.value))
    if frames is not None and not frames_written:
        for val, fidx in frames:
            entries.append(("GfxFrames", f"{val} {fidx}"))

    editor.ini.append_section("GfxLandscape", entries, style="cif")
