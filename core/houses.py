"""Kreator/klonowanie budynku w danych gry CNMX.

Buduje transakcje obiektow `Change` (bez dotykania dysku):
* `CN.PLMOD/types/houses.ini` — klon sekcji `[logichousetype]` (unikalne
  `logictype` i `debugname`, opcjonalne nadpisania pracownikow/produkcji/magazynu),
* `CN.PLMOD/stringstext/gameobjects/houses.ini` — para `stringn <id>` / `string`,
* `CN.PLMOD/budynki12/houses/houses.ini` — klon bloku `[GfxHouse]` pasujacego
  do `LogicType 0 <source_id>` (z unikalnym `EditName` i `LogicType 0 <id>`).

Bezpieczenstwo:
* `house_id` w zakresie `1..126` (`0x7F` = 127 jest wylacznie granica),
* klonowanie grafiki `[GfxHouse]` ograniczone domyslnie do budynkow 1-poziomowych
  (zeby nie tworzyc niespojnych wpisow `LogicType 1/2`),
* walidacja istnienia wskazanych zawodow (`jobtypes.ini`) i dobr (`goodtypes.ini`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .cif import CifEditor
from .goods import BOBS_DIR_REL, GOODTYPES_REL, ValidationError, _clean_quoted, _parse_int, _strip_quotes
from .graphics import (
    LANDSCAPES_PAL_DIR_REL,
    PALETTES_CIF_REL,
    GraphicsError,
    append_palette_cif_entry,
    find_palette_entry,
    recolor_pcx_bytes,
    resolve_pcx_path,
    sanitize_slug,
    validate_pcx_bytes,
)
from .inifile import IniError, IniFile, Section
from .safeio import Change, apply_changes
from .sprite import SpriteError, build_sprite_assets, palette_to_pcx

HOUSE_ID_MIN = 1
HOUSE_ID_MAX = 126  # 0x7E; 0x7F = 127 to wylacznie gorna granica

HOUSES_REL = Path("CN.PLMOD") / "types" / "houses.ini"
HOUSE_NAMES_REL = Path("CN.PLMOD") / "stringstext" / "gameobjects" / "houses.ini"
HOUSE_GFX_REL = Path("CN.PLMOD") / "budynki12" / "houses" / "houses.ini"
JOBTYPES_REL = Path("Data") / "logic" / "jobtypes.ini"


@dataclass
class CustomHouseGraphicSpec:
    """Opcjonalna zmiana palety/grafiki budynku.

    Tryby: "existing" (istniejaca paleta), "recolor" (barwienie .pcx),
    "upload" (wlasny .pcx), "sprite" (wlasny PNG -> nowa biblioteka .bmd
    + paleta z PNG; eksperymentalne, wymaga testu w grze).
    """

    mode: str = "existing"
    palette_names: list[str] | None = None  # dla mode="existing"
    palette_name: str = ""  # dla mode="recolor"/"upload"/"sprite"
    source_pcx: str = "haus01.pcx"
    hex_color: str = "#8b5e3c"
    strength: float = 0.75
    brightness: float = 1.0
    pcx_bytes: bytes | None = None
    sprite_pngs: list[bytes] | None = None  # tryb "sprite": 1 PNG budynku


@dataclass
class CreateHouseRequest:
    house_id: int
    source_id: int
    debugname: str
    display_name_sg: str
    display_name_pl: str = ""
    edit_name: str = ""
    logicmaintype: int | None = None
    workers: list[tuple[int, int]] | None = None  # (job_id, count)
    productions: list[int] | None = None  # lista good_id
    stocks: list[tuple[int, int, int]] | None = None  # (good_id, capacity, mode)
    replace_name: bool = False
    custom_graphic: CustomHouseGraphicSpec | None = None


@dataclass
class HousePlan:
    changes: list[Change]
    warnings: list[str] = field(default_factory=list)
    summary: dict = field(default_factory=dict)


def _house_sections_by_id(ini: IniFile) -> dict[int, list[Section]]:
    by_id: dict[int, list[Section]] = {}
    for sec in ini.sections("logichousetype"):
        entry = ini.find_entry(sec, "logictype")
        hid = _parse_int(entry.value if entry else None)
        if hid is not None:
            by_id.setdefault(hid, []).append(sec)
    return by_id


def _load_existing_ids(path: Path, section_name: str, id_key: str) -> set[int]:
    if not path.is_file():
        return set()
    ini = IniFile.from_path(path)
    out: set[int] = set()
    for sec in ini.sections(section_name):
        entry = ini.find_entry(sec, id_key)
        val = _parse_int(entry.value if entry else None)
        if val is not None:
            out.add(val)
    return out


def _find_stringn_pair(ini: IniFile, item_id: int) -> tuple[int | None, int | None]:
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


def _gfx_logic_types(ini: IniFile, sec: Section) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for entry in ini.find_entries(sec, "LogicType"):
        parts = entry.value.split()
        if len(parts) >= 2:
            slot = _parse_int(parts[0])
            hid = _parse_int(parts[1])
            if slot is not None and hid is not None:
                out.append((slot, hid))
    return out


def find_single_level_gfx_house_ids(game_dir: str | Path) -> set[int]:
    """Zwraca zbior ID budynkow majacych jednoznaczny 1-poziomowy `[GfxHouse]`."""
    path = Path(game_dir) / HOUSE_GFX_REL
    if not path.is_file():
        return set()
    ini = IniFile.from_path(path)
    out: set[int] = set()
    for sec in ini.sections("GfxHouse"):
        lts = _gfx_logic_types(ini, sec)
        if len(lts) == 1 and lts[0][0] == 0:
            out.add(lts[0][1])
    return out


def _build_house_entries(
    source_ini: IniFile,
    source_sec: Section,
    req: CreateHouseRequest,
    debugname: str,
) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    wrote_debug = False
    wrote_type = False
    wrote_main = False

    override_workers = req.workers is not None
    override_prod = req.productions is not None
    override_stocks = req.stocks is not None
    inserted_workers = False
    inserted_prod = False
    inserted_stocks = False

    for entry in source_ini.entries(source_sec):
        key = entry.key
        if key == "debugname":
            entries.append(("debugname", f'"{debugname}"'))
            wrote_debug = True
        elif key == "logictype":
            entries.append(("logictype", str(req.house_id)))
            wrote_type = True
        elif key == "logicmaintype":
            val = str(req.logicmaintype) if req.logicmaintype is not None else entry.value
            entries.append(("logicmaintype", val))
            wrote_main = True
        elif key == "logicworker" and override_workers:
            if not inserted_workers:
                for job_id, count in req.workers or []:
                    entries.append(("logicworker", f"{job_id} {count}"))
                inserted_workers = True
        elif key == "logicproduction" and override_prod:
            if not inserted_prod:
                for good_id in req.productions or []:
                    entries.append(("logicproduction", str(good_id)))
                inserted_prod = True
        elif key == "logicstock" and override_stocks:
            if not inserted_stocks:
                for good_id, capacity, mode in req.stocks or []:
                    entries.append(("logicstock", f"{good_id} {capacity} {mode}"))
                inserted_stocks = True
        else:
            entries.append((key, entry.value))

    if not wrote_debug:
        entries.insert(0, ("debugname", f'"{debugname}"'))
    if not wrote_type:
        entries.insert(1, ("logictype", str(req.house_id)))
    if req.logicmaintype is not None and not wrote_main:
        entries.append(("logicmaintype", str(req.logicmaintype)))
    if override_workers and not inserted_workers:
        for job_id, count in req.workers or []:
            entries.append(("logicworker", f"{job_id} {count}"))
    if override_prod and not inserted_prod:
        for good_id in req.productions or []:
            entries.append(("logicproduction", str(good_id)))
    if override_stocks and not inserted_stocks:
        for good_id, capacity, mode in req.stocks or []:
            entries.append(("logicstock", f"{good_id} {capacity} {mode}"))
    return entries


def _clone_gfx_lines(
    gfx_ini: IniFile,
    gfx_sec: Section,
    new_house_id: int,
    edit_name: str,
    palette_override: list[str] | None = None,
    bob_libs: tuple[str, str] | None = None,
) -> list[str]:
    out: list[str] = []
    replaced_name = False
    replaced_type = False
    replaced_pal = False
    replaced_libs = False
    replaced_bobid = False
    pal_line = (
        "GfxPalette " + " ".join(f'"{p}"' for p in palette_override)
        if palette_override
        else None
    )
    libs_line = f'GfxBobLibs "{bob_libs[0]}" "{bob_libs[1]}"' if bob_libs else None
    for i in range(gfx_sec.start, gfx_sec.end):
        txt = gfx_ini.line_text(i)
        stripped = txt.lstrip()
        if stripped.startswith("EditName ") or stripped.startswith("EditName\t"):
            out.append(f'EditName "{edit_name}"')
            replaced_name = True
        elif stripped.startswith("LogicType ") or stripped.startswith("LogicType\t"):
            out.append(f"LogicType 0 {new_house_id}")
            replaced_type = True
        elif pal_line and (
            stripped.startswith("GfxPalette ") or stripped.startswith("GfxPalette\t")
        ):
            out.append(pal_line)
            replaced_pal = True
        elif libs_line and (
            stripped.startswith("GfxBobLibs ") or stripped.startswith("GfxBobLibs\t")
        ):
            out.append(libs_line)
            replaced_libs = True
        elif bob_libs and (
            stripped.startswith("GfxBobId ") or stripped.startswith("GfxBobId\t")
        ):
            out.append("GfxBobId 0 0")
            replaced_bobid = True
        elif bob_libs and (
            stripped.startswith("GfxBobConstructionLayer ")
            or stripped.startswith("GfxBobConstructionLayer\t")
        ):
            parts = stripped.split()
            if len(parts) >= 7:
                # <klucz> <poziom> <slot> <klatka> <klatka2/-1> <od%> <do%>
                out.append(
                    f"GfxBobConstructionLayer {parts[1]} {parts[2]} 0 -1 {parts[5]} {parts[6]}"
                )
            # niepelne wpisy pomijamy
        elif bob_libs and (
            stripped.startswith("Gfxdoorbobid ") or stripped.startswith("Gfxdoorbobid\t")
        ):
            # animacja drzwi wskazywalaby klatki spoza nowej biblioteki — pomijamy
            continue
        else:
            out.append(txt)
    # Usun koncowe puste linie z klonowanego bloku (separator dodamy sami)
    while out and not out[-1].strip():
        out.pop()
    if not replaced_name:
        out.insert(1, f'EditName "{edit_name}"')
    if not replaced_type:
        out.insert(2, f"LogicType 0 {new_house_id}")
    if pal_line and not replaced_pal:
        out.append(pal_line)
    if libs_line and not replaced_libs:
        out.append(libs_line)
    if bob_libs and not replaced_bobid:
        out.append("GfxBobId 0 0")
    return out


def plan_create_house(
    game_dir: str | Path,
    req: CreateHouseRequest,
    *,
    cif2txt: Path | None = None,
) -> HousePlan:
    """Waliduje i planuje transakcje utworzenia nowego budynku (bez zapisu)."""
    game = Path(game_dir)
    errors: list[str] = []
    warnings: list[str] = []

    valid_house_id = isinstance(req.house_id, int) and not isinstance(req.house_id, bool)
    if not valid_house_id:
        errors.append("house_id musi byc liczba calkowita")
    elif not (HOUSE_ID_MIN <= req.house_id <= HOUSE_ID_MAX):
        errors.append(
            f"house_id={req.house_id} poza zakresem {HOUSE_ID_MIN}..{HOUSE_ID_MAX} "
            "(127 to wylacznie gorna granica)"
        )

    debugname = _clean_quoted(req.debugname, "debugname", errors)
    sg_name = _clean_quoted(req.display_name_sg, "display_name_sg", errors)
    pl_name = _clean_quoted(
        req.display_name_pl if req.display_name_pl else req.display_name_sg,
        "display_name_pl",
        errors,
    )
    edit_name = _clean_quoted(
        req.edit_name if req.edit_name else req.display_name_sg,
        "edit_name",
        errors,
    )

    houses_path = game / HOUSES_REL
    names_path = game / HOUSE_NAMES_REL
    gfx_path = game / HOUSE_GFX_REL
    for path, label in (
        (houses_path, "houses.ini"),
        (names_path, "stringstext/gameobjects/houses.ini"),
        (gfx_path, "budynki12/houses/houses.ini"),
    ):
        if not path.is_file():
            errors.append(f"brak pliku {label}: {path}")
    if errors:
        raise ValidationError(errors, warnings)

    try:
        houses_ini = IniFile.from_path(houses_path)
        names_ini = IniFile.from_path(names_path)
        gfx_ini = IniFile.from_path(gfx_path)
    except IniError as exc:
        raise ValidationError([f"blad odczytu plikow budynku: {exc}"], warnings) from exc

    by_id = _house_sections_by_id(houses_ini)
    if req.house_id in by_id:
        errors.append(f"house_id={req.house_id} jest juz zajete w houses.ini")

    source_secs = by_id.get(req.source_id, [])
    if not source_secs:
        errors.append(f"brak wzorca source_id={req.source_id} w houses.ini")
    elif len(source_secs) > 1:
        errors.append(f"source_id={req.source_id} ma duplikat w houses.ini")

    # Unikalnosc debugname (wazne dla skryptow map `sethouse`)
    if debugname:
        for sec in houses_ini.sections("logichousetype"):
            dn = houses_ini.find_entry(sec, "debugname")
            if dn and _strip_quotes(dn.value).lower() == debugname.lower():
                errors.append(f"debugname '{debugname}' jest juz uzywane w houses.ini")
                break

    # Nazwa w stringstext
    existing_sg_idx, existing_pl_idx = _find_stringn_pair(names_ini, req.house_id)
    if existing_sg_idx is not None and not req.replace_name:
        errors.append(
            f"stringn {req.house_id} juz istnieje w {names_path.name} "
            "(ustaw replace_name=True, aby nadpisac)"
        )

    # Blok graficzny [GfxHouse]
    gfx_matches: list[Section] = []
    for sec in gfx_ini.sections("GfxHouse"):
        en = gfx_ini.find_entry(sec, "EditName")
        if edit_name and en and _strip_quotes(en.value).lower() == edit_name.lower():
            errors.append(f"EditName '{edit_name}' jest juz uzywane w [GfxHouse]")
        lts = _gfx_logic_types(gfx_ini, sec)
        if any(hid == req.source_id for _, hid in lts):
            gfx_matches.append(sec)

    gfx_source: Section | None = None
    if not gfx_matches:
        errors.append(f"brak bloku [GfxHouse] dla LogicType 0 {req.source_id}")
    elif len(gfx_matches) > 1:
        errors.append(
            f"znaleziono {len(gfx_matches)} blokow [GfxHouse] dla source_id={req.source_id}"
        )
    else:
        lts = _gfx_logic_types(gfx_ini, gfx_matches[0])
        if len(lts) != 1 or lts[0][0] != 0:
            errors.append(
                f"budynek source_id={req.source_id} ma wielopoziomowy [GfxHouse] "
                f"(LogicType={lts}) — wybierz wzorzec 1-poziomowy (np. 57, 56, 33, 34, 16, 17, 9)"
            )
        else:
            gfx_source = gfx_matches[0]

    # Walidacja zawodow i dobr w opcjonalnych nadpisaniach
    if req.logicmaintype is not None and req.logicmaintype < 0:
        errors.append("logicmaintype nie moze byc ujemne")

    known_jobs = _load_existing_ids(game / JOBTYPES_REL, "jobtype", "type")
    if req.workers is not None:
        for item in req.workers:
            if len(item) != 2:
                errors.append(f"niepoprawny wpis workers: {item!r} (oczekiwano job_id, count)")
                continue
            job_id, count = item
            if known_jobs and job_id not in known_jobs:
                errors.append(f"logicworker wskazuje nieistniejacy zawod: {job_id}")
            if count <= 0:
                errors.append(f"logicworker count dla zawodu {job_id} musi byc > 0")

    known_goods = _load_existing_ids(game / GOODTYPES_REL, "goodtype", "type")
    if req.productions is not None:
        for good_id in req.productions:
            if known_goods and good_id not in known_goods:
                errors.append(f"logicproduction wskazuje nieistniejace dobro: {good_id}")

    if req.stocks is not None:
        for item in req.stocks:
            if len(item) != 3:
                errors.append(
                    f"niepoprawny wpis stocks: {item!r} (oczekiwano good_id, capacity, mode)"
                )
                continue
            good_id, capacity, mode = item
            if known_goods and good_id not in known_goods:
                errors.append(f"logicstock wskazuje nieistniejace dobro: {good_id}")
            if capacity < 0:
                errors.append(f"logicstock capacity dla dobra {good_id} nie moze byc ujemne")
            if mode not in (0, 1):
                errors.append(f"logicstock mode dla dobra {good_id} musi byc 0 albo 1")

    # Opcjonalna zmiana palety budynku
    cg = req.custom_graphic
    palette_override: list[str] | None = None
    cg_pcx_path: Path | None = None
    cg_pcx_bytes: bytes | None = None
    cg_pal_editor: CifEditor | None = None
    cg_pal_name = ""
    cg_bob_libs: tuple[str, str] | None = None
    cg_bmd_path: Path | None = None
    cg_shadow_path: Path | None = None
    cg_bmd_bytes: bytes | None = None
    cg_shadow_bytes: bytes | None = None
    cg_sprite_info: dict | None = None
    if cg is not None:
        if cg.mode == "existing":
            names = [p.strip() for p in (cg.palette_names or []) if p and p.strip()]
            if not names:
                errors.append("wybierz co najmniej jedna palete budynku")
            else:
                for nm in names:
                    _clean_quoted(nm, "custom_graphic.palette_names", errors)
                palette_override = names
        elif cg.mode in ("recolor", "upload", "sprite"):
            slug = sanitize_slug(cg.palette_name or debugname or f"house_{req.house_id}", f"house_{req.house_id}")
            if not slug.startswith("haus") and not slug.startswith("house"):
                slug = f"house_{slug}"
            cg_pal_name = slug
            cg_pcx_path = game / LANDSCAPES_PAL_DIR_REL / f"{cg_pal_name}.pcx"
            if cg_pcx_path.exists():
                errors.append(f"plik palety budynku juz istnieje: {cg_pcx_path.name}")
            try:
                if cg.mode == "upload":
                    if not cg.pcx_bytes:
                        errors.append("brak przeslanych bajtow pliku PCX dla budynku")
                    else:
                        cg_pcx_bytes = validate_pcx_bytes(cg.pcx_bytes)
                elif cg.mode == "sprite":
                    pngs = cg.sprite_pngs or []
                    if len(pngs) != 1:
                        errors.append("tryb sprite dla budynku wymaga dokladnie 1 obrazka PNG")
                        raise SpriteError("zla liczba PNG dla budynku")
                    template_pcx = resolve_pcx_path(game, "houses", cg.source_pcx).read_bytes()
                    assets = build_sprite_assets(pngs, template_pcx=template_pcx)
                    cg_pcx_bytes = palette_to_pcx(template_pcx, assets.palette)
                    base = cg_pal_name[6:] if cg_pal_name.startswith("house_") else cg_pal_name
                    base = base[4:] if base.startswith("haus") else base
                    base = base.strip("_") or f"house_{req.house_id}"
                    cg_bmd_path = game / BOBS_DIR_REL / f"ls_house_{base}.bmd"
                    cg_shadow_path = game / BOBS_DIR_REL / f"ls_house_{base}_s.bmd"
                    if cg_bmd_path.exists():
                        errors.append(f"biblioteka sprite'ow budynku juz istnieje: {cg_bmd_path.name}")
                    if cg_shadow_path.exists():
                        errors.append(f"biblioteka cieni budynku juz istnieje: {cg_shadow_path.name}")
                    cg_bmd_bytes = assets.bmd_bytes
                    cg_shadow_bytes = assets.shadow_bmd_bytes
                    cg_bob_libs = (
                        f"data\\engine2d\\bin\\bobs\\ls_house_{base}.bmd",
                        f"data\\engine2d\\bin\\bobs\\ls_house_{base}_s.bmd",
                    )
                    cg_sprite_info = {
                        "frame_count": assets.frame_count,
                        "bmd_file": f"ls_house_{base}.bmd",
                        "shadow_file": f"ls_house_{base}_s.bmd",
                    }
                    warnings.append(
                        "Tryb sprite budynku jest EKSPERYMENTALNY: warstwy budowy "
                        "(GfxBobConstructionLayer) wskazuja klatke 0, animacja drzwi "
                        "zostala usunieta — wymaga testu w grze."
                    )
                else:
                    src_pcx = resolve_pcx_path(game, "houses", cg.source_pcx)
                    cg_pcx_bytes = recolor_pcx_bytes(
                        src_pcx.read_bytes(),
                        cg.hex_color,
                        strength=cg.strength,
                        brightness=cg.brightness,
                    )
            except (GraphicsError, FileNotFoundError, SpriteError) as exc:
                errors.append(str(exc))
            pal_cif = game / PALETTES_CIF_REL
            if not pal_cif.is_file():
                errors.append(f"brak pliku: {pal_cif}")
            else:
                cg_pal_editor = CifEditor(game, pal_cif, cif2txt=cif2txt)
                if find_palette_entry(cg_pal_editor.ini, cg_pal_name) is not None:
                    errors.append(f"paleta '{cg_pal_name}' juz istnieje w palettes.cif")
            palette_override = [cg_pal_name]
        else:
            errors.append(f"nieznany tryb custom_graphic.mode: {cg.mode!r}")

    if errors:
        raise ValidationError(errors, warnings)

    assert source_secs and gfx_source is not None

    # --- Buduj zmiany ---
    changes: list[Change] = []

    # 1. CN.PLMOD/types/houses.ini
    entries = _build_house_entries(houses_ini, source_secs[0], req, debugname)
    if len(houses_ini) > 0 and houses_ini.line_text(len(houses_ini) - 1).strip():
        houses_ini.append_lines([""])
    houses_ini.append_section("logichousetype", entries, style="ini")
    changes.append(Change.from_ini(houses_ini, houses_path))

    # 2. CN.PLMOD/stringstext/gameobjects/houses.ini
    sg_line = f'stringn {req.house_id} "{sg_name}"'
    pl_line = f'string "{pl_name}"'
    if existing_sg_idx is not None:
        names_ini.set_line_text(existing_sg_idx, sg_line)
        if existing_pl_idx is not None:
            names_ini.set_line_text(existing_pl_idx, pl_line)
        else:
            names_ini.insert_lines(existing_sg_idx + 1, [pl_line])
    else:
        names_ini.append_lines([sg_line, pl_line])
    changes.append(Change.from_ini(names_ini, names_path))

    # 3. CN.PLMOD/budynki12/houses/houses.ini
    gfx_lines = _clone_gfx_lines(
        gfx_ini,
        gfx_source,
        req.house_id,
        edit_name,
        palette_override=palette_override,
        bob_libs=cg_bob_libs,
    )
    if len(gfx_ini) > 0 and gfx_ini.line_text(len(gfx_ini) - 1).strip():
        gfx_ini.append_lines([""])
    gfx_ini.append_lines(gfx_lines)
    changes.append(Change.from_ini(gfx_ini, gfx_path))

    # 4. Nowa paleta PCX + palettes.cif + biblioteki .bmd (opcjonalnie)
    if cg_bmd_path is not None and cg_bmd_bytes is not None:
        changes.append(Change.new_file(cg_bmd_path, cg_bmd_bytes))
        if cg_shadow_path is not None and cg_shadow_bytes:
            changes.append(Change.new_file(cg_shadow_path, cg_shadow_bytes))
    if cg_pcx_path is not None and cg_pcx_bytes is not None:
        rel_pcx = (LANDSCAPES_PAL_DIR_REL / cg_pcx_path.name).as_posix()
        changes.append(Change.new_file(cg_pcx_path, cg_pcx_bytes))
        if cg_pal_editor is not None:
            append_palette_cif_entry(cg_pal_editor, cg_pal_name, rel_pcx)
            changes.append(cg_pal_editor.make_change())

    warnings.append(
        "Pamietaj: aby gracze mogli budowac nowy budynek w grze, dopisz `allowhouse "
        f"{req.house_id}` (i `needforhouse`) w `CN.PLMOD\\tribetypes12\\tribetypes.ini`."
    )
    if (game / "EdytorByRemik" / "ejkfhsnkjehbhouses.ini").is_file():
        warnings.append(
            "Jesli uzywasz Remik's Editor, dopisz odpowiadajacy blok [GfxHouse] "
            "w `EdytorByRemik\\ejkfhsnkjehbhouses.ini`."
        )

    summary = {
        "house_id": req.house_id,
        "source_id": req.source_id,
        "debugname": debugname,
        "display_name_sg": sg_name,
        "display_name_pl": pl_name,
        "edit_name": edit_name,
        "palette_override": palette_override,
        "custom_palette_name": cg_pal_name or None,
        "sprite": cg_sprite_info,
        "files": [str(c.path.relative_to(game)) for c in changes],
    }
    return HousePlan(changes=changes, warnings=warnings, summary=summary)


def apply_create_house(
    game_dir: str | Path,
    req: CreateHouseRequest,
    *,
    backup_root: str | Path | None = None,
    dry_run: bool = True,
    cif2txt: Path | None = None,
) -> dict:
    """Planuje i opcjonalnie zapisuje transakcje utworzenia budynku."""
    game = Path(game_dir)
    plan = plan_create_house(game, req, cif2txt=cif2txt)
    result = apply_changes(
        plan.changes,
        backup_root=backup_root,
        base_dir=game,
        dry_run=dry_run,
    )
    result["warnings"] = plan.warnings
    result["summary"] = plan.summary
    return result
