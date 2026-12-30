"""Wlasne obrazki (PNG) dla surowcow i budynkow: PNG -> paleta .pcx + biblioteka .bmd.

Przeplyw:
1. `read_png` (z `core.bmd`) dekoduje PNG do RGBA,
2. `quantize_rgba` redukuje kolory nieprzezroczyste do <= 255 kolorow (median cut),
   indeks 0 rezerwowany jest na kolor przezroczysty,
3. `palette_to_pcx` zapisuje 901-bajtowy plik PCX 8-bit/256 kolorow na bazie
   naglowka istniejacego pliku `.pcx`,
4. `build_bmd_library` pakuje klatki w biblioteke `.bmd` (typ 4: 2 B/piksel
   `[indeks, 0xFF]`, RLE) oraz biblioteke cieni `_s.bmd` (typ 2).
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field

from .bmd import (
    FRAME_TYPE_COLOR,
    FRAME_TYPE_SHADOW,
    PIXEL_MASK_OPAQUE,
    BmdError,
    build_bmd_from_frames,
    read_png,
)
from .graphics import validate_pcx_bytes as validate_pcx_template

MAX_SPRITE_COLORS = 255  # indeks 0 = zarezerwowany (przezroczystosc)
ALPHA_THRESHOLD = 128
TRANSPARENT_RGB = (255, 0, 255)


class SpriteError(ValueError):
    """Blad konwersji obrazka/PNG na sprite."""


def _rgb_key(color: tuple[int, int, int]) -> int:
    return (color[0] << 16) | (color[1] << 8) | color[2]


def quantize_rgba(
    rgba: list[list[tuple[int, int, int, int]]],
    *,
    max_colors: int = MAX_SPRITE_COLORS,
) -> tuple[list[tuple[int, int, int]], dict[int, int]]:
    """Zwraca (paleta[256] z indeksem 0 = transparent, mapa kolor->indeks).

    Kolory o alpha >= ALPHA_THRESHOLD sa liczone; przy > max_colors dziala
    median cut (wazony liczba pikseli).
    """
    hist: dict[tuple[int, int, int], int] = {}
    for row in rgba:
        for r, g, b, a in row:
            if a < ALPHA_THRESHOLD:
                continue
            key = (r, g, b)
            hist[key] = hist.get(key, 0) + 1
    if not hist:
        raise SpriteError("obrazek nie ma zadnych nieprzezroczystych pikseli")

    unique = sorted(hist.keys(), key=lambda c: (-hist[c], c))
    if len(unique) <= max_colors:
        chosen = sorted(unique)
    else:
        chosen = _median_cut(hist, max_colors)

    palette = [TRANSPARENT_RGB] + chosen
    while len(palette) < 256:
        palette.append((0, 0, 0))
    mapping: dict[int, int] = {_rgb_key(c): i + 1 for i, c in enumerate(chosen)}
    return palette, mapping


def _median_cut(hist: dict[tuple[int, int, int], int], max_colors: int) -> list[tuple[int, int, int]]:
    """Median cut na liscie kolorow (waga = liczba pikseli)."""
    colors = [(c[0], c[1], c[2], hist[c]) for c in hist]

    def box_range(box: list[tuple[int, int, int, int]]) -> tuple[int, int]:
        best_axis, best_span = 0, -1
        for axis in range(3):
            vals = [p[axis] for p in box]
            span = max(vals) - min(vals)
            if span > best_span:
                best_axis, best_span = axis, span
        return best_axis, best_span

    # wynik: lista (box, priorytet)
    boxes: dict[int, list[tuple[int, int, int, int]]] = {0: colors}
    order: list[tuple[int, int, int]] = []  # min-heap (negatywny priorytet, id, ...)
    counter = 1

    def push(box_id: int) -> None:
        box = boxes[box_id]
        if not box:
            return
        axis, span = box_range(box)
        heapq.heappush(heap, (-span * len(box), box_id, axis))

    heap: list[tuple[int, int, int]] = []
    push(0)
    while len(boxes) < max_colors and heap:
        neg_prio, box_id, axis = heapq.heappop(heap)
        box = boxes.get(box_id)
        if not box or len(box) < 2:
            continue
        box_sorted = sorted(box, key=lambda p: (p[axis], p[0], p[1], p[2]))
        total = sum(p[3] for p in box_sorted)
        acc = 0
        split = len(box_sorted) // 2
        for i, p in enumerate(box_sorted):
            acc += p[3]
            if acc * 2 >= total:
                split = max(1, min(len(box_sorted) - 1, i + 1))
                break
        left, right = box_sorted[:split], box_sorted[split:]
        if not left or not right:
            continue
        boxes[box_id] = left
        boxes[counter] = right
        push(box_id)
        push(counter)
        counter += 1

    result: list[tuple[int, int, int]] = []
    for box in boxes.values():
        if not box:
            continue
        w = sum(p[3] for p in box)
        r = round(sum(p[0] * p[3] for p in box) / w)
        g = round(sum(p[1] * p[3] for p in box) / w)
        b = round(sum(p[2] * p[3] for p in box) / w)
        result.append((r, g, b))
    # unikalnosc + limit
    seen: set[tuple[int, int, int]] = set()
    uniq: list[tuple[int, int, int]] = []
    for c in sorted(result):
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq[:max_colors]


def _nearest(color: tuple[int, int, int], palette: list[tuple[int, int, int]]) -> int:
    best_i, best_d = 1, None
    r, g, b = color
    for i in range(1, min(len(palette), 256)):
        pr, pg, pb = palette[i]
        d = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
        if best_d is None or d < best_d:
            best_d, best_i = d, i
            if d == 0:
                break
    return best_i


def indexed_from_rgba(
    rgba: list[list[tuple[int, int, int, int]]],
    palette: list[tuple[int, int, int]],
    mapping: dict[int, int],
) -> list[list[tuple[int, int] | None]]:
    """Konwertuje RGBA na mape pikseli `(indeks, 0xFF)` / None (przezroczysty)."""
    cache: dict[int, int] = {}

    def index_of(r: int, g: int, b: int) -> int:
        key = _rgb_key((r, g, b))
        idx = mapping.get(key)
        if idx is None:
            idx = cache.get(key)
            if idx is None:
                idx = _nearest((r, g, b), palette)
                cache[key] = idx
        return idx

    out: list[list[tuple[int, int] | None]] = []
    for row in rgba:
        out_row: list[tuple[int, int] | None] = []
        for r, g, b, a in row:
            if a < ALPHA_THRESHOLD:
                out_row.append(None)
            else:
                out_row.append((index_of(r, g, b), PIXEL_MASK_OPAQUE))
        out.append(out_row)
    return out


def palette_to_pcx(template_pcx: bytes, palette: list[tuple[int, int, int]]) -> bytes:
    """Buduje plik PCX (8-bit, 256 kolorow) na bazie naglowka istniejacego `.pcx`."""
    template = validate_pcx_template(template_pcx)
    if len(palette) != 256:
        raise SpriteError("paleta musi miec 256 kolorow")
    out = bytearray(template)
    start = len(out) - 768
    for i, (r, g, b) in enumerate(palette):
        out[start + i * 3] = max(0, min(255, int(r)))
        out[start + i * 3 + 1] = max(0, min(255, int(g)))
        out[start + i * 3 + 2] = max(0, min(255, int(b)))
    return bytes(out)


@dataclass
class SpriteAssets:
    palette: list[tuple[int, int, int]]
    frames_indexed: list[list[list[tuple[int, int] | None]]]
    bmd_bytes: bytes
    shadow_bmd_bytes: bytes
    frame_count: int = field(default=0)


def build_sprite_assets(
    png_blobs: list[bytes],
    *,
    template_pcx: bytes,
    make_shadow: bool = True,
) -> SpriteAssets:
    """Z listy PNG buduje wspolna palete, klatki indeksowane i biblioteki .bmd."""
    if not png_blobs:
        raise SpriteError("brak obrazkow PNG")
    rgba_frames: list[list[list[tuple[int, int, int, int]]]] = []
    for i, blob in enumerate(png_blobs):
        try:
            _w, _h, rgba = read_png(blob)
        except BmdError as exc:
            raise SpriteError(f"PNG #{i + 1}: {exc}") from exc
        rgba_frames.append(rgba)

    # grupy o roznych wymiarach laczymy do jednej palety
    all_colors: dict[tuple[int, int, int], int] = {}
    for frame in rgba_frames:
        for row in frame:
            for r, g, b, a in row:
                if a >= ALPHA_THRESHOLD:
                    all_colors[(r, g, b)] = all_colors.get((r, g, b), 0) + 1
    if not all_colors:
        raise SpriteError("obrazki nie maja zadnych nieprzezroczystych pikseli")
    if len(all_colors) <= MAX_SPRITE_COLORS:
        chosen = sorted(all_colors.keys())
    else:
        chosen = _median_cut(all_colors, MAX_SPRITE_COLORS)
    palette = [TRANSPARENT_RGB] + chosen
    while len(palette) < 256:
        palette.append((0, 0, 0))
    mapping = {_rgb_key(c): i + 1 for i, c in enumerate(chosen)}

    indexed_frames: list[list[list[tuple[int, int] | None]]] = []
    shadow_frames: list[list[list[int | None]]] = []
    for rgba in rgba_frames:
        indexed_frames.append(indexed_from_rgba(rgba, palette, mapping))
        shadow = [
            [0 if px[3] >= ALPHA_THRESHOLD else None for px in row] for row in rgba
        ]
        shadow_frames.append(shadow)

    color_bmd = build_bmd_from_frames(indexed_frames, frame_type=FRAME_TYPE_COLOR).data
    shadow_bmd = (
        build_bmd_from_frames(shadow_frames, frame_type=FRAME_TYPE_SHADOW).data
        if make_shadow
        else b""
    )
    return SpriteAssets(
        palette=palette,
        frames_indexed=indexed_frames,
        bmd_bytes=color_bmd,
        shadow_bmd_bytes=shadow_bmd,
        frame_count=len(indexed_frames),
    )
