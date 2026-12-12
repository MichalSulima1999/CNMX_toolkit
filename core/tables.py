"""Definicje tabel gry i ich odczyt (INI ma priorytet przed CIF — tak jak w exe)."""

from __future__ import annotations

from pathlib import Path

from .store import decode_cif, parse_text, read_text

# Kolejnosc sciezek = priorytet loadera gry (ini > cif).
TABLES: dict[str, dict] = {
    "goods": dict(
        label="Dobra",
        sections=["goodtype"],
        id_key="type",
        paths=["Data\\logic\\goodtypes.ini", "Data\\logic\\goodtypes.cif"],
        maxdef="GOOD_TYPE_MAXIMUM",
        names=("goods",),
    ),
    "houses": dict(
        label="Budynki",
        sections=["logichousetype"],
        id_key="logictype",
        paths=["CN.PLMOD\\types\\houses.ini", "Data\\logic\\housetypes.cif"],
        maxdef="HOUSE_TYPE_MAXIMUM",
        names=("houses",),
    ),
    "jobs": dict(
        label="Zawody",
        sections=["jobtype"],
        id_key="type",
        paths=["Data\\logic\\jobtypes.ini", "Data\\logic\\jobtypes.cif"],
        maxdef="JOB_TYPE_MAXIMUM",
        names=("jobs",),
    ),
    "vehicles": dict(
        label="Pojazdy",
        sections=["vehicletype"],
        id_key="type",
        paths=["Data\\logic\\vehicletypes.ini", "Data\\logic\\vehicletypes.cif"],
        maxdef="VEHICLE_TYPE_MAXIMUM",
        names=("vehicles",),
    ),
    "tribes": dict(
        label="Plemiona",
        sections=["tribetype"],
        id_key="type",
        paths=["CN.PLMOD\\tribetypes12\\tribetypes.ini"],
        maxdef="TRIBE_TYPE_MAXIMUM",
        names=("tribes",),
    ),
    "weapons": dict(
        label="Bronie",
        sections=["weapontype"],
        id_key="type",
        paths=["CN.PLMOD\\types\\weapons.ini"],
        maxdef="WEAPON_TYPE_MAXIMUM",
        names=(),
    ),
    "armor": dict(
        label="Zbroje",
        sections=["armortype"],
        id_key="type",
        paths=["Data\\logic\\armortypes.ini", "Data\\logic\\armortypes.cif"],
        maxdef="ARMOR_TYPE_MAXIMUM",
        names=(),
    ),
    "landscapes": dict(
        label="Krajobrazy",
        sections=["landscapetype"],
        id_key="type",
        paths=["Data\\logic\\landscapetypes.ini", "Data\\logic\\landscapetypes.cif"],
        maxdef="LANDSCAPE_TYPE_MAXIMUM",
        names=(),
    ),
}


def first_existing(game_dir: Path, rels: list[str]) -> Path | None:
    for rel in rels:
        path = game_dir / rel
        if path.is_file():
            return path
    return None


def load_table_text(
    game_dir: Path,
    table: str,
    cache_dir: Path,
    cif2txt: Path | None = None,
) -> tuple[str, str]:
    """Zwraca (tekst, sciezka_zrodla). Rzuca FileNotFoundError, gdy tabeli brak."""
    cfg = TABLES[table]
    path = first_existing(game_dir, cfg["paths"])
    if path is None:
        raise FileNotFoundError(f"brak plikow tabeli '{table}': {cfg['paths']}")
    if path.suffix.lower() == ".cif":
        return decode_cif(game_dir, path, cache_dir, cif2txt), str(path)
    return read_text(path), str(path)


def load_table_records(
    game_dir: Path,
    table: str,
    cache_dir: Path,
    cif2txt: Path | None = None,
) -> tuple[list[dict[str, list[list[str]]]], list[int], str]:
    """Zwraca (rekordy, numery linii sekcji, sciezka zrodla)."""
    cfg = TABLES[table]
    text, source = load_table_text(game_dir, table, cache_dir, cif2txt)
    records: list[dict[str, list[list[str]]]] = []
    lines: list[int] = []
    for section in parse_text(text):
        if section.name in cfg["sections"]:
            records.append(section.items())
            lines.append(section.line)
    return records, lines, source


def int0(tokens: list[str], index: int = 0) -> int | None:
    if index < len(tokens):
        try:
            return int(tokens[index])
        except (TypeError, ValueError):
            return None
    return None
