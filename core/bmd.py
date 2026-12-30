"""Odczyt/zapis bibliotek sprite'ow `.bmd` (NXBasics::XB_Storable, typ 0x3F4).

Format potwierdzony dekompilacja CN.PLMOD.exe (REA/Ghidra 12.2) i analiza
realnych plikow (`ls_goods.bmd`, `ls_goods_s.bmd`, `ls_houses_vehicles.bmd`):

* Kazdy zagniezdzony obiekt = `tag u32` + `pad u32`, potem dane typu
  (`FUN_00410624` czyta 2x4 B i dispatchuje po tagu).
* Biblioteka BOB (`0x3F4`, `FUN_0043988d`): po tag+pad naglowek 7x u32
  (`[0]=0, [1]=liczba klatek, [2]=rozmiar pikseli, [3]=[4]=liczba wierszy,
  [5]=0, [6]=0`), potem 3 obiekty `0x3E9` (blob = `count u32` + dane):
  1) rekordy klatek (0x18 B/kazdy), 2) pula danych pikseli, 3) tablica
  offsetow wierszy (u32/wiersz). **Dane BOB nie sa szyfrowane.**
* Rekord klatki (0x18 B = 6x i32): `[0]=typ, [1]=x, [2]=y, [3]=szerokosc,
  [4]=wysokosc, [5]=indeks pierwszego wiersza w tablicy offsetow`.
* Offset wiersza (u32): `0xFFFFFFFF` = wiersz pusty; inaczej
  `x_shift = off >> 22`, `dane = (off & 0x3FFFFF)` w puli pikseli.
* RLE wiersza zaleznie od typu klatki:
  - **typ 4** (kolor): `0=koniec wiersza`; bit7=1 -> `skip (c&0x7F)` pikseli;
    bit7=0 -> seria `(c&0x7F)` pikseli po **2 bajty** `[indeks palety, maska]`
    (maska 0xFF = pelna widocznosc; `0x49d024` uzywa jej jako progu),
  - **typ 2** (cien, `ls_goods_s.bmd`): `0=koniec`; bit7=1 -> `skip`;
    bit7=0 -> seria `(c&0x7F)` pikseli cienia **bez danych**,
  - **typ 1**: `0=koniec`; bit7=1 -> `skip`; bit7=0 -> seria pikseli
    1-bajtowych (indeks palety).
* Paleta kolorow nie jest czescia `.bmd` — pochodzi z `GfxPalette` (.pcx).

Modul korzysta wylacznie z biblioteki standardowej (PNG przez `zlib`).
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

TAG_BLOB = 0x3E9
TAG_IMAGE = 0x3F3
TAG_BOB = 0x3F4
TAG_3F5 = 0x3F5
TAG_BUF_0x400 = 0x3F6
TAG_BUF_0x100 = 0x3F7
TAG_3FD = 0x3FD

FRAME_RECORD_SIZE = 0x18
FRAME_TYPE_1BPP = 1
FRAME_TYPE_SHADOW = 2
FRAME_TYPE_COLOR = 4
ROW_EMPTY = 0xFFFFFFFF
PIXEL_MASK_OPAQUE = 0xFF


class BmdError(ValueError):
    """Blad formatu lub kodowania .bmd."""


# ---------------------------------------------------------------------------
# Kontener XB_Storable
# ---------------------------------------------------------------------------

@dataclass
class RawObject:
    tag: int
    body: bytes  # dla 0x3E9: count u32 + dane; dla pozostalych: surowe body


@dataclass
class BmdFrame:
    index: int
    flags: int  # typ klatki: 1 / 2 (cien) / 4 (kolor, 2 B/piksel)
    x: int
    y: int
    width: int
    height: int
    row_offsets_index: int
    raw_record: bytes = b""


@dataclass
class BmdFile:
    header: list[int]  # 7 x u32
    objects: list[RawObject]
    frames: list[BmdFrame] = field(default_factory=list)
    pixel_data: bytes = b""
    row_offsets: list[int] = field(default_factory=list)

    @property
    def frame_count(self) -> int:
        return self.header[1] if len(self.header) > 1 else 0


class _Reader:
    def __init__(self, data: bytes, pos: int = 0):
        self.data = data
        self.pos = pos

    def u32(self) -> int:
        if self.pos + 4 > len(self.data):
            raise BmdError(f"koniec danych przy odczycie u32 @ {self.pos}")
        (val,) = struct.unpack_from("<I", self.data, self.pos)
        self.pos += 4
        return val

    def bytes(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise BmdError(
                f"koniec danych: potrzeba {n} B @ {self.pos}, zostalo {len(self.data) - self.pos}"
            )
        out = self.data[self.pos : self.pos + n]
        self.pos += n
        return out

    @property
    def remaining(self) -> int:
        return len(self.data) - self.pos


def parse_storable(data: bytes, *, start: int = 0, depth: int = 0) -> tuple[RawObject, int]:
    """Czyta jeden obiekt XB_Storable. Zwraca (obiekt, zuzyte_bajty)."""
    if depth > 16:
        raise BmdError("zbyt gleboka rekurencja storable")
    r = _Reader(data, start)
    tag = r.u32()
    r.u32()  # pad (zawsze 0 w realnych plikach)
    if tag == TAG_BLOB:
        count = r.u32()
        blob = r.bytes(count)
        body = struct.pack("<I", count) + blob
    elif tag == TAG_3F5:
        head = r.bytes(8)
        sub, used = parse_storable(data, start=r.pos, depth=depth + 1)
        body = head + data[r.pos : r.pos + used]
        r.pos += used
    elif tag == TAG_IMAGE:
        head = r.bytes(0x14)
        sub, used = parse_storable(data, start=r.pos, depth=depth + 1)
        body = head + data[r.pos : r.pos + used]
        r.pos += used
    elif tag == TAG_BOB:
        header = r.bytes(0x1C)
        body = bytearray(header)
        count = struct.unpack_from("<I", header, 4)[0]
        if count != 0:
            for _ in range(3):
                _, used = parse_storable(data, start=r.pos, depth=depth + 1)
                body += data[r.pos : r.pos + used]
                r.pos += used
        body = bytes(body)
    elif tag == TAG_BUF_0x400:
        body = r.bytes(0x400)
    elif tag == TAG_BUF_0x100:
        body = r.bytes(0x100)
    elif tag == TAG_3FD:
        buf = bytearray(r.bytes(0x14))
        _, used = parse_storable(data, start=r.pos, depth=depth + 1)
        buf += data[r.pos : r.pos + used]
        r.pos += used
        flag = r.bytes(1)
        buf += flag
        if flag[0] != 0:
            _, used = parse_storable(data, start=r.pos, depth=depth + 1)
            buf += data[r.pos : r.pos + used]
            r.pos += used
        body = bytes(buf)
    else:
        raise BmdError(f"nieznany tag storable 0x{tag:X} @ {start}")
    return RawObject(tag=tag, body=body), r.pos - start


def _blob_payload(obj: RawObject) -> bytes:
    if obj.tag != TAG_BLOB:
        raise BmdError(f"oczekiwano obiektu 0x3E9, otrzymano 0x{obj.tag:X}")
    (count,) = struct.unpack_from("<I", obj.body, 0)
    return obj.body[4 : 4 + count]


def load_bmd(data: bytes) -> BmdFile:
    """Parsuje plik `.bmd` (bajty) do struktury BmdFile."""
    obj, _ = parse_storable(data, start=0)
    if obj.tag != TAG_BOB:
        raise BmdError(f"oczekiwano naglowka BOB 0x{TAG_BOB:X}, otrzymano 0x{obj.tag:X}")
    if len(obj.body) < 0x1C:
        raise BmdError("uciety naglowek BOB")
    header = list(struct.unpack_from("<7I", obj.body, 0))
    bmd = BmdFile(header=header, objects=[])
    if header[1] == 0:
        return bmd

    pos = 0x1C
    while pos + 8 <= len(obj.body) and len(bmd.objects) < 3:
        sub, used = parse_storable(obj.body, start=pos)
        bmd.objects.append(sub)
        pos += used
    if len(bmd.objects) < 3:
        raise BmdError(f"oczekiwano 3 blobow BOB, znaleziono {len(bmd.objects)}")

    records = _blob_payload(bmd.objects[0])
    if len(records) % FRAME_RECORD_SIZE != 0:
        raise BmdError(
            f"rozmiar rekordow klatek {len(records)} nie dzieli sie przez {FRAME_RECORD_SIZE}"
        )
    bmd.pixel_data = _blob_payload(bmd.objects[1])
    offsets_raw = _blob_payload(bmd.objects[2])
    if len(offsets_raw) % 4 != 0:
        raise BmdError("rozmiar tablicy offsetow nie dzieli sie przez 4")
    bmd.row_offsets = list(struct.unpack(f"<{len(offsets_raw) // 4}I", offsets_raw))

    n_frames = len(records) // FRAME_RECORD_SIZE
    for i in range(n_frames):
        rec = records[i * FRAME_RECORD_SIZE : (i + 1) * FRAME_RECORD_SIZE]
        f = struct.unpack("<6i", rec)
        bmd.frames.append(
            BmdFrame(
                index=i,
                flags=f[0],
                x=f[1],
                y=f[2],
                width=f[3],
                height=f[4],
                row_offsets_index=f[5],
                raw_record=rec,
            )
        )
    return bmd


def load_bmd_file(path: str | Path) -> BmdFile:
    return load_bmd(Path(path).read_bytes())


# ---------------------------------------------------------------------------
# RLE wierszy (dekodowanie)
# ---------------------------------------------------------------------------

@dataclass
class DecodedRow:
    x_shift: int
    # typ 4: lista (indeks, maska); typ 1: lista indeksow (maska=None);
    # typ 2 (cien): lista wartosci 0 (obecnosc cienia)
    pixels: list = field(default_factory=list)
    kind: str = "color"  # "color" (2 B), "shadow" (0 B), "index" (1 B)


def decode_row_rle(data: bytes, start: int, frame_type: int) -> tuple[DecodedRow, int]:
    """Dekoduje wiersz RLE od `start`. Zwraca (DecodedRow, pozycja za terminatorem)."""
    i = start
    n = len(data)
    pixels: list = []
    if frame_type == FRAME_TYPE_COLOR:
        kind = "color"
    elif frame_type == FRAME_TYPE_SHADOW:
        kind = "shadow"
    elif frame_type == FRAME_TYPE_1BPP:
        kind = "index"
    else:
        raise BmdError(f"nieobslugiwany typ klatki: {frame_type}")
    while i < n:
        c = data[i]
        i += 1
        if c == 0:
            return DecodedRow(x_shift=0, pixels=pixels, kind=kind), i
        run = c & 0x7F
        if c & 0x80:
            pixels.extend([None] * run)
        elif frame_type == FRAME_TYPE_COLOR:
            need = run * 2
            if i + need > n:
                raise BmdError(f"ucieta seria kolorow w wierszu @ {start}")
            for _ in range(run):
                pixels.append((data[i], data[i + 1]))
                i += 2
        elif frame_type == FRAME_TYPE_SHADOW:
            pixels.extend([0] * run)
        else:
            if i + run > n:
                raise BmdError(f"ucieta seria indeksow w wierszu @ {start}")
            for _ in range(run):
                pixels.append(data[i])
                i += 1
    raise BmdError(f"brak terminatora 0x00 w wierszu @ {start}")


def row_entries(bmd: BmdFile, frame: BmdFrame) -> list[tuple[int, int] | None]:
    """Dla kazdego wiersza klatki zwraca (x_shift, offset) albo None (pusty)."""
    out: list[tuple[int, int] | None] = []
    for k in range(frame.height):
        idx = frame.row_offsets_index + k
        if idx >= len(bmd.row_offsets):
            out.append(None)
            continue
        off = bmd.row_offsets[idx]
        if off == ROW_EMPTY:
            out.append(None)
        else:
            out.append((off >> 22, off & 0x3FFFFF))
    return out


def decode_frame(bmd: BmdFile, frame_index: int) -> list[DecodedRow | None]:
    """Zwraca liste wierszy (DecodedRow albo None) dla klatki."""
    frame = bmd.frames[frame_index]
    rows: list[DecodedRow | None] = []
    for entry in row_entries(bmd, frame):
        if entry is None:
            rows.append(None)
            continue
        x_shift, off = entry
        decoded, _ = decode_row_rle(bmd.pixel_data, off, frame.flags)
        decoded.x_shift = x_shift
        rows.append(decoded)
    return rows


# ---------------------------------------------------------------------------
# PNG (zapis/odczyt, tylko stdlib)
# ---------------------------------------------------------------------------

def encode_png(rgba: list[list[tuple[int, int, int, int] | None]]) -> bytes:
    """Koduje bitmapę RGBA (None = przezroczysty) do bajtow PNG."""
    height = len(rgba)
    width = len(rgba[0]) if height else 0
    raw = bytearray()
    for row in rgba:
        raw.append(0)  # filtr None
        for px in row:
            if px is None:
                raw += b"\x00\x00\x00\x00"
            else:
                raw += bytes((px[0], px[1], px[2], px[3] if len(px) > 3 else 255))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def write_png(path: str | Path, rgba: list[list[tuple[int, int, int, int] | None]]) -> None:
    """Zapisuje bitmapę RGBA (None = przezroczysty) jako PNG truecolor+alpha."""
    Path(path).write_bytes(encode_png(rgba))


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def read_png(data: bytes) -> tuple[int, int, list[list[tuple[int, int, int, int]]]]:
    """Dekoduje PNG (8-bit, nieprzeplecione) do RGBA. Rzuca BmdError przy bledzie."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise BmdError("brak sygnatury PNG")
    pos = 8
    width = height = bit_depth = color_type = interlace = None
    idat = bytearray()
    palette: list[tuple[int, int, int]] | None = None
    trns: bytes | None = None
    while pos + 8 <= len(data):
        (length,) = struct.unpack_from(">I", data, pos)
        tag = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + length]
        if len(payload) != length:
            raise BmdError("uciety chunk PNG")
        pos += 12 + length
        if tag == b"IHDR":
            width, height, bit_depth, color_type, _comp, _flt, interlace = struct.unpack(
                ">IIBBBBB", payload
            )
        elif tag == b"PLTE":
            palette = [tuple(payload[i : i + 3]) for i in range(0, len(payload), 3)]
        elif tag == b"tRNS":
            trns = payload
        elif tag == b"IDAT":
            idat += payload
        elif tag == b"IEND":
            break
    if width is None or bit_depth != 8 or interlace != 0:
        raise BmdError("obslugiwane sa tylko PNG 8-bit nieprzeplecione")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None:
        raise BmdError(f"nieobslugiwany typ koloru PNG: {color_type}")
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as exc:
        raise BmdError(f"blad zlib w PNG: {exc}") from exc
    stride = width * channels
    if len(raw) < (stride + 1) * height:
        raise BmdError("uciete dane IDAT")
    prev = bytearray(stride)
    rows_rgba: list[list[tuple[int, int, int, int]]] = []
    p = 0
    for _y in range(height):
        flt = raw[p]
        p += 1
        line = bytearray(raw[p : p + stride])
        p += stride
        if flt == 1:
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif flt == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif flt == 3:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif flt == 4:
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                up = prev[i]
                upleft = prev[i - channels] if i >= channels else 0
                line[i] = (line[i] + _paeth(left, up, upleft)) & 0xFF
        elif flt != 0:
            raise BmdError(f"nieznany filtr PNG: {flt}")
        row: list[tuple[int, int, int, int]] = []
        for x in range(width):
            o = x * channels
            if color_type == 6:
                row.append((line[o], line[o + 1], line[o + 2], line[o + 3]))
            elif color_type == 2:
                row.append((line[o], line[o + 1], line[o + 2], 255))
            elif color_type == 0:
                v = line[o]
                a = 255
                if trns and len(trns) >= 2 and struct.unpack(">H", trns[:2])[0] == v:
                    a = 0
                row.append((v, v, v, a))
            elif color_type == 4:
                v, a = line[o], line[o + 1]
                row.append((v, v, v, a))
            else:  # palette
                if palette is None:
                    raise BmdError("brak PLTE w PNG indeksowanym")
                idx = line[o]
                r, g, b = palette[idx]
                a = trns[idx] if trns and idx < len(trns) else 255
                row.append((r, g, b, a))
        rows_rgba.append(row)
        prev = line
    return width, height, rows_rgba


# ---------------------------------------------------------------------------
# Konwersja klatki <-> RGBA
# ---------------------------------------------------------------------------

def frame_to_rgba(
    bmd: BmdFile,
    frame_index: int,
    palette: list[tuple[int, int, int]] | None = None,
) -> list[list[tuple[int, int, int, int] | None]]:
    """Renderuje klatke do RGBA (None = przezroczysty).

    Dla typu 4 (kolor) uzywa `palette[index]` (np. z `.pcx`); bez palety
    zwraca skale szarosci. Dla cienia (typ 2) zwraca polprzezroczysta czern.
    """
    frame = bmd.frames[frame_index]
    width = max(frame.width, 0)
    height = max(frame.height, 0)
    out: list[list[tuple[int, int, int, int] | None]] = [[None] * width for _ in range(height)]
    rows = decode_frame(bmd, frame_index)
    for y, row in enumerate(rows[:height]):
        if row is None:
            continue
        for j, px in enumerate(row.pixels):
            x = row.x_shift + j
            if not (0 <= x < width):
                continue
            if px is None:
                continue
            if row.kind == "color":
                index, mask = px
                if palette is not None and index < len(palette):
                    r, g, b = palette[index]
                else:
                    r = g = b = index
                out[y][x] = (r, g, b, 255 if mask != 0 else 0)
            elif row.kind == "index":
                if palette is not None and px < len(palette):
                    r, g, b = palette[px]
                else:
                    r = g = b = px
                out[y][x] = (r, g, b, 255)
            else:  # shadow
                out[y][x] = (0, 0, 0, 128)
    return out


def export_frame_png(
    bmd: BmdFile,
    frame_index: int,
    path: str | Path,
    palette: list[tuple[int, int, int]] | None = None,
) -> None:
    write_png(path, frame_to_rgba(bmd, frame_index, palette))


# ---------------------------------------------------------------------------
# Enkoder: bitmapy -> rekordy/piksele/offsety -> .bmd
# ---------------------------------------------------------------------------

def encode_row_rle(pixels: list, frame_type: int) -> bytes:
    """Koduje jeden wiersz do RLE dla danego typu klatki (None = przezroczysty)."""
    out = bytearray()
    i = 0
    n = len(pixels)
    while i < n:
        v = pixels[i]
        if v is None:
            j = i
            while j < n and pixels[j] is None:
                j += 1
            run = j - i
            while run > 0:
                take = min(run, 0x7F)
                out.append(0x80 | take)
                run -= take
            i = j
            continue
        j = i
        while j < n and pixels[j] == v:
            j += 1
        run = j - i
        while run > 0:
            take = min(run, 0x7F)
            out.append(take)
            if frame_type == FRAME_TYPE_COLOR:
                index, mask = v
                out.extend(bytes((index & 0xFF, mask & 0xFF)) * take)
            elif frame_type == FRAME_TYPE_1BPP:
                out.extend(bytes([v & 0xFF]) * take)
            # typ 2 (cien): bez danych piksela
            run -= take
        i = j
    out.append(0)
    return bytes(out)


@dataclass
class BuiltBmd:
    data: bytes
    frame_count: int
    pixel_bytes: int
    row_count: int


def build_bmd_from_frames(
    frames: list[list[list]],
    *,
    frame_type: int = FRAME_TYPE_COLOR,
    x: int = 0,
    y: int = 0,
) -> BuiltBmd:
    """Buduje nowy plik `.bmd` z listy bitmap (kazda bitmapa = lista wierszy).

    Dla typu 4 piksele moga byc: `(index, mask)` (jak z dekodera), `int`
    (indeks, maska 0xFF) albo `None` (przezroczysty).
    Dla typu 2 (cien): dowolna wartosc nie-None = piksel cienia.
    """
    records = bytearray()
    pixels = bytearray()
    offsets: list[int] = []
    for bitmap in frames:
        height = len(bitmap)
        width = len(bitmap[0]) if height else 0
        first_row = len(offsets)
        for row in bitmap:
            norm = []
            for v in row:
                if v is None:
                    norm.append(None)
                elif frame_type == FRAME_TYPE_COLOR:
                    if isinstance(v, (tuple, list)):
                        norm.append((int(v[0]) & 0xFF, int(v[1]) & 0xFF))
                    else:
                        norm.append((int(v) & 0xFF, PIXEL_MASK_OPAQUE))
                else:
                    norm.append(v)
            rle = encode_row_rle(norm, frame_type)
            offsets.append(len(pixels) & 0x3FFFFF)
            pixels += rle
        records += struct.pack("<6i", frame_type, x, y, width, height, first_row)
    data = _pack_bmd(len(frames), bytes(records), bytes(pixels), offsets)
    return BuiltBmd(data=data, frame_count=len(frames), pixel_bytes=len(pixels), row_count=len(offsets))


def _pack_bmd(frame_count: int, records: bytes, pixels: bytes, offsets: list[int]) -> bytes:
    def blob(payload: bytes) -> bytes:
        return struct.pack("<III", TAG_BLOB, 0, len(payload)) + payload

    header = [0, frame_count, len(pixels), len(offsets), len(offsets), 0, 0]
    offsets_raw = struct.pack(f"<{len(offsets)}I", *offsets) if offsets else b""
    out = bytearray()
    out += struct.pack("<II", TAG_BOB, 0)
    out += struct.pack("<7I", *header)
    if frame_count != 0:
        out += blob(records)
        out += blob(pixels)
        out += blob(offsets_raw)
    return bytes(out)
