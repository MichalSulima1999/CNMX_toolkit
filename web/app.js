/* CNMX Toolkit — inwentarz, przyjazne kreatory i edytor palet PCX */
"use strict";

const CREATOR_TABS = {
  "__new_good__": "Nowe dobro",
  "__new_house__": "Nowy budynek",
};

const state = {
  report: null,
  options: null,
  tab: null,
  rows: [],
  issueIds: new Set(),
  query: "",
  onlyIssues: false,
  goodPreviewJson: null,
  housePreviewJson: null,
  goodUploadBase64: null,
  goodSpriteBase64: [],
  houseUploadBase64: null,
  houseSpriteBase64: null,
};

const $ = (id) => document.getElementById(id);

const FLAGS = [
  ["isInputGoodFlag", "wej"],
  ["isProducedInHouseFlag", "bud"],
  ["isProducedOnMapFlag", "mapa"],
];

async function api(path, opts) {
  const res = await fetch(path, { cache: "no-store", ...opts });
  let data;
  try {
    data = await res.json();
  } catch {
    throw new Error(`HTTP ${res.status}`);
  }
  if (!res.ok) {
    const err = new Error(data.error || `HTTP ${res.status}`);
    err.payload = data;
    throw err;
  }
  return data;
}

function postJson(path, payload) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function optionEl(value, label, { disabled = false, selected = false } = {}) {
  const opt = el("option", null, label);
  opt.value = String(value);
  opt.disabled = disabled;
  opt.selected = selected;
  return opt;
}

function firstValue(row, key) {
  const values = row.fields?.[key];
  if (!values || !values.length) return "";
  return values[0].join(" ");
}

function listValues(row, key, limit = 8) {
  const values = row.fields?.[key];
  if (!values || !values.length) return "";
  const shown = values.slice(0, limit).map((t) => t.join(" ")).join(", ");
  return values.length > limit ? `${shown}, +${values.length - limit}` : shown;
}

function flagSummary(row) {
  return FLAGS.filter(([key]) => {
    const value = firstValue(row, key);
    return value && value !== "0";
  })
    .map(([, label]) => label)
    .join(" ") || "—";
}

function issueIdsFor(name) {
  const table = state.report?.tables?.[name];
  const ids = new Set();
  if (!table) return ids;
  Object.keys(table.duplicates || {}).forEach((key) => ids.add(Number(key)));
  (table.names?.missing || []).forEach((id) => ids.add(id));
  (table.graphics?.missing || []).forEach((id) => ids.add(id));
  (table.out_of_range || []).forEach((id) => ids.add(id));
  return ids;
}

function invalidateGoodPreview() {
  $("goodApplyBtn").disabled = true;
  state.goodPreviewJson = null;
}

function invalidateHousePreview() {
  $("houseApplyBtn").disabled = true;
  state.housePreviewJson = null;
}

/* ---------- Inwentarz ---------- */

function renderCards() {
  const box = $("cards");
  box.replaceChildren();
  const t = state.report.tables;
  const goods = t.goods || {};
  const houses = t.houses || {};
  const refs = state.report.crossrefs || {};
  const cards = [
    { label: "Dobra — użyte ID", value: `${goods.unique_ids ?? "—"} / ${goods.max_id ?? "—"}` },
    { label: "Wolne ID dóbr", value: goods.free_ids ? goods.free_ids.length : "—" },
    { label: "Budynki", value: houses.unique_ids ?? "—" },
    { label: "Duplikaty type", value: goods.duplicates ? Object.keys(goods.duplicates).length : "—", warn: !!Object.keys(goods.duplicates || {}).length },
    { label: "Braki nazw dóbr", value: goods.names ? goods.names.missing.length : "—", warn: !!(goods.names?.missing || []).length },
    { label: "Braki grafiki dóbr", value: goods.graphics ? goods.graphics.missing.length : "—", warn: !!(goods.graphics?.missing || []).length },
    {
      label: "Sieroty odwołań",
      value: (refs.unknown_goods || []).length + (refs.unknown_jobs || []).length,
      warn: !!((refs.unknown_goods || []).length + (refs.unknown_jobs || []).length),
    },
  ];
  for (const card of cards) {
    const node = el("div", "card" + (card.warn ? " warn" : ""));
    node.append(el("div", "label", card.label), el("div", "value", card.value));
    box.append(node);
  }

  const warnings = state.report.warnings || [];
  const warnBox = $("warnings");
  warnBox.hidden = warnings.length === 0;
  const list = $("warningList");
  list.replaceChildren();
  warnings.forEach((text) => list.append(el("li", null, text)));
}

function renderTabs() {
  const nav = $("tabs");
  nav.replaceChildren();
  for (const [name, table] of Object.entries(state.report.tables)) {
    const button = el("button", "tab", table.label || name);
    button.type = "button";
    button.dataset.tab = name;
    if (table.status !== "ok") button.classList.add("missing");
    if (name === state.tab) button.classList.add("active");
    button.addEventListener("click", () => selectTab(name));
    nav.append(button);
  }
  nav.append(el("span", "tab-sep"));
  for (const [key, label] of Object.entries(CREATOR_TABS)) {
    const button = el("button", "tab creator-tab", label);
    button.type = "button";
    button.dataset.tab = key;
    if (key === state.tab) button.classList.add("active");
    button.addEventListener("click", () => selectTab(key));
    nav.append(button);
  }
}

function columnsFor(name) {
  if (name === "goods") {
    return [
      { label: "ID", cls: "num", get: (row) => row.id },
      { label: "Nazwa", get: (row) => row.name || "—" },
      {
        label: "Grafika",
        get: (row) => (state.issueIds.has(row.id) && isGraphicsMissing(row.id) ? "brak" : "OK"),
      },
      { label: "landscapetype", cls: "mono", get: (row) => firstValue(row, "landscapetype") },
      {
        label: "atomicForProduction",
        cls: "mono",
        get: (row) => firstValue(row, "atomicForProduction"),
      },
      { label: "flagi", cls: "mono", get: (row) => flagSummary(row) },
    ];
  }
  if (name === "houses") {
    return [
      { label: "ID", cls: "num", get: (row) => row.id },
      { label: "Nazwa", get: (row) => row.name || "—" },
      { label: "Produkcja (dobra)", cls: "mono", get: (row) => listValues(row, "logicproduction") },
      { label: "Stock (wpisy)", cls: "num", get: (row) => (row.fields.logicstock || []).length },
      { label: "Zawody", cls: "num", get: (row) => (row.fields.logicworker || []).length },
    ];
  }
  return [
    { label: "ID", cls: "num", get: (row) => row.id },
    { label: "Nazwa", get: (row) => row.name || "—" },
    { label: "Pola", cls: "num", get: (row) => Object.keys(row.fields || {}).length },
  ];
}

function isGraphicsMissing(id) {
  return (state.report?.tables?.goods?.graphics?.missing || []).includes(id);
}

function visibleRows() {
  const query = state.query.trim().toLowerCase();
  return state.rows.filter((row) => {
    if (state.onlyIssues && !state.issueIds.has(row.id)) return false;
    if (!query) return true;
    const haystack = [row.id, row.name, JSON.stringify(row.fields || {})]
      .join(" ")
      .toLowerCase();
    return haystack.includes(query);
  });
}

function renderTable() {
  const table = $("dataTable");
  const thead = table.querySelector("thead");
  const tbody = table.querySelector("tbody");
  const columns = columnsFor(state.tab);
  thead.replaceChildren();
  tbody.replaceChildren();

  const headRow = el("tr");
  columns.forEach((column) => headRow.append(el("th", null, column.label)));
  thead.append(headRow);

  const rows = visibleRows();
  for (const row of rows) {
    const tr = el("tr");
    if (state.issueIds.has(row.id)) tr.classList.add("has-issue");
    for (const column of columns) {
      const value = column.get(row);
      tr.append(el("td", column.cls || null, value ?? ""));
    }
    tr.addEventListener("click", () => openDetail(row));
    tbody.append(tr);
  }

  $("rowCount").textContent = `${rows.length} / ${state.rows.length}`;
  $("empty").hidden = rows.length !== 0;
}

function renderFreeIds() {
  const table = state.report.tables[state.tab];
  const box = $("freeIds");
  const list = $("freeIdsList");
  const free = table?.free_ids || [];
  box.hidden = !free.length;
  list.replaceChildren();
  if (!free.length) return;
  const cap = 120;
  free.slice(0, cap).forEach((id) => list.append(el("span", "chip", id)));
  if (free.length > cap) list.append(el("span", "chip", `+${free.length - cap}`));
}

function openDetail(row) {
  $("detailTitle").textContent = `#${row.id ?? "?"} ${row.name || "(bez nazwy)"}`;
  const source = state.report?.tables?.[state.tab]?.source || "";
  $("detailSub").textContent = `linia ${row.line ?? "?"} • ${source}`;
  const body = $("detailBody");
  body.replaceChildren();
  const entries = Object.entries(row.fields || {}).sort(([a], [b]) => a.localeCompare(b));
  if (!entries.length) {
    body.append(el("p", "muted", "Rekord bez pól."));
  }
  for (const [key, values] of entries) {
    const field = el("div", "field");
    const rendered = values.map((tokens) => tokens.join(" ")).join("\n");
    field.append(el("div", "key", key), el("div", "val", rendered));
    body.append(field);
  }
  $("detail").showModal();
}

/* ---------- Pomocnicze: selecty, wiersze, palety ---------- */

function buildGoodSelect(defaultId, { includeNone = false, noneLabel = "(brak)" } = {}) {
  const sel = el("select");
  if (includeNone) sel.append(optionEl("0", noneLabel));
  const seen = new Set();
  for (const g of state.options?.goods || []) {
    if (seen.has(g.id)) continue;
    seen.add(g.id);
    sel.append(optionEl(g.id, `${g.id}: ${g.name || "(bez nazwy)"}`));
  }
  if (defaultId !== undefined && defaultId !== null) sel.value = String(defaultId);
  return sel;
}

function buildJobSelect(defaultId, { includeNone = false, noneLabel = "(brak)" } = {}) {
  const sel = el("select");
  if (includeNone) sel.append(optionEl("0", noneLabel));
  for (const j of state.options?.jobs || []) {
    sel.append(optionEl(j.id, `${j.id}: ${j.name || "(bez nazwy)"}`));
  }
  if (defaultId !== undefined && defaultId !== null) sel.value = String(defaultId);
  return sel;
}

function fillSelectWithOptions(select, items, { preserve = true, preferred = null } = {}) {
  const prev = preserve ? select.value : "";
  select.replaceChildren();
  for (const item of items) {
    select.append(optionEl(item.value, item.label, { disabled: !!item.disabled }));
  }
  if (prev && items.some((x) => String(x.value) === prev && !x.disabled)) {
    select.value = prev;
  } else if (preferred !== null && items.some((x) => String(x.value) === String(preferred) && !x.disabled)) {
    select.value = String(preferred);
  }
}

function addGoodInputRow(defaultId = 5) {
  const row = el("div", "row-item");
  const sel = buildGoodSelect(defaultId);
  const del = el("button", "btn btn-sm", "Usuń");
  del.type = "button";
  del.addEventListener("click", () => { row.remove(); invalidateGoodPreview(); });
  sel.addEventListener("change", invalidateGoodPreview);
  row.append(sel, del);
  $("goodInputsList").append(row);
  invalidateGoodPreview();
}

function addHouseWorkerRow(defaultJob = 56, defaultCount = 1) {
  const row = el("div", "row-item");
  const sel = buildJobSelect(defaultJob);
  const cnt = el("input");
  cnt.type = "number";
  cnt.min = "1";
  cnt.max = "99";
  cnt.value = String(defaultCount);
  cnt.title = "Liczba pracowników";
  const del = el("button", "btn btn-sm", "Usuń");
  del.type = "button";
  del.addEventListener("click", () => { row.remove(); invalidateHousePreview(); });
  sel.addEventListener("change", invalidateHousePreview);
  cnt.addEventListener("input", invalidateHousePreview);
  row.append(sel, cnt, del);
  $("houseWorkersList").append(row);
  invalidateHousePreview();
}

function addHouseProdRow(defaultGood = 66) {
  const row = el("div", "row-item");
  const sel = buildGoodSelect(defaultGood);
  const del = el("button", "btn btn-sm", "Usuń");
  del.type = "button";
  del.addEventListener("click", () => { row.remove(); invalidateHousePreview(); });
  sel.addEventListener("change", invalidateHousePreview);
  row.append(sel, del);
  $("houseProdsList").append(row);
  invalidateHousePreview();
}

function addHouseStockRow(defaultGood = 66, defaultCap = 15, defaultMode = 0) {
  const row = el("div", "row-item");
  const sel = buildGoodSelect(defaultGood);
  const cap = el("input");
  cap.type = "number";
  cap.min = "0";
  cap.max = "9999";
  cap.value = String(defaultCap);
  cap.title = "Pojemność magazynu";
  const mode = el("select");
  mode.append(
    optionEl("0", "0: wytwarzany (wyjście)"),
    optionEl("1", "1: przyjmowany (wejście / HQ)"),
  );
  mode.value = String(defaultMode);
  const del = el("button", "btn btn-sm", "Usuń");
  del.type = "button";
  del.addEventListener("click", () => { row.remove(); invalidateHousePreview(); });
  [sel, mode].forEach((n) => n.addEventListener("change", invalidateHousePreview));
  cap.addEventListener("input", invalidateHousePreview);
  row.append(sel, cap, mode, del);
  $("houseStocksList").append(row);
  invalidateHousePreview();
}

function drawPaletteCanvas(canvas, colors) {
  if (!canvas || !colors) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  const cellW = w / 256;
  for (let i = 0; i < Math.min(256, colors.length); i++) {
    const [r, g, b] = colors[i];
    ctx.fillStyle = `rgb(${r},${g},${b})`;
    ctx.fillRect(Math.floor(i * cellW), 0, Math.ceil(cellW), h);
  }
}

async function refreshPalettePreview(kind) {
  const isGood = kind === "goods";
  const file = $(isGood ? "goodSourcePcxSelect" : "houseSourcePcxSelect").value;
  if (!file) return;
  const color = $(isGood ? "goodHexColor" : "houseHexColor").value;
  const strength = $(isGood ? "goodStrength" : "houseStrength").value;
  const brightness = $(isGood ? "goodBrightness" : "houseBrightness").value;
  $(isGood ? "goodStrengthVal" : "houseStrengthVal").textContent = `${Math.round(Number(strength) * 100)}%`;
  $(isGood ? "goodBrightVal" : "houseBrightVal").textContent = Number(brightness).toFixed(2);
  try {
    const q = new URLSearchParams({ kind, file, color, strength, brightness });
    const data = await api(`/api/palette?${q.toString()}`);
    drawPaletteCanvas($(isGood ? "goodPalOrigCanvas" : "housePalOrigCanvas"), data.original);
    drawPaletteCanvas($(isGood ? "goodPalNewCanvas" : "housePalNewCanvas"), data.recolored);
  } catch {
    // podglad opcjonalny — nie blokuje formularza
  }
}

function extractDominantHexFromImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      try {
        const size = 48;
        const canvas = document.createElement("canvas");
        canvas.width = size;
        canvas.height = size;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0, size, size);
        const data = ctx.getImageData(0, 0, size, size).data;
        let rSum = 0, gSum = 0, bSum = 0, wSum = 0;
        for (let i = 0; i < data.length; i += 4) {
          const a = data[i + 3] / 255;
          if (a < 0.25) continue;
          const r = data[i], g = data[i + 1], b = data[i + 2];
          // Lekko faworyzujemy piksele o wyzszym nasyceniu, zeby biale tlo nie zagluszalo koloru.
          const maxC = Math.max(r, g, b);
          const minC = Math.min(r, g, b);
          const sat = maxC > 0 ? (maxC - minC) / maxC : 0;
          const weight = a * (0.25 + sat * 1.5);
          rSum += r * weight;
          gSum += g * weight;
          bSum += b * weight;
          wSum += weight;
        }
        URL.revokeObjectURL(url);
        if (wSum <= 0) return reject(new Error("Obrazek jest pusty lub przezroczysty."));
        const toHex = (v) => Math.max(0, Math.min(255, Math.round(v / wSum))).toString(16).padStart(2, "0");
        resolve(`#${toHex(rSum)}${toHex(gSum)}${toHex(bSum)}`);
      } catch (err) {
        URL.revokeObjectURL(url);
        reject(err);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("Nie udało się odczytać obrazka."));
    };
    img.src = url;
  });
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      const idx = result.indexOf(",");
      resolve(idx >= 0 ? result.slice(idx + 1) : result);
    };
    reader.onerror = () => reject(new Error("Nie udało się odczytać pliku .pcx."));
    reader.readAsDataURL(file);
  });
}

/* ---------- Wypełnianie list rozwijanych ---------- */

function syncGoodGfxUI() {
  const mode = $("goodGfxMode").value;
  $("goodExistingPalWrap").hidden = mode !== "existing";
  const custom = mode === "recolor" || mode === "upload" || mode === "sprite";
  $("goodCustomGfxBox").hidden = !custom;
  $("goodRecolorControls").hidden = mode !== "recolor";
  $("goodUploadControls").hidden = mode !== "upload";
  $("goodSpriteControls").hidden = mode !== "sprite";
  if (mode === "sprite") {
    const lt = $("goodLtSelect");
    if (lt.value !== "__new__") {
      lt.value = "__new__";
      syncGoodLtUI();
    }
  }
  if (mode === "recolor") refreshPalettePreview("goods");
}

function syncGoodLtUI() {
  const val = $("goodLtSelect").value;
  $("goodNewLtBox").hidden = val !== "__new__";
}

function syncHouseGfxUI() {
  const mode = $("houseGfxMode").value;
  $("houseExistingPalWrap").hidden = mode !== "existing";
  const custom = mode === "recolor" || mode === "upload" || mode === "sprite";
  $("houseCustomGfxBox").hidden = !custom;
  $("houseRecolorControls").hidden = mode !== "recolor";
  $("houseUploadControls").hidden = mode !== "upload";
  $("houseSpriteControls").hidden = mode !== "sprite";
  if (mode === "recolor") refreshPalettePreview("houses");
}

function syncGoodIdHint() {
  const sel = $("goodIdSelect");
  const entry = (state.options?.free_good_entries || []).find((x) => String(x.id) === sel.value);
  if (entry && entry.existing_name) {
    $("goodReplaceName").checked = true;
  }
}

function populateCreatorOptions() {
  const opts = state.options;
  if (!opts) return;
  $("goodBackupRoot").textContent = opts.backup_root || "—";
  $("houseBackupRoot").textContent = opts.backup_root || "—";
  const reg = opts.cnmx_registry || { count: 0, max: 32 };
  $("cnmxRegistryBadge").textContent = `cnmx_goods.ini: ${reg.count} / ${reg.max}`;

  // Dobre: wolne ID z informacja o istniejacej nazwie
  fillSelectWithOptions(
    $("goodIdSelect"),
    (opts.free_good_entries || []).map((e) => ({
      value: e.id,
      label: e.existing_name
        ? `${e.id} (uwaga: ma nazwę „${e.existing_name}”)`
        : `${e.id} (wolne${e.id > 66 ? ", >66 Phase 2" : ""})`,
    })),
    { preferred: (opts.free_good_ids || [])[0] ?? null },
  );

  fillSelectWithOptions(
    $("goodSourceSelect"),
    (opts.goods || []).map((g) => ({
      value: g.id,
      label: `${g.id}: ${g.name || "(bez nazwy)"}${g.duplicate ? " [duplikat — zablokowane]" : ""}`,
      disabled: g.duplicate,
    })),
    { preferred: 66 },
  );

  fillSelectWithOptions(
    $("goodCategorySelect"),
    [
      { value: "", label: "(brak wpisu w goodcategories.ini)" },
      ...(opts.categories || []).map((c) => ({ value: c.id, label: `${c.id}: ${c.label}` })),
    ],
  );

  fillSelectWithOptions(
    $("goodLtSelect"),
    [
      { value: "1", label: "1: void (brak sterty — tylko ≤ 66)" },
      { value: "__new__", label: "+ Utwórz nowy typ krajobrazu i stertę" },
      ...(opts.landscape_types || [])
        .filter((lt) => lt.id !== 1)
        .map((lt) => ({ value: lt.id, label: `${lt.id}: ${lt.name || "(bez nazwy)"}` })),
    ],
    { preferred: 1 },
  );

  fillSelectWithOptions(
    $("goodNewLtIdSelect"),
    (opts.free_landscape_ids || []).map((id) => ({ value: id, label: `${id} (wolny)` })),
  );

  fillSelectWithOptions(
    $("goodPileTemplateSelect"),
    (opts.pile_templates || []).map((p) => ({
      value: p.editname,
      label: `${p.editname} (paleta: ${p.palette || "?"})`,
    })),
    { preferred: "stone pile 01" },
  );

  fillSelectWithOptions(
    $("goodPaletteSelect"),
    [
      { value: "", label: "(brak palety)" },
      ...(opts.palettes || []).map((p) => ({ value: p, label: p })),
    ],
    { preferred: "good_stone" },
  );

  fillSelectWithOptions(
    $("goodCarryColorSelect"),
    (opts.carry_colors || []).map((c) => ({ value: c, label: c })),
    { preferred: "colors grey dark" },
  );

  fillSelectWithOptions(
    $("goodSourcePcxSelect"),
    (opts.good_pcx_files || []).map((f) => ({ value: f.name, label: f.name })),
    { preferred: "goods_stone.pcx" },
  );

  // Rejestr CNMX — listy z nazwami
  const jobItems = [
    { value: "0", label: "0: (brak)" },
    ...(opts.jobs || []).map((j) => ({ value: j.id, label: `${j.id}: ${j.name || "(bez nazwy)"}` })),
  ];
  const houseItems = [
    { value: "0", label: "0: (brak)" },
    ...(opts.houses || []).map((h) => ({ value: h.id, label: `${h.id}: ${h.name || "(bez nazwy)"}` })),
  ];
  const goodWithNone = [
    { value: "0", label: "0: (brak / pomiń)" },
    ...(opts.goods || []).map((g) => ({ value: g.id, label: `${g.id}: ${g.name || "(bez nazwy)"}` })),
  ];
  fillSelectWithOptions($("goodRegJobSelect"), jobItems, { preferred: 0 });
  fillSelectWithOptions($("goodRegHouseSelect"), houseItems, { preferred: 0 });
  fillSelectWithOptions($("goodRegCarryTypeSelect"), goodWithNone, { preferred: 0 });
  fillSelectWithOptions($("goodRegCarrySourceSelect"), goodWithNone, { preferred: 0 });
  fillSelectWithOptions(
    $("goodRegIconFallbackSelect"),
    (opts.goods || []).map((g) => ({ value: g.id, label: `${g.id}: ${g.name || "(bez nazwy)"}` })),
    { preferred: 3 },
  );

  // Budynki
  fillSelectWithOptions(
    $("houseIdSelect"),
    (opts.free_house_entries || []).map((e) => ({
      value: e.id,
      label: e.existing_name
        ? `${e.id} (uwaga: ma nazwę „${e.existing_name}”)`
        : `${e.id} (wolne)`,
    })),
    { preferred: (opts.free_house_ids || [])[0] ?? null },
  );

  fillSelectWithOptions(
    $("houseSourceSelect"),
    (opts.houses || []).map((h) => ({
      value: h.id,
      label: `${h.id}: ${h.name || "(bez nazwy)"}${h.single_level_gfx ? "" : " [wielopoziomowy — zablokowane]"}`,
      disabled: !h.single_level_gfx,
    })),
    { preferred: 57 },
  );

  fillSelectWithOptions(
    $("houseMainTypeSelect"),
    [
      { value: "", label: "(zachowaj z wzorca)" },
      ...(opts.logicmaintypes || []).map((m) => ({ value: m.id, label: `${m.id}: ${m.label}` })),
    ],
  );

  fillSelectWithOptions(
    $("houseExistingPalSelect"),
    (opts.house_palettes || []).map((p) => ({ value: p, label: p })),
    { preferred: "house02" },
  );

  fillSelectWithOptions(
    $("houseSourcePcxSelect"),
    (opts.house_pcx_files || []).map((f) => ({ value: f.name, label: f.name })),
    { preferred: "haus01.pcx" },
  );

  populateTemplates(opts.templates || {});

  syncGoodGfxUI();
  syncGoodLtUI();
  syncHouseGfxUI();
}

function populateTemplates(templates) {
  const goodBox = $("goodTemplateLinks");
  goodBox.replaceChildren();
  for (const p of templates.piles || []) {
    const a = el("a", "btn btn-sm", p.label);
    a.href = p.url;
    a.download = p.filename || "szablon.png";
    goodBox.append(a);
  }
  if (!(templates.piles || []).length) {
    goodBox.append(el("span", "muted small", "Brak szablonów stert (brak ls_goods.bmd)."));
  }

  const sel = $("houseTemplateSelect");
  const items = (templates.houses || []).map((h) => ({
    value: String(h.house_id),
    label: `${h.house_id}: ${h.name}`,
  }));
  fillSelectWithOptions(sel, items, { preferred: 57 });
  const syncLink = () => {
    const cur = (templates.houses || []).find((h) => String(h.house_id) === sel.value);
    const link = $("houseTemplateLink");
    if (cur) {
      link.href = cur.url;
      link.download = cur.filename || "szablon_budynek.png";
      link.classList.remove("disabled");
    } else {
      link.href = "#";
      link.classList.add("disabled");
    }
  };
  sel.onchange = syncLink;
  syncLink();
}

async function ensureOptions() {
  if (!state.options) {
    state.options = await api("/api/options");
  }
  populateCreatorOptions();
}

/* ---------- Budowa payloadów ---------- */

function readGoodPayload() {
  const f = $("goodForm").elements;
  const ltMode = $("goodLtSelect").value;
  const isNewLt = ltMode === "__new__";
  const landscapetype = isNewLt ? $("goodNewLtIdSelect").value : ltMode;

  let productionInputs = null;
  if (!$("goodInputsUseSource").checked) {
    productionInputs = Array.from($("goodInputsList").querySelectorAll("select")).map((s) =>
      Number(s.value),
    );
  }

  const gfxMode = $("goodGfxMode").value;
  const payload = {
    good_id: f.good_id.value,
    source_id: f.source_id.value,
    engine_name: f.engine_name.value,
    display_name_sg: f.display_name_sg.value,
    display_name_pl: f.display_name_pl.value,
    palette: gfxMode === "existing" ? f.palette.value : "",
    landscapetype,
    category: f.category.value,
    production_input_goods: productionInputs,
    atomic_for_production: f.atomic_for_production.value,
    is_input: f.is_input.checked,
    is_house: f.is_house.checked,
    is_map: f.is_map.checked,
    clear_harvest_fields: f.clear_harvest_fields.checked,
    register_landscape_map: f.register_landscape_map.checked || isNewLt,
    replace_name: f.replace_name.checked,
  };

  if (gfxMode === "recolor" || gfxMode === "upload" || gfxMode === "sprite") {
    payload.custom_graphic = {
      mode: gfxMode,
      palette_name: f.gfx_palette_name.value,
      human_palette_name: f.gfx_human_name.value,
      carry_color: f.gfx_carry_color.value,
      source_pcx: f.gfx_source_pcx.value,
      hex_color: f.gfx_hex_color.value,
      strength: f.gfx_strength.value,
      brightness: f.gfx_brightness.value,
      pcx_base64: gfxMode === "upload" ? state.goodUploadBase64 : null,
      sprite_pngs_base64: gfxMode === "sprite" ? state.goodSpriteBase64 : null,
      create_landscape: isNewLt,
      pile_template: f.pile_template.value,
      pile_editname: f.pile_editname.value,
    };
  }

  if (f.reg_enabled.checked) {
    payload.registry = {
      enabled: true,
      job: f.reg_job.value,
      house: f.reg_house.value,
      carry_type: f.reg_carry_type.value,
      carry_source: f.reg_carry_source.value,
      icon_fallback: f.reg_icon_fallback.value,
    };
  }
  return payload;
}

function readHousePayload() {
  const f = $("houseForm").elements;

  let workers = null;
  if (!$("houseWorkersUseSource").checked) {
    workers = Array.from($("houseWorkersList").querySelectorAll(".row-item")).map((row) => {
      const sel = row.querySelector("select");
      const cnt = row.querySelector('input[type="number"]');
      return [Number(sel.value), Number(cnt.value)];
    });
  }

  let productions = null;
  if (!$("houseProdsUseSource").checked) {
    productions = Array.from($("houseProdsList").querySelectorAll("select")).map((s) =>
      Number(s.value),
    );
  }

  let stocks = null;
  if (!$("houseStocksUseSource").checked) {
    stocks = Array.from($("houseStocksList").querySelectorAll(".row-item")).map((row) => {
      const sels = row.querySelectorAll("select");
      const cap = row.querySelector('input[type="number"]');
      return [Number(sels[0].value), Number(cap.value), Number(sels[1].value)];
    });
  }

  const payload = {
    house_id: f.house_id.value,
    source_id: f.source_id.value,
    debugname: f.debugname.value,
    display_name_sg: f.display_name_sg.value,
    display_name_pl: f.display_name_pl.value,
    edit_name: f.edit_name.value,
    logicmaintype: f.logicmaintype.value,
    workers,
    productions,
    stocks,
    replace_name: f.replace_name.checked,
  };

  const gfxMode = $("houseGfxMode").value;
  if (gfxMode === "existing") {
    payload.custom_graphic = {
      mode: "existing",
      palette_names: [f.house_existing_pal.value],
    };
  } else if (gfxMode === "recolor" || gfxMode === "upload" || gfxMode === "sprite") {
    payload.custom_graphic = {
      mode: gfxMode,
      palette_name: f.house_gfx_palette_name.value,
      source_pcx: f.house_source_pcx.value,
      hex_color: f.house_hex_color.value,
      strength: f.house_strength.value,
      brightness: f.house_brightness.value,
      pcx_base64: gfxMode === "upload" ? state.houseUploadBase64 : null,
      sprite_pngs_base64:
        gfxMode === "sprite" && state.houseSpriteBase64 ? [state.houseSpriteBase64] : null,
    };
  }
  return payload;
}

/* ---------- Wynik transakcji / diff ---------- */

function renderDiff(container, text) {
  const pre = el("pre", "diff-pre");
  for (const line of String(text || "").split("\n")) {
    let cls = "";
    if (line.startsWith("+++") || line.startsWith("---")) cls = "diff-hunk";
    else if (line.startsWith("+")) cls = "diff-add";
    else if (line.startsWith("-")) cls = "diff-del";
    else if (line.startsWith("@@")) cls = "diff-hunk";
    pre.append(el("div", cls, line));
  }
  container.append(pre);
}

function renderTxError(box, error) {
  box.hidden = false;
  box.className = "tx-result is-error";
  box.replaceChildren();
  box.append(el("strong", null, "Błąd walidacji / zapisu"));
  const data = error.payload || {};
  const list = data.errors && data.errors.length ? data.errors : [error.message];
  const ul = el("ul");
  list.forEach((msg) => ul.append(el("li", null, msg)));
  box.append(ul);
  if (data.warnings && data.warnings.length) {
    const wbox = el("div", "tx-warnings");
    wbox.append(el("strong", null, "Ostrzeżenia:"));
    const wul = el("ul");
    data.warnings.forEach((w) => wul.append(el("li", null, w)));
    wbox.append(wul);
    box.append(wbox);
  }
}

function renderTxSuccess(box, data, isWrite) {
  box.hidden = false;
  box.className = "tx-result " + (isWrite ? "is-ok" : "is-preview");
  box.replaceChildren();
  const title = isWrite
    ? `Zapisano (${data.status}) — backup: ${data.backup_dir || "—"}`
    : `Podgląd diff (${data.status}) — plików do zmiany: ${(data.changes || []).length}`;
  box.append(el("strong", null, title));

  if (data.warnings && data.warnings.length) {
    const wbox = el("div", "tx-warnings");
    wbox.append(el("strong", null, "Ostrzeżenia:"));
    const wul = el("ul");
    data.warnings.forEach((w) => wul.append(el("li", null, w)));
    wbox.append(wul);
    box.append(wbox);
  }

  for (const ch of data.changes || []) {
    const block = el("div", "diff-block");
    const tag = ch.is_new ? " [NOWY PLIK]" : "";
    block.append(el("div", "diff-head", `${ch.rel_path}${tag}  (${ch.old_size} B → ${ch.new_size} B)`));
    if (ch.diff) renderDiff(block, ch.diff);
    box.append(block);
  }
}

async function runGoodPreview() {
  const box = $("goodResult");
  invalidateGoodPreview();
  try {
    const payload = readGoodPayload();
    const data = await postJson("/api/goods/preview", payload);
    state.goodPreviewJson = JSON.stringify(payload);
    renderTxSuccess(box, data, false);
    $("goodApplyBtn").disabled = false;
  } catch (error) {
    renderTxError(box, error);
  }
}

async function runGoodApply() {
  const box = $("goodResult");
  const payload = readGoodPayload();
  if (JSON.stringify(payload) !== state.goodPreviewJson) {
    invalidateGoodPreview();
    renderTxError(box, new Error("Formularz zmienił się po podglądzie — kliknij ponownie 'Podgląd diff'."));
    return;
  }
  if (!window.confirm(`Zapisać nowe dobro #${payload.good_id} z backupem?`)) return;
  invalidateGoodPreview();
  try {
    const data = await postJson("/api/goods/apply", payload);
    state.options = null;
    renderTxSuccess(box, data, true);
    await loadReport();
    await ensureOptions();
  } catch (error) {
    renderTxError(box, error);
  }
}

async function runHousePreview() {
  const box = $("houseResult");
  invalidateHousePreview();
  try {
    const payload = readHousePayload();
    const data = await postJson("/api/houses/preview", payload);
    state.housePreviewJson = JSON.stringify(payload);
    renderTxSuccess(box, data, false);
    $("houseApplyBtn").disabled = false;
  } catch (error) {
    renderTxError(box, error);
  }
}

async function runHouseApply() {
  const box = $("houseResult");
  const payload = readHousePayload();
  if (JSON.stringify(payload) !== state.housePreviewJson) {
    invalidateHousePreview();
    renderTxError(box, new Error("Formularz zmienił się po podglądzie — kliknij ponownie 'Podgląd diff'."));
    return;
  }
  if (!window.confirm(`Zapisać nowy budynek #${payload.house_id} z backupem?`)) return;
  invalidateHousePreview();
  try {
    const data = await postJson("/api/houses/apply", payload);
    state.options = null;
    renderTxSuccess(box, data, true);
    await loadReport();
    await ensureOptions();
  } catch (error) {
    renderTxError(box, error);
  }
}

/* ---------- Nawigacja i zdarzenia ---------- */

async function selectTab(name) {
  state.tab = name;
  document.querySelectorAll(".tab").forEach((button) => {
    button.classList.toggle("active", button.dataset.tab === name);
  });

  const isGoodCreator = name === "__new_good__";
  const isHouseCreator = name === "__new_house__";
  $("tablePanel").hidden = isGoodCreator || isHouseCreator;
  $("goodCreatorPanel").hidden = !isGoodCreator;
  $("houseCreatorPanel").hidden = !isHouseCreator;

  if (isGoodCreator || isHouseCreator) {
    try {
      await ensureOptions();
    } catch (error) {
      const box = isGoodCreator ? $("goodResult") : $("houseResult");
      renderTxError(box, error);
    }
    return;
  }

  state.query = "";
  state.onlyIssues = false;
  $("search").value = "";
  $("onlyIssues").checked = false;

  const table = state.report.tables[name];
  $("tableTitle").textContent = table?.label || name;
  $("tableSource").textContent = table?.source || table?.error || "";
  state.issueIds = issueIdsFor(name);
  $("dataTable").querySelector("thead").replaceChildren();
  $("dataTable").querySelector("tbody").replaceChildren();

  if (table?.status !== "ok") {
    state.rows = [];
    $("tableSource").textContent = table?.error || "tabela niedostępna";
    renderFreeIds();
    renderTable();
    return;
  }

  try {
    const detail = await api(`/api/table?name=${encodeURIComponent(name)}`);
    state.rows = detail.rows || [];
  } catch (error) {
    state.rows = [];
    $("tableSource").textContent = `Błąd: ${error.message}`;
  }
  renderFreeIds();
  renderTable();
}

async function loadReport() {
  const report = await api("/api/report");
  state.report = report;
  $("version").textContent = report.version;
  $("gameDir").textContent = report.game_dir;
  $("generated").textContent = report.generated_at;
  renderCards();
  renderTabs();
}

async function refresh() {
  try {
    state.options = null;
    await loadReport();
    const keep =
      state.tab && (state.report.tables[state.tab] || CREATOR_TABS[state.tab]);
    await selectTab(keep ? state.tab : "goods");
  } catch (error) {
    $("tableTitle").textContent = "Błąd";
    $("tableSource").textContent = error.message;
  }
}

function bindEvents() {
  $("refresh").addEventListener("click", refresh);
  $("search").addEventListener("input", (event) => {
    state.query = event.target.value;
    renderTable();
  });
  $("onlyIssues").addEventListener("change", (event) => {
    state.onlyIssues = event.target.checked;
    renderTable();
  });

  // Dobro: widocznosc sekcji
  $("goodIdSelect").addEventListener("change", () => { syncGoodIdHint(); invalidateGoodPreview(); });
  $("goodLtSelect").addEventListener("change", () => { syncGoodLtUI(); invalidateGoodPreview(); });
  $("goodGfxMode").addEventListener("change", () => { syncGoodGfxUI(); invalidateGoodPreview(); });
  $("goodRegToggle").addEventListener("change", (e) => {
    $("goodRegFields").hidden = !e.target.checked;
    invalidateGoodPreview();
  });
  $("goodInputsUseSource").addEventListener("change", (e) => {
    $("goodInputsEditor").hidden = e.target.checked;
    if (!e.target.checked && $("goodInputsList").children.length === 0) addGoodInputRow(5);
    invalidateGoodPreview();
  });
  $("goodAddInputBtn").addEventListener("click", () => addGoodInputRow(5));

  // Dobro: podglad palety + pobieranie koloru z obrazka + upload PCX
  ["goodSourcePcxSelect", "goodHexColor", "goodStrength", "goodBrightness"].forEach((id) => {
    $(id).addEventListener("input", () => refreshPalettePreview("goods"));
    $(id).addEventListener("change", () => refreshPalettePreview("goods"));
  });
  $("goodPickFromImageBtn").addEventListener("click", () => $("goodColorFromImage").click());
  $("goodColorFromImage").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const hex = await extractDominantHexFromImage(file);
      $("goodHexColor").value = hex;
      invalidateGoodPreview();
      refreshPalettePreview("goods");
    } catch (err) {
      renderTxError($("goodResult"), err);
    }
    e.target.value = "";
  });
  $("goodPcxUpload").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) { state.goodUploadBase64 = null; $("goodPcxUploadInfo").textContent = "Nie wybrano pliku."; return; }
    try {
      state.goodUploadBase64 = await readFileAsBase64(file);
      $("goodPcxUploadInfo").textContent = `Wczytano: ${file.name} (${file.size} B)`;
      invalidateGoodPreview();
    } catch (err) {
      state.goodUploadBase64 = null;
      renderTxError($("goodResult"), err);
    }
  });
  $("goodSpriteFiles").addEventListener("change", async (e) => {
    const files = Array.from(e.target.files || []).slice(0, 5);
    state.goodSpriteBase64 = [];
    if (!files.length) {
      $("goodSpriteInfo").textContent = "Nie wybrano plików PNG.";
      invalidateGoodPreview();
      return;
    }
    try {
      const blobs = [];
      for (const file of files) blobs.push(await readFileAsBase64(file));
      state.goodSpriteBase64 = blobs;
      $("goodSpriteInfo").textContent =
        `Wczytano ${files.length} PNG: ` + files.map((f) => `${f.name} (${f.size} B)`).join(", ");
      invalidateGoodPreview();
    } catch (err) {
      state.goodSpriteBase64 = [];
      renderTxError($("goodResult"), err);
    }
  });

  // Budynek: widocznosc sekcji
  $("houseGfxMode").addEventListener("change", () => { syncHouseGfxUI(); invalidateHousePreview(); });
  $("houseWorkersUseSource").addEventListener("change", (e) => {
    $("houseWorkersEditor").hidden = e.target.checked;
    if (!e.target.checked && $("houseWorkersList").children.length === 0) addHouseWorkerRow(56, 1);
    invalidateHousePreview();
  });
  $("houseProdsUseSource").addEventListener("change", (e) => {
    $("houseProdsEditor").hidden = e.target.checked;
    if (!e.target.checked && $("houseProdsList").children.length === 0) addHouseProdRow(66);
    invalidateHousePreview();
  });
  $("houseStocksUseSource").addEventListener("change", (e) => {
    $("houseStocksEditor").hidden = e.target.checked;
    if (!e.target.checked && $("houseStocksList").children.length === 0) addHouseStockRow(66, 15, 0);
    invalidateHousePreview();
  });
  $("houseAddWorkerBtn").addEventListener("click", () => addHouseWorkerRow(56, 1));
  $("houseAddProdBtn").addEventListener("click", () => addHouseProdRow(66));
  $("houseAddStockBtn").addEventListener("click", () => addHouseStockRow(66, 15, 0));

  // Budynek: podglad palety + pobieranie koloru z obrazka + upload PCX
  ["houseSourcePcxSelect", "houseHexColor", "houseStrength", "houseBrightness"].forEach((id) => {
    $(id).addEventListener("input", () => refreshPalettePreview("houses"));
    $(id).addEventListener("change", () => refreshPalettePreview("houses"));
  });
  $("housePickFromImageBtn").addEventListener("click", () => $("houseColorFromImage").click());
  $("houseColorFromImage").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const hex = await extractDominantHexFromImage(file);
      $("houseHexColor").value = hex;
      invalidateHousePreview();
      refreshPalettePreview("houses");
    } catch (err) {
      renderTxError($("houseResult"), err);
    }
    e.target.value = "";
  });
  $("housePcxUpload").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) { state.houseUploadBase64 = null; $("housePcxUploadInfo").textContent = "Nie wybrano pliku."; return; }
    try {
      state.houseUploadBase64 = await readFileAsBase64(file);
      $("housePcxUploadInfo").textContent = `Wczytano: ${file.name} (${file.size} B)`;
      invalidateHousePreview();
    } catch (err) {
      state.houseUploadBase64 = null;
      renderTxError($("houseResult"), err);
    }
  });
  $("houseSpriteFile").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) {
      state.houseSpriteBase64 = null;
      $("houseSpriteInfo").textContent = "Nie wybrano pliku PNG.";
      invalidateHousePreview();
      return;
    }
    try {
      state.houseSpriteBase64 = await readFileAsBase64(file);
      $("houseSpriteInfo").textContent = `Wczytano: ${file.name} (${file.size} B)`;
      invalidateHousePreview();
    } catch (err) {
      state.houseSpriteBase64 = null;
      renderTxError($("houseResult"), err);
    }
  });

  // Reset podgladu przy zmianie pol
  $("goodForm").addEventListener("input", invalidateGoodPreview);
  $("goodForm").addEventListener("change", invalidateGoodPreview);
  $("houseForm").addEventListener("input", invalidateHousePreview);
  $("houseForm").addEventListener("change", invalidateHousePreview);

  // Akcje
  $("goodPreviewBtn").addEventListener("click", runGoodPreview);
  $("goodApplyBtn").addEventListener("click", runGoodApply);
  $("housePreviewBtn").addEventListener("click", runHousePreview);
  $("houseApplyBtn").addEventListener("click", runHouseApply);
}

bindEvents();
refresh();
