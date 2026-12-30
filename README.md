# CNMX Toolkit

Lokalne narzędzie moderskie do danych **CNMX** (*Ósmy Cud Świata* / CnMod 1.2).

**Status: M0 (inwentarz) + Faza 1 (bezpieczne I/O) + M1/M2 (kreatory dobra i budynku).**
Narzędzie udostępnia podgląd tabel gry oraz bezpieczne formularze dodawania nowego
dobra i klonowania budynku — zawsze przez obowiązkowy podgląd `diff` (`dry-run`),
walidacje znanych pułapek silnika, kopię zapasową z `manifest.json` (SHA-256)
i atomowy zapis z rollbackiem.

## Uruchomienie

```bat
run.bat
```

albo:

```bat
python server\app.py --open
```

Domyślnie serwer nasłuchuje na `127.0.0.1:8765` i otwiera przeglądarkę.
Wymagania: Python 3.11+ (testowane na 3.15), tylko biblioteka standardowa.

## Konfiguracja

`config.json`:

```json
{
  "game_dir": "G:\\Games\\CnMod 1.2",
  "lang": "pol",
  "port": 8765,
  "backup_root": ""
}
```

* Ścieżkę do gry można też podać argumentem `--game-dir`.
* Katalog kopii zapasowych (`--backup-root` lub `backup_root` w `config.json`)
  domyślnie wskazuje na `<katalog_nadrzędny_gry>\CnMod-backups\cnmx-toolkit`.

## Funkcje

### Inwentarz (M0)

* **Dobra** (`Data/logic/goodtypes.ini`): użyte / wolne ID do 126 (limit CNMX),
  duplikaty `type`, braki nazw, braki grafiki (`goodgraphics.cif`).
* **Budynki** (`CN.PLMOD/types/houses.ini`): ID, nazwy, liczba wpisów
  `logicstock` / `logicproduction` / `logicworker`, odwołania do nieistniejących dóbr i zawodów.
* **Zawody, pojazdy, plemiona, bronie, zbroje, krajobrazy** — inwentarz ID i nazw.
* Panel szczegółów rekordu (wszystkie pola z pliku).

### Kreator dobra (`core/goods.py`)

* Klonuje rekord `[goodtype]` z wybranego jednoznacznego wzorca (odrzuca duplikaty
  `type` 27/49/59/60).
* Dopisuje lub (z flagą `replace_name`) nadpisuje parę `stringn <id>` / `string`
  w `Data/text/<lang>/strings/gameobjects/goods.ini` i przelicza nagłówek CIF.
* Opcjonalnie dopisuje `[goodgraphics]` w `Data/engine2d/inis/goods/goodgraphics.cif`
  (re-use istniejącej palety `good_*` z `randompalette.cif`, weryfikacja round-trip).
* Opcjonalnie nowa grafika/paleta (`core/graphics.py`): rekolor istniejącej palety
  `.pcx` (z podglądem 256 kolorów w UI i pobieraniem dominującego koloru z pliku PNG/JPG)
  albo upload własnego 8-bitowego `.pcx` → zapis do `Data/engine2d/bin/palettes/goods/`,
  rejestracja w `palettes.cif` i `randompalette.cif`, oraz opcjonalne utworzenie nowego
  `landscapetype` (`transition 3 <lt> 2 -1 <id>`) i sterty w `landscapes.cif`.
* **Własny obrazek PNG sterty** (`core/bmd.py` + `core/sprite.py`, tryb `sprite`):
  1–5 plików PNG (sterty 1..5) → kwantyzacja kolorów do palety (median cut, ≤255 kolorów),
  nowy `.pcx`, nowa biblioteka `Data/engine2d/bin/bobs/ls_goods_<nazwa>.bmd` (klatki typu 4,
  piksel 2 B `[indeks, 0xFF]`, RLE) + cień `_s.bmd` (typ 2), a w `landscapes.cif` wpis
  `GfxBobLibs`, `GfxFrames` i `GfxPalette` wskazują nowe pliki.
* **Szablony PNG** (`core/templates.py`): eksport istniejących sprite'ów gry jako wzorów
  do przerysowania — 5 rozmiarów sterty kamienia (klatki 15–19 `ls_goods.bmd`, paleta
  `goods_stone`) oraz wybrany budynek (klatka `GfxBobId` + paleta `GfxPalette` z jego
  `[GfxHouse]`, np. `Chata smolarza` → 239×211 PNG). Przyciski pobierania w obu kreatorach;
  endpointy `GET /api/template/frame.png?file=&index=&palette=` i `GET /api/template/house.png?id=`.
* Opcjonalnie dopisuje `[modded_good]` w `CN.PLMOD/types/cnmx_goods.ini` (limit 32),
  kategorię `1..6` w `CN.PLMOD/types/goodcategories.ini` (kategoria `0` zabroniona)
  oraz mapowanie `<landscapetype> = <id>` w `CN.PLMOD/types/landscape_good_map.ini`.
* Walidacje: ID `1..126` (`127` jest wyłącznie granicą), zakaz `landscapetype=1`
  dla dóbr `> 66` (błąd planisty S2-1), spójność `carry_type`/`carry_source`,
  istnienie składników `productionInputGoods`, ścisłe CP1250 bez cudzysłowów i `U+FFFD`.

### Kreator budynku (`core/houses.py`)

* Klonuje `[logichousetype]` w `CN.PLMOD/types/houses.ini` (unikalne `logictype` i
  `debugname`, opcjonalne nadpisania `logicmaintype`, `logicworker`, `logicproduction`,
  `logicstock` z walidacją zawodów i dóbr).
* Dopisuje/nadpisuje nazwę PL w `CN.PLMOD/stringstext/gameobjects/houses.ini`.
* Klonuje 1-poziomowy blok `[GfxHouse]` w `CN.PLMOD/budynki12/houses/houses.ini`
  (unikalne `EditName`, `LogicType 0 <house_id>`).
* Opcjonalna zmiana palety budynku: wybór istniejącej palety, rekolor bazowego
  `.pcx` (`haus*.pcx`) albo upload własnego 8-bitowego `.pcx` → `palettes/landscapes/`
  + `palettes.cif` + `GfxPalette` w `[GfxHouse]`.
* **Własny obrazek PNG budynku** (tryb `sprite`, eksperymentalny): PNG → nowa paleta +
  `ls_house_<nazwa>.bmd` (+ cień), `[GfxHouse]` dostaje nowe `GfxBobLibs`, `GfxBobId 0 0`,
  `GfxPalette`; warstwy budowy wskazują klatkę 0, animacja drzwi jest usuwana
  (wymaga testu w grze).
* Przyjazne listy rozwijane z nazwami dla wszystkich ID (wolne ID, wzorce, składniki,
  pracownicy, produkcja, magazyn, `logicmaintype`, kategoria, rejestr CNMX).
* Przypomina o ręcznym wpisie `allowhouse`/`needforhouse` w `tribetypes.ini`
  oraz (jeśli istnieje) `EdytorByRemik\ejkfhsnkjehbhouses.ini`.

### API HTTP (`server/app.py`)

* `GET /api/health`, `/api/report`, `/api/tables`, `/api/table?name=...`
* `GET /api/options` — wzorce, wolne ID (z info o istniejącej nazwie), palety, `.pcx`, szablony stert, typy `logicmaintype`/kategorie, stan `cnmx_goods.ini`
* `GET /api/palette?kind=goods|houses&file=...&color=...` — podgląd palety 256 kolorów (oryginalnej i po rekolorze)
* `POST /api/goods/preview` / `POST /api/goods/apply`
* `POST /api/houses/preview` / `POST /api/houses/apply`

### Rdzeń bezpiecznego I/O (Faza 1)

* **`core/inifile.py`** — edytor plików liniowych (`.ini` / tekst CIF) z zachowaniem
  niezmienionych linii **bajt w bajt** (CP1250, CRLF, bez BOM).
* **`core/cif.py`** — dekodowanie/kodowanie `.cif` przez `mapper tools/cif2txt.exe C/T`
  z weryfikacją round-trip.
* **`core/safeio.py`** — `Change`, `apply_changes(...)`: `dry_run` diff,
  ochrona przed równoległą edycją (`ConflictError`), backup transakcyjny
  `<backup_root>/<stamp>/files/...` + `manifest.json` (SHA-256), zapis atomowy
  i rollback przy błędzie.

## Testy

```bat
python -m unittest discover -s tests -v
```

68 testów: inwentarz, serwer (smoke + podgląd palet + endpointy kreatorów/szablonów na kopiach),
`test_inifile.py`, `test_cif.py`, `test_safeio.py`, `test_goods.py`,
`test_houses.py`, `test_graphics.py`, `test_bmd.py`, `test_sprite.py`, `test_templates.py`.
**Testy nigdy nie modyfikują prawdziwych danych gry** — wszystkie
edycje wykonywane są na kopiach w katalogu tymczasowym.

## Struktura

```
core/    parsowanie INI/CIF, tabele, nazwy, limity, inwentarz,
         inifile.py, cif.py, safeio.py, graphics.py, goods.py, houses.py,
         bmd.py (dekoder/koder bibliotek sprite'ow .bmd), sprite.py (PNG -> paleta + .bmd),
         templates.py (eksport szablonow PNG z istniejacych sprite'ow)
server/  lokalny serwer HTTP + API JSON (inwentarz + preview/apply kreatorów)
web/     interfejs (HTML/CSS/JS, bez zależności zewnętrznych)
tests/   testy read-only na grze + testy I/O/kreatorów/API na kopiach
```

## Bezpieczeństwo

* Serwer wiąże wyłącznie `127.0.0.1`.
* Zapis wymaga jawnego `backup_root` oraz przejścia przez podgląd `diff` w UI.
* Przed zapisem sprawdzane są oryginalne bajty pliku (`ConflictError`).
* Nie uruchamia gry i nie modyfikuje DLL/EXE.
