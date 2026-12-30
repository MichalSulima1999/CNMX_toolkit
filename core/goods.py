"""Kreator nowego dobra w danych gry CNMX.

Buduje transakcje obiektow `Change` (bez dotykania dysku):
* `Data/logic/goodtypes.ini` — klon rekordu `[goodtype]` z wybranego wzorca,
* `Data/text/<lang>/strings/gameobjects/goods.ini` — para `stringn <id>` /
  `string` przed `<CULTURES_CIF_END>` z przeliczeniem naglowka CIF,
* `Data/engine2d/inis/goods/goodgraphics.cif` (opcjonalnie) — wpis
  `[goodgraphics]` (`logicgood <id>` + `graphicshumanrandompalette "..."`),
* `CN.PLMOD/types/cnmx_goods.ini` (opcjonalnie) — wpis `[modded_good]`,
* `CN.PLMOD/types/goodcategories.ini` (opcjonalnie) — wpis `<id> = <kat>` (1..6),
* `CN.PLMOD/types/landscape_good_map.ini` (opcjonalnie) — `<lt> = <id>`.

Walidacje chronia przed znanymi pulapkami silnika Cultures/CNMX:
* ID dobra musi miescic sie w `1..126` (`0x7F` = 127 to wylacznie granica),
* dobra `> 66` nie moga uzywac `landscapetype 1` ("void" -> blad planisty S2-1),
* brak klonowania niejednoznacznego rekordu (duplikaty `type` 27/49/59/60),
* limit `MAX_MODDED_GOODS = 32` w `cnmx_goods.ini`,
* zakaz kategorii `0` w `goodcategories.ini` (generowana automatycznie).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .cif import CifEditor, decode_cif_bytes
from .graphics import (
    GOODS_PAL_DIR_REL,
    LANDSCAPES_CIF_REL,
    PALETTES_CIF_REL,
    RANDOMPALETTE_CIF_REL,
    GraphicsError,
    append_landscape_pile,
    append_landscape_type,
    append_palette_cif_entry,
    append_randompalette_good,
    find_palette_entry,
    find_randompalette_entry,
    parse_hex_color,
    recolor_pcx_bytes,
    resolve_pcx_path,
    sanitize_slug,
    validate_pcx_bytes,
)
from .inifile import IniError, IniFile, Section
from .safeio import Change, apply_changes
from .sprite import (
    SpriteError,
    build_sprite_assets,
    palette_to_pcx,
)

GOOD_ID_MIN = 1
GOOD_ID_MAX = 126  # 0x7E; 0x7F = 127 jest wylacznie gorna granica
GOOD_ID_VANILLA_SAFE_MAX = 66
LANDSCAPE_TYPE_MAX = 126
MAX_MODDED_GOODS = 32  # cnmod_hook/src/main.cpp

GOODTYPES_REL = Path("Data") / "logic" / "goodtypes.ini"
GOODGRAPHICS_REL = Path("Data") / "engine2d" / "inis" / "goods" / "goodgraphics.cif"
BOBS_DIR_REL = Path("Data") / "engine2d" / "bin" / "bobs"
GOODCATEGORIES_REL = Path("CN.PLMOD") / "types" / "goodcategories.ini"
CNMX_GOODS_REL = Path("CN.PLMOD") / "types" / "cnmx_goods.ini"
LANDSCAPE_GOOD_MAP_REL = Path("CN.PLMOD") / "types" / "landscape_good_map.ini"
LANDSCAPETYPES_REL = Path("Data") / "logic" / "landscapetypes.cif"
RANDOMPALETTE_REL = Path("Data") / "engine2d" / "inis" / "humans" / "randompalette.cif"

_HARVEST_KEYS = {
    "isBioLandscapeFlag",
    "landscapeToHarvest",
    "landscapeToPickup",
    "landscapeToStore",
    "atomicForHarvesting",
    "atomicForCultivating",
    "atomicForPlanting",
}
_QUOTED_KEY_RE = re.compile(r'^\s*(\d+)\s*=\s*(\d+)\s*$')


class ValidationError(ValueError):
    """Blad walidacji parametrow kreatora."""

    def __init__(self, errors: list[str], warnings: list[str] | None = None):
        self.errors = list(errors)
        self.warnings = list(warnings or [])
        super().__init__("; ".join(self.errors))


@dataclass
class ModdedGoodRegistrySpec:
    """Opcjonalny wpis `[modded_good]` w `CN.PLMOD/types/cnmx_goods.ini`."""

    landscapetype: int | None = None
    job: int = 0
    house: int = 0
    carry_type: int = 0
    carry_source: int = 0
    icon_fallback: int = 3


@dataclass
class CustomGoodGraphicSpec:
    """Opcjonalna nowa grafika dobra: paleta `.pcx` (+ sterta i `landscapetype`).

    Tryby: "recolor" (barwienie bazowego .pcx), "upload" (wlasny .pcx),
    "sprite" (wlasne obrazki PNG klatek sterty 1..5 -> nowa biblioteka .bmd
    + paleta wykwantyzowana z PNG).
    """

    mode: str = "recolor"  # "recolor" | "upload" | "sprite"
    palette_name: str = ""  # np. "goods_resin"
    human_palette_name: str = ""  # np. "good_resin"
    carry_color: str = "colors grey"
    source_pcx: str = "goods_stone.pcx"
    hex_color: str = "#6b7280"
    strength: float = 0.85
    brightness: float = 1.0
    pcx_bytes: bytes | None = None
    sprite_pngs: list[bytes] | None = None  # tryb "sprite": 1..5 PNG (valency 1..5)
    create_landscape: bool = False
    pile_template: str = "stone pile 01"
    pile_editname: str = ""


@dataclass
class CreateGoodRequest:
    good_id: int
    source_id: int
    engine_name: str
    display_name_sg: str
    display_name_pl: str = ""
    palette: str = ""
    landscapetype: int | None = None
    is_input: int = 1
    is_house: int = 1
    is_map: int = 0
    production_input_goods: list[int] | None = None
    atomic_for_production: int | None = None
    clear_harvest_fields: bool = True
    category: int | None = None
    register_landscape_map: bool = False
    replace_name: bool = False
    registry: ModdedGoodRegistrySpec | None = None
    custom_graphic: CustomGoodGraphicSpec | None = None
    allow_duplicate_source: bool = False


@dataclass
class GoodPlan:
    changes: list[Change]
    warnings: list[str] = field(default_factory=list)
    summary: dict = field(default_factory=dict)


def _goods_names_rel(lang: str) -> Path:
    return Path("Data") / "text" / lang / "strings" / "gameobjects" / "goods.ini"


def _clean_quoted(text: str, field_name: str, errors: list[str], *, required: bool = True) -> str:
    value = str(text or "").strip()
    if not value:
        if required:
            errors.append(f"pole '{field_name}' nie moze byc puste")
        return ""
    if any(ch in value for ch in ('"', "\r", "\n")):
        errors.append(f"pole '{field_name}' nie moze zawierac cudzyslowu ani znakow nowej linii")
    if "\ufffd" in value:
        errors.append(f"pole '{field_name}' zawiera niedozwolony znak U+FFFD")
    try:
        value.encode("cp1250", errors="strict")
    except UnicodeEncodeError as exc:
        errors.append(f"pole '{field_name}' zawiera znak spoza CP1250: {exc}")
    return value


def _strip_quotes(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return value[1:-1]
    return value


def _parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _good_sections_by_id(ini: IniFile) -> tuple[dict[int, list[Section]], Counter]:
    by_id: dict[int, list[Section]] = {}
    counts: Counter = Counter()
    for sec in ini.sections("goodtype"):
        entry = ini.find_entry(sec, "type")
        gid = _parse_int(entry.value if entry else None)
        if gid is None:
            continue
        by_id.setdefault(gid, []).append(sec)
        counts[gid] += 1
    return by_id, counts


def _find_stringn_pair(ini: IniFile, item_id: int) -> tuple[int | None, int | None]:
    """Znajduje indeks linii `stringn <id> ...` oraz nastepnej `string ...`."""
    prefix = f"stringn {item_id} "
    exact = f"stringn {item_id}\t"
    for i in range(len(ini)):
        txt = ini.line_text(i).lstrip()
        if txt.startswith(prefix) or txt.startswith(exact):
            plural_idx: int | None = None
            if i + 1 < len(ini):
                nxt = ini.line_text(i + 1).lstrip()
                if nxt.startswith("string ") or nxt.startswith("string\t"):
                    plural_idx = i + 1
            return i, plural_idx
    return None, None


def _read_eq_map(ini: IniFile) -> dict[int, int]:
    out: dict[int, int] = {}
    for i in range(len(ini)):
        txt = ini.line_text(i).strip()
        if not txt or txt.startswith((";", "//", "[")):
            continue
        m = _QUOTED_KEY_RE.match(txt)
        if m:
            out[int(m.group(1))] = int(m.group(2))
    return out


def list_good_palettes(
    game_dir: Path,
    *,
    cif2txt: Path | None = None,
) -> list[str]:
    """Zwraca liste nazw palet `good_*` z `randompalette.cif`."""
    path = game_dir / RANDOMPALETTE_REL
    if not path.is_file():
        return []
    text = decode_cif_bytes(game_dir, path, cif2txt=cif2txt).decode("cp1250", errors="replace")
    ini = IniFile.from_bytes(text.encode("cp1250", errors="replace"))
    seen: set[str] = set()
    out: list[str] = []
    for i in range(len(ini)):
        txt = ini.line_text(i).strip()
        if txt.startswith("%02%"):
            txt = txt[4:].strip()
        if txt.startswith("Name "):
            name = _strip_quotes(txt[5:])
            if name.lower().startswith("good_") and name not in seen:
                seen.add(name)
                out.append(name)
    return out


def list_landscape_types(
    game_dir: Path,
    *,
    cif2txt: Path | None = None,
) -> dict[int, str]:
    """Zwraca mape `type -> name` z `landscapetypes.cif`."""
    path = game_dir / LANDSCAPETYPES_REL
    if not path.is_file():
        return {}
    text = decode_cif_bytes(game_dir, path, cif2txt=cif2txt).decode("cp1250", errors="replace")
    ini = IniFile.from_bytes(text.encode("cp1250", errors="replace"))
    out: dict[int, str] = {}
    for sec in ini.sections("landscapetype"):
        te = ini.find_entry(sec, "type")
        ne = ini.find_entry(sec, "name")
        lt = _parse_int(te.value if te else None)
        if lt is not None:
            out[lt] = _strip_quotes(ne.value) if ne else ""
    return out


def list_modded_goods_registry(game_dir: Path) -> list[dict]:
    """Odczytuje wpisy `[modded_good]` z `CN.PLMOD/types/cnmx_goods.ini`."""
    path = game_dir / CNMX_GOODS_REL
    if not path.is_file():
        return []
    ini = IniFile.from_path(path)
    out: list[dict] = []
    for sec in ini.sections("modded_good"):
        row: dict[str, int] = {}
        for entry in ini.entries(sec):
            val = _parse_int(entry.value)
            if val is not None:
                row[entry.key] = val
        if "good" in row:
            out.append(row)
    return out


def _build_goodtype_entries(
    source_ini: IniFile,
    source_sec: Section,
    req: CreateGoodRequest,
    effective_lt: int,
) -> list[tuple[str, str]]:
    """Buduje wpisy nowego `[goodtype]` na podstawie wzorca."""
    entries: list[tuple[str, str]] = []
    written_keys: set[str] = set()

    has_input_goods = req.production_input_goods is not None
    input_goods_val = " ".join(str(x) for x in (req.production_input_goods or []))

    for entry in source_ini.entries(source_sec):
        key = entry.key
        if key == "name":
            entries.append(("name", f'"{req.engine_name}"'))
            written_keys.add(key)
        elif key == "type":
            entries.append(("type", str(req.good_id)))
            written_keys.add(key)
        elif key == "landscapetype":
            entries.append(("landscapetype", str(effective_lt)))
            written_keys.add(key)
        elif key == "isInputGoodFlag":
            entries.append(("isInputGoodFlag", str(int(bool(req.is_input)))))
            written_keys.add(key)
        elif key == "isProducedInHouseFlag":
            entries.append(("isProducedInHouseFlag", str(int(bool(req.is_house)))))
            written_keys.add(key)
        elif key == "isProducedOnMapFlag":
            entries.append(("isProducedOnMapFlag", str(int(bool(req.is_map)))))
            written_keys.add(key)
        elif key in _HARVEST_KEYS:
            if req.clear_harvest_fields and not req.is_map:
                continue
            entries.append((key, entry.value))
            written_keys.add(key)
        elif key == "productionInputGoods":
            if has_input_goods:
                if input_goods_val:
                    entries.append(("productionInputGoods", input_goods_val))
                written_keys.add(key)
            else:
                entries.append((key, entry.value))
                written_keys.add(key)
        elif key == "atomicForProduction":
            if req.atomic_for_production is not None:
                entries.append(("atomicForProduction", str(req.atomic_for_production)))
            else:
                entries.append((key, entry.value))
            written_keys.add(key)
        else:
            entries.append((key, entry.value))
            written_keys.add(key)

    # Dopisz brakujace obowiazkowe pola, jesli wzorzec ich nie mial.
    if "name" not in written_keys:
        entries.insert(0, ("name", f'"{req.engine_name}"'))
    if "type" not in written_keys:
        entries.append(("type", str(req.good_id)))
    if "landscapetype" not in written_keys:
        entries.append(("landscapetype", str(effective_lt)))
    if "isInputGoodFlag" not in written_keys:
        entries.append(("isInputGoodFlag", str(int(bool(req.is_input)))))
    if "isProducedInHouseFlag" not in written_keys:
        entries.append(("isProducedInHouseFlag", str(int(bool(req.is_house)))))
    if "isProducedOnMapFlag" not in written_keys:
        entries.append(("isProducedOnMapFlag", str(int(bool(req.is_map)))))
    if has_input_goods and "productionInputGoods" not in written_keys and input_goods_val:
        entries.append(("productionInputGoods", input_goods_val))
    if req.atomic_for_production is not None and "atomicForProduction" not in written_keys:
        entries.append(("atomicForProduction", str(req.atomic_for_production)))
    return entries


def plan_create_good(
    game_dir: str | Path,
    req: CreateGoodRequest,
    *,
    lang: str = "pol",
    cif2txt: Path | None = None,
) -> GoodPlan:
    """Waliduje i planuje transakcje utworzenia nowego dobra (bez zapisu)."""
    game = Path(game_dir)
    errors: list[str] = []
    warnings: list[str] = []

    valid_good_id = isinstance(req.good_id, int) and not isinstance(req.good_id, bool)
    if not valid_good_id:
        errors.append("good_id musi byc liczba calkowita")
    elif not (GOOD_ID_MIN <= req.good_id <= GOOD_ID_MAX):
        errors.append(
            f"good_id={req.good_id} poza zakresem {GOOD_ID_MIN}..{GOOD_ID_MAX} "
            "(0 nieprawidlowe, 127 to wylacznie gorna granica)"
        )
    elif req.good_id > GOOD_ID_VANILLA_SAFE_MAX:
        warnings.append(
            f"Dobro {req.good_id} > 66 wymaga aktywnych warstw Phase 2 "
            "(S1/S2-1/S2-2/S2-3/S4a oraz S3-B1 do transportu w grze)."
        )

    engine_name = _clean_quoted(req.engine_name, "engine_name", errors)
    sg_name = _clean_quoted(req.display_name_sg, "display_name_sg", errors)
    pl_raw = req.display_name_pl if req.display_name_pl else req.display_name_sg
    pl_name = _clean_quoted(pl_raw, "display_name_pl", errors)
    palette = _clean_quoted(req.palette, "palette", errors, required=False)

    # Opcjonalna nowa grafika/paleta dobra (.pcx + palettes.cif + randompalette.cif)
    cg = req.custom_graphic
    cg_slug = sanitize_slug(engine_name, f"good_{req.good_id}")
    cg_pal_name = ""
    cg_human_name = ""
    cg_pcx_path: Path | None = None
    cg_pcx_bytes: bytes | None = None
    cg_pal_editor: CifEditor | None = None
    cg_rp_editor: CifEditor | None = None
    cg_lt_editor: CifEditor | None = None
    cg_ls_editor: CifEditor | None = None
    cg_pile_editname = ""
    cg_debug_rgb = (120, 120, 120)
    cg_bmd_path: Path | None = None
    cg_shadow_path: Path | None = None
    cg_bmd_bytes: bytes | None = None
    cg_shadow_bytes: bytes | None = None
    cg_bob_libs: tuple[str, str] | None = None
    cg_frames_map: list[tuple[int, int]] | None = None
    cg_sprite_info: dict | None = None
    if cg is not None:
        cg_pal_name = sanitize_slug(cg.palette_name or f"goods_{cg_slug}", f"goods_{cg_slug}")
        cg_human_name = cg.human_palette_name.strip() or f"good_{cg_slug}"
        _clean_quoted(cg_human_name, "custom_graphic.human_palette_name", errors)
        _clean_quoted(cg.carry_color, "custom_graphic.carry_color", errors)
        cg_pcx_path = game / GOODS_PAL_DIR_REL / f"{cg_pal_name}.pcx"
        if cg_pcx_path.exists():
            errors.append(f"plik palety juz istnieje: {cg_pcx_path.name}")
        try:
            if cg.mode == "upload":
                if not cg.pcx_bytes:
                    errors.append("brak przeslanych bajtow pliku PCX dla dobra")
                else:
                    cg_pcx_bytes = validate_pcx_bytes(cg.pcx_bytes)
            elif cg.mode == "recolor":
                src_pcx = resolve_pcx_path(game, "goods", cg.source_pcx)
                cg_debug_rgb = parse_hex_color(cg.hex_color)
                cg_pcx_bytes = recolor_pcx_bytes(
                    src_pcx.read_bytes(),
                    cg.hex_color,
                    strength=cg.strength,
                    brightness=cg.brightness,
                )
            elif cg.mode == "sprite":
                pngs = cg.sprite_pngs or []
                if not (1 <= len(pngs) <= 5):
                    errors.append("tryb sprite wymaga od 1 do 5 obrazkow PNG (sterty 1..5)")
                    raise SpriteError("brak/zla liczba klatek PNG")
                if not cg.create_landscape:
                    errors.append(
                        "tryb sprite wymaga utworzenia sterty (create_landscape) — "
                        "inaczej nowa biblioteka .bmd nie zostanie podpieta"
                    )
                template_pcx = resolve_pcx_path(game, "goods", cg.source_pcx).read_bytes()
                assets = build_sprite_assets(pngs, template_pcx=template_pcx)
                cg_pcx_bytes = palette_to_pcx(template_pcx, assets.palette)
                bobs_dir = game / BOBS_DIR_REL
                cg_bmd_path = bobs_dir / f"ls_goods_{cg_slug}.bmd"
                cg_shadow_path = bobs_dir / f"ls_goods_{cg_slug}_s.bmd"
                if cg_bmd_path.exists():
                    errors.append(f"biblioteka sprite'ow juz istnieje: {cg_bmd_path.name}")
                if cg_shadow_path.exists():
                    errors.append(f"biblioteka cieni juz istnieje: {cg_shadow_path.name}")
                cg_bmd_bytes = assets.bmd_bytes
                cg_shadow_bytes = assets.shadow_bmd_bytes
                cg_bob_libs = (
                    f"data\\engine2d\\bin\\bobs\\ls_goods_{cg_slug}.bmd",
                    f"data\\engine2d\\bin\\bobs\\ls_goods_{cg_slug}_s.bmd",
                )
                cg_frames_map = [
                    (val, min(val - 1, assets.frame_count - 1)) for val in range(1, 6)
                ]
                cg_sprite_info = {
                    "frame_count": assets.frame_count,
                    "palette_colors": sum(
                        1 for c in assets.palette[1:] if c != (0, 0, 0)
                    ),
                    "bmd_file": f"ls_goods_{cg_slug}.bmd",
                    "shadow_file": f"ls_goods_{cg_slug}_s.bmd",
                }
            else:
                errors.append(f"nieznany tryb custom_graphic.mode: {cg.mode!r}")
        except (GraphicsError, FileNotFoundError, SpriteError) as exc:
            errors.append(str(exc))
        palette = cg_human_name

        pal_cif = game / PALETTES_CIF_REL
        rp_cif = game / RANDOMPALETTE_CIF_REL
        if not pal_cif.is_file():
            errors.append(f"brak pliku: {pal_cif}")
        else:
            cg_pal_editor = CifEditor(game, pal_cif, cif2txt=cif2txt)
            if find_palette_entry(cg_pal_editor.ini, cg_pal_name) is not None:
                errors.append(f"paleta '{cg_pal_name}' juz istnieje w palettes.cif")
        if not rp_cif.is_file():
            errors.append(f"brak pliku: {rp_cif}")
        else:
            cg_rp_editor = CifEditor(game, rp_cif, cif2txt=cif2txt)
            if find_randompalette_entry(cg_rp_editor.ini, cg_human_name) is not None:
                errors.append(f"RandomPalette '{cg_human_name}' juz istnieje w randompalette.cif")

    # Wczytaj goodtypes.ini
    goodtypes_path = game / GOODTYPES_REL
    if not goodtypes_path.is_file():
        errors.append(f"brak pliku: {goodtypes_path}")
        raise ValidationError(errors, warnings)
    try:
        goodtypes_ini = IniFile.from_path(goodtypes_path)
    except IniError as exc:
        raise ValidationError([f"blad odczytu goodtypes.ini: {exc}"], warnings) from exc

    by_id, counts = _good_sections_by_id(goodtypes_ini)
    if valid_good_id and req.good_id in by_id:
        errors.append(f"good_id={req.good_id} jest juz zajete w goodtypes.ini")

    source_secs = by_id.get(req.source_id, [])
    if not source_secs:
        errors.append(f"brak wzorca source_id={req.source_id} w goodtypes.ini")
    elif len(source_secs) > 1 and not req.allow_duplicate_source:
        errors.append(
            f"source_id={req.source_id} ma duplikat w goodtypes.ini (x{counts[req.source_id]}) "
            "— wybierz jednoznaczny wzorzec"
        )

    if req.production_input_goods is not None:
        for inp in req.production_input_goods:
            if not isinstance(inp, int) or inp not in by_id:
                errors.append(f"productionInputGoods zawiera nieistniejace dobro: {inp}")

    if req.atomic_for_production is not None and req.atomic_for_production < 0:
        errors.append("atomic_for_production nie moze byc ujemne")

    # landscapetype
    effective_lt = 1 if req.landscapetype is None else req.landscapetype
    if not (1 <= effective_lt <= LANDSCAPE_TYPE_MAX):
        errors.append(f"landscapetype={effective_lt} poza zakresem 1..{LANDSCAPE_TYPE_MAX}")
    elif valid_good_id and req.good_id > GOOD_ID_VANILLA_SAFE_MAX and effective_lt == 1:
        errors.append(
            f"dla dobra {req.good_id} (>66) landscapetype=1 ('void') jest zabronione "
            "— powoduje petle planisty (S2-1); podaj unikalny typ >= 2"
        )
    if effective_lt >= 2:
        lt_map = list_landscape_types(game, cif2txt=cif2txt)
        if cg is not None and cg.create_landscape:
            lt_cif = game / LANDSCAPETYPES_REL
            ls_cif = game / LANDSCAPES_CIF_REL
            cg_pile_editname = (cg.pile_editname or f"{cg_slug} pile 01").strip()
            _clean_quoted(cg_pile_editname, "custom_graphic.pile_editname", errors)
            if effective_lt in lt_map:
                errors.append(
                    f"landscapetype={effective_lt} juz istnieje w landscapetypes.cif "
                    f"('{lt_map[effective_lt]}') — wybierz wolny typ"
                )
            elif not lt_cif.is_file() or not ls_cif.is_file():
                errors.append("brak landscapetypes.cif lub landscapes.cif do utworzenia sterty")
            else:
                cg_lt_editor = CifEditor(game, lt_cif, cif2txt=cif2txt)
                cg_ls_editor = CifEditor(game, ls_cif, cif2txt=cif2txt)
                try:
                    append_landscape_type(
                        cg_lt_editor,
                        effective_lt,
                        engine_name or f"good_{req.good_id}",
                        req.good_id,
                        debugcolor=cg_debug_rgb,
                    )
                    append_landscape_pile(
                        cg_ls_editor,
                        cg.pile_template,
                        cg_pile_editname,
                        effective_lt,
                        cg_pal_name,
                        bob_libs=cg_bob_libs,
                        frames=cg_frames_map,
                    )
                except GraphicsError as exc:
                    errors.append(str(exc))
        elif lt_map and effective_lt not in lt_map:
            warnings.append(
                f"landscapetype={effective_lt} nie istnieje jeszcze w landscapetypes.cif "
                "— dodaj go przed uzyciem w grze."
            )
    elif cg is not None and cg.create_landscape:
        errors.append("utworzenie sterty wymaga landscapetype >= 2")

    if req.category is not None:
        if req.category == 0:
            errors.append(
                "kategoria 0 w goodcategories.ini jest zabroniona (zakladka 0 jest automatyczna)"
            )
        elif not (1 <= req.category <= 6):
            errors.append(f"category={req.category} poza zakresem 1..6")

    if not valid_good_id:
        raise ValidationError(errors, warnings)

    # Sprawdz goods.ini (nazwy)
    goods_names_path = game / _goods_names_rel(lang)
    goods_names_ini: IniFile | None = None
    existing_sg_idx: int | None = None
    existing_pl_idx: int | None = None
    if not goods_names_path.is_file():
        errors.append(f"brak pliku nazw dobr: {goods_names_path}")
    else:
        try:
            goods_names_ini = IniFile.from_path(goods_names_path)
            existing_sg_idx, existing_pl_idx = _find_stringn_pair(goods_names_ini, req.good_id)
            if existing_sg_idx is not None and not req.replace_name:
                errors.append(
                    f"stringn {req.good_id} juz istnieje w {goods_names_path.name} "
                    "(ustaw replace_name=True, aby nadpisac)"
                )
        except IniError as exc:
            errors.append(f"blad odczytu {goods_names_path.name}: {exc}")

    # Sprawdz goodgraphics.cif
    gg_editor: CifEditor | None = None
    if palette:
        gg_path = game / GOODGRAPHICS_REL
        if not gg_path.is_file():
            errors.append(f"brak pliku grafiki dobr: {gg_path}")
        else:
            if cg is None:
                known_palettes = list_good_palettes(game, cif2txt=cif2txt)
                if known_palettes and palette not in known_palettes:
                    warnings.append(
                        f"paleta '{palette}' nie zostala znaleziona w randompalette.cif (good_*)"
                    )
            gg_editor = CifEditor(game, gg_path, cif2txt=cif2txt)
            for sec in gg_editor.ini.sections("goodgraphics"):
                lg = gg_editor.ini.find_entry(sec, "logicgood")
                if lg and _parse_int(lg.value) == req.good_id:
                    errors.append(
                        f"goodgraphics.cif zawiera juz wpis [goodgraphics] dla logicgood {req.good_id}"
                    )
                    break
    else:
        warnings.append(
            "Brak palety w goodgraphics.cif — dobro nie bedzie mialo wlasnej grafiki noszenia/ikony."
        )

    # Sprawdz cnmx_goods.ini
    cnmx_ini: IniFile | None = None
    cnmx_path = game / CNMX_GOODS_REL
    if req.registry is not None:
        reg = req.registry
        reg_lt = effective_lt if reg.landscapetype is None else reg.landscapetype
        if not (0 <= reg_lt <= LANDSCAPE_TYPE_MAX):
            errors.append(f"registry.landscapetype={reg_lt} poza zakresem 0..{LANDSCAPE_TYPE_MAX}")
        if reg.job < 0 or reg.house < 0:
            errors.append("registry.job i registry.house nie moga byc ujemne")
        if (reg.carry_type == 0) != (reg.carry_source == 0):
            errors.append(
                "registry.carry_type i registry.carry_source musza byc oba 0 albo oba > 0"
            )
        if not (0 <= reg.carry_type <= LANDSCAPE_TYPE_MAX) or not (
            0 <= reg.carry_source <= LANDSCAPE_TYPE_MAX
        ):
            errors.append("registry.carry_type/carry_source poza zakresem 0..126")
        if reg.icon_fallback < 0:
            errors.append("registry.icon_fallback nie moze byc ujemny")
        if not cnmx_path.is_file():
            errors.append(f"brak pliku rejestru: {cnmx_path}")
        else:
            cnmx_ini = IniFile.from_path(cnmx_path)
            existing_reg = list_modded_goods_registry(game)
            if any(row.get("good") == req.good_id for row in existing_reg):
                errors.append(
                    f"good={req.good_id} jest juz zarejestrowane w cnmx_goods.ini"
                )
            if len(existing_reg) >= MAX_MODDED_GOODS:
                errors.append(
                    f"cnmx_goods.ini osiagnal limit {MAX_MODDED_GOODS} wpisow (MAX_MODDED_GOODS)"
                )

    # Sprawdz goodcategories.ini
    cat_ini: IniFile | None = None
    cat_path = game / GOODCATEGORIES_REL
    if req.category is not None:
        if not cat_path.is_file():
            errors.append(f"brak pliku kategorii: {cat_path}")
        else:
            cat_ini = IniFile.from_path(cat_path)
            cat_map = _read_eq_map(cat_ini)
            if req.good_id in cat_map:
                errors.append(
                    f"good {req.good_id} ma juz wpis w goodcategories.ini ({cat_map[req.good_id]})"
                )

    # Sprawdz landscape_good_map.ini
    lgm_ini: IniFile | None = None
    lgm_path = game / LANDSCAPE_GOOD_MAP_REL
    if req.register_landscape_map:
        if effective_lt < 2:
            errors.append(
                "register_landscape_map wymaga landscapetype >= 2 (nie mozna mapowac typu 1 'void')"
            )
        elif not lgm_path.is_file():
            errors.append(f"brak pliku mapowania krajobrazu: {lgm_path}")
        else:
            lgm_ini = IniFile.from_path(lgm_path)
            lgm_map = _read_eq_map(lgm_ini)
            if effective_lt in lgm_map and lgm_map[effective_lt] != req.good_id:
                errors.append(
                    f"landscapetype {effective_lt} jest juz zmapowane na dobro "
                    f"{lgm_map[effective_lt]} w landscape_good_map.ini"
                )
            elif effective_lt in lgm_map:
                lgm_ini = None  # juz identyczne

    if errors:
        raise ValidationError(errors, warnings)

    # --- Buduj zmiany ---
    assert source_secs
    assert goods_names_ini is not None

    normalized_req = CreateGoodRequest(
        good_id=req.good_id,
        source_id=req.source_id,
        engine_name=engine_name,
        display_name_sg=sg_name,
        display_name_pl=pl_name,
        palette=palette,
        landscapetype=effective_lt,
        is_input=req.is_input,
        is_house=req.is_house,
        is_map=req.is_map,
        production_input_goods=req.production_input_goods,
        atomic_for_production=req.atomic_for_production,
        clear_harvest_fields=req.clear_harvest_fields,
        category=req.category,
        register_landscape_map=req.register_landscape_map,
        replace_name=req.replace_name,
        registry=req.registry,
        allow_duplicate_source=req.allow_duplicate_source,
    )

    changes: list[Change] = []

    # 1. goodtypes.ini
    new_entries = _build_goodtype_entries(goodtypes_ini, source_secs[0], normalized_req, effective_lt)
    goodtypes_ini.append_section("goodtype", new_entries, style="ini")
    changes.append(Change.from_ini(goodtypes_ini, goodtypes_path))

    # 2. goods.ini (tekst CIF z przeliczeniem naglowka)
    sg_line = f'stringn {req.good_id} "{sg_name}"'
    pl_line = f'string "{pl_name}"'
    if existing_sg_idx is not None:
        goods_names_ini.set_line_text(existing_sg_idx, sg_line)
        if existing_pl_idx is not None:
            goods_names_ini.set_line_text(existing_pl_idx, pl_line)
        else:
            goods_names_ini.insert_lines(existing_sg_idx + 1, [pl_line])
    else:
        goods_names_ini.insert_lines(goods_names_ini.content_end_index(), [sg_line, pl_line])
    goods_names_ini.update_cif_header_count()
    changes.append(Change.from_ini(goods_names_ini, goods_names_path))

    # 3. goodgraphics.cif (opcjonalnie)
    if gg_editor is not None and palette:
        gg_editor.ini.append_section(
            "goodgraphics",
            [
                ("logicgood", str(req.good_id)),
                ("graphicshumanrandompalette", f'"{palette}"'),
            ],
            style="cif",
        )
        changes.append(gg_editor.make_change())

    # 4. cnmx_goods.ini (opcjonalnie)
    if cnmx_ini is not None and req.registry is not None:
        reg = req.registry
        reg_lt = effective_lt if reg.landscapetype is None else reg.landscapetype
        cnmx_ini.append_section(
            "modded_good",
            [
                ("good", str(req.good_id)),
                ("landscapetype", str(reg_lt)),
                ("job", str(reg.job)),
                ("house", str(reg.house)),
                ("carry_type", str(reg.carry_type)),
                ("carry_source", str(reg.carry_source)),
                ("icon_fallback", str(reg.icon_fallback)),
            ],
            style="ini",
        )
        changes.append(Change.from_ini(cnmx_ini, cnmx_path))

    # 5. goodcategories.ini (opcjonalnie)
    if cat_ini is not None and req.category is not None:
        cat_ini.append_lines([f"{req.good_id} = {req.category}"])
        changes.append(Change.from_ini(cat_ini, cat_path))

    # 6. landscape_good_map.ini (opcjonalnie)
    if lgm_ini is not None:
        # Wstaw zaraz za ostatnia linia mapowania `<n> = <m>` (przed komentarzem stopki).
        last_map_idx = -1
        for i in range(len(lgm_ini)):
            if _QUOTED_KEY_RE.match(lgm_ini.line_text(i).strip()):
                last_map_idx = i
        insert_at = last_map_idx + 1 if last_map_idx >= 0 else lgm_ini.content_end_index()
        lgm_ini.insert_lines(insert_at, [f"{effective_lt} = {req.good_id}"])
        changes.append(Change.from_ini(lgm_ini, lgm_path))

    # 7. Nowa paleta PCX + palettes.cif + randompalette.cif + sterta (opcjonalnie)
    if cg is not None and cg_pcx_path is not None and cg_pcx_bytes is not None:
        if cg_bmd_path is not None and cg_bmd_bytes is not None:
            changes.append(Change.new_file(cg_bmd_path, cg_bmd_bytes))
        if cg_shadow_path is not None and cg_shadow_bytes:
            changes.append(Change.new_file(cg_shadow_path, cg_shadow_bytes))
        rel_pcx = (GOODS_PAL_DIR_REL / cg_pcx_path.name).as_posix()
        changes.append(Change.new_file(cg_pcx_path, cg_pcx_bytes))
        if cg_pal_editor is not None:
            append_palette_cif_entry(cg_pal_editor, cg_pal_name, rel_pcx)
            changes.append(cg_pal_editor.make_change())
        if cg_rp_editor is not None:
            append_randompalette_good(cg_rp_editor, cg_human_name, cg.carry_color.strip())
            changes.append(cg_rp_editor.make_change())
        if cg_lt_editor is not None:
            changes.append(cg_lt_editor.make_change())
        if cg_ls_editor is not None:
            changes.append(cg_ls_editor.make_change())

    summary = {
        "good_id": req.good_id,
        "source_id": req.source_id,
        "engine_name": engine_name,
        "display_name_sg": sg_name,
        "display_name_pl": pl_name,
        "landscapetype": effective_lt,
        "palette": palette or None,
        "custom_palette_name": cg_pal_name or None,
        "pile_editname": cg_pile_editname or None,
        "sprite": cg_sprite_info,
        "category": req.category,
        "registered_in_cnmx": cnmx_ini is not None,
        "files": [str(c.path.relative_to(game)) for c in changes],
    }
    return GoodPlan(changes=changes, warnings=warnings, summary=summary)


def apply_create_good(
    game_dir: str | Path,
    req: CreateGoodRequest,
    *,
    lang: str = "pol",
    backup_root: str | Path | None = None,
    dry_run: bool = True,
    cif2txt: Path | None = None,
) -> dict:
    """Planuje i opcjonalnie zapisuje transakcje utworzenia dobra."""
    game = Path(game_dir)
    plan = plan_create_good(game, req, lang=lang, cif2txt=cif2txt)
    result = apply_changes(
        plan.changes,
        backup_root=backup_root,
        base_dir=game,
        dry_run=dry_run,
    )
    result["warnings"] = plan.warnings
    result["summary"] = plan.summary
    return result
