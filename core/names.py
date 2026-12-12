"""Nazwy obiektow: `stringn <id> "nazwa"` z plikow stringstext/gameobjects."""

from __future__ import annotations

from pathlib import Path

from .store import decode_cif, parse_text, read_text

# table -> sciezki (%s = jezyk)
NAME_PATHS: dict[str, list[str]] = {
    "goods": [
        "Data\\text\\%s\\strings\\gameobjects\\goods.ini",
        "Data\\text\\%s\\strings\\gameobjects\\goods.cif",
    ],
    "houses": ["CN.PLMOD\\stringstext\\gameobjects\\houses.ini"],
    "jobs": [
        "Data\\text\\%s\\strings\\gameobjects\\jobs.ini",
        "Data\\text\\%s\\strings\\gameobjects\\jobs.cif",
    ],
    "vehicles": [
        "Data\\text\\%s\\strings\\gameobjects\\vehicletypes.ini",
        "Data\\text\\%s\\strings\\gameobjects\\vehicletypes.cif",
    ],
    "tribes": [
        "Data\\text\\%s\\strings\\gameobjects\\tribes.ini",
        "Data\\text\\%s\\strings\\gameobjects\\tribes.cif",
    ],
}


def load_names(
    game_dir: Path,
    table: str,
    lang: str,
    cache_dir: Path,
    cif2txt: Path | None = None,
) -> dict[int, str]:
    """Mapa id -> nazwa. Wygrywa pierwsze `stringn` (tak jak w modkit)."""
    out: dict[int, str] = {}
    seen: set[int] = set()
    for rel in NAME_PATHS.get(table, []):
        path = game_dir / (rel % lang if "%s" in rel else rel)
        if not path.is_file():
            continue
        if path.suffix.lower() == ".cif":
            text = decode_cif(game_dir, path, cache_dir, cif2txt)
        else:
            text = read_text(path)
        for section in parse_text(text):
            if section.name not in ("text", ""):
                continue
            for key, toks in section.entries:
                if key != "stringn" or not toks or not toks[0].isdigit():
                    continue
                item_id = int(toks[0])
                if item_id in seen:
                    continue
                out[item_id] = " ".join(toks[1:])
                seen.add(item_id)
    return out


def load_good_graphics(
    game_dir: Path,
    cache_dir: Path,
    cif2txt: Path | None = None,
) -> dict[int, str]:
    """Mapa dobro -> nazwa palety graficznej z `goodgraphics.cif` (logicgood)."""
    rel = "Data\\engine2d\\inis\\goods\\goodgraphics.cif"
    path = game_dir / rel
    if not path.is_file():
        return {}
    text = decode_cif(game_dir, path, cache_dir, cif2txt)
    out: dict[int, str] = {}
    for section in parse_text(text):
        if section.name != "goodgraphics":
            continue
        good_id: int | None = None
        palette = ""
        for key, toks in section.entries:
            if key == "logicgood" and toks:
                try:
                    good_id = int(toks[0])
                except ValueError:
                    good_id = None
            elif key == "graphicshumanrandompalette" and toks:
                palette = " ".join(toks)
        if good_id is not None and good_id not in out:
            out[good_id] = palette
    return out
