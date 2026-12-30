/* CNMX Toolkit — inwentarz i bezpieczne kreatory danych (M1/M2) */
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

function populateCreatorOptions() {
  const opts = state.options;
  if (!opts) return;
  $("goodBackupRoot").textContent = opts.backup_root || "—";
  $("houseBackupRoot").textContent = opts.backup_root || "—";
  const reg = opts.cnmx_registry || { count: 0, max: 32 };
  $("cnmxRegistryBadge").textContent = `cnmx_goods.ini: ${reg.count} / ${reg.max}`;

  const goodSource = $("goodSourceSelect");
  const prevGoodSource = goodSource.value;
  goodSource.replaceChildren();
  for (const g of opts.goods || []) {
    const opt = el("option", null, `${g.id}: ${g.name || "(bez nazwy)"}${g.duplicate ? " [duplikat]" : ""}`);
    opt.value = String(g.id);
    if (g.duplicate) opt.disabled = true;
    goodSource.append(opt);
  }
  if (prevGoodSource) goodSource.value = prevGoodSource;
  else if ((opts.goods || []).some((g) => g.id === 66)) goodSource.value = "66";

  const palSelect = $("goodPaletteSelect");
  const prevPal = palSelect.value;
  palSelect.replaceChildren();
  palSelect.append(Object.assign(el("option", null, "(brak palety)"), { value: "" }));
  for (const pal of opts.palettes || []) {
    const opt = el("option", null, pal);
    opt.value = pal;
    palSelect.append(opt);
  }
  if (prevPal) palSelect.value = prevPal;

  const houseSource = $("houseSourceSelect");
  const prevHouseSource = houseSource.value;
  houseSource.replaceChildren();
  for (const h of opts.houses || []) {
    const label = `${h.id}: ${h.name || "(bez nazwy)"}${h.single_level_gfx ? "" : " [wielopoziomowy]"}`;
    const opt = el("option", null, label);
    opt.value = String(h.id);
    if (!h.single_level_gfx) opt.disabled = true;
    houseSource.append(opt);
  }
  if (prevHouseSource) houseSource.value = prevHouseSource;
  else if ((opts.houses || []).some((h) => h.id === 57 && h.single_level_gfx)) houseSource.value = "57";

  const goodIdInput = $("goodForm").elements.good_id;
  if (!goodIdInput.value && (opts.free_good_ids || []).length) {
    goodIdInput.value = String(opts.free_good_ids[0]);
  }
  const houseIdInput = $("houseForm").elements.house_id;
  if (!houseIdInput.value && (opts.free_house_ids || []).length) {
    houseIdInput.value = String(opts.free_house_ids[0]);
  }
}

async function ensureOptions() {
  if (!state.options) {
    state.options = await api("/api/options");
  }
  populateCreatorOptions();
}

function readGoodPayload() {
  const f = $("goodForm").elements;
  const payload = {
    good_id: f.good_id.value,
    source_id: f.source_id.value,
    engine_name: f.engine_name.value,
    display_name_sg: f.display_name_sg.value,
    display_name_pl: f.display_name_pl.value,
    palette: f.palette.value,
    landscapetype: f.landscapetype.value,
    category: f.category.value,
    production_input_goods: f.production_input_goods.value.trim() || null,
    atomic_for_production: f.atomic_for_production.value,
    is_input: f.is_input.checked,
    is_house: f.is_house.checked,
    is_map: f.is_map.checked,
    clear_harvest_fields: f.clear_harvest_fields.checked,
    register_landscape_map: f.register_landscape_map.checked,
    replace_name: f.replace_name.checked,
  };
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
  return {
    house_id: f.house_id.value,
    source_id: f.source_id.value,
    debugname: f.debugname.value,
    display_name_sg: f.display_name_sg.value,
    display_name_pl: f.display_name_pl.value,
    edit_name: f.edit_name.value,
    logicmaintype: f.logicmaintype.value,
    productions: f.productions.value.trim() || null,
    workers: f.workers.value.trim() || null,
    stocks: f.stocks.value.trim() || null,
    replace_name: f.replace_name.checked,
  };
}

function renderDiff(container, text) {
  const pre = el("pre", "diff-pre");
  for (const line of String(text || "").split("\n")) {
    let cls = "";
    if (line.startsWith("+++") || line.startsWith("---")) cls = "diff-hunk";
    else if (line.startsWith("+")) cls = "diff-add";
    else if (line.startsWith("-")) cls = "diff-del";
    else if (line.startsWith("@@")) cls = "diff-hunk";
    const span = el("div", cls, line);
    pre.append(span);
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
    block.append(el("div", "diff-head", `${ch.rel_path}  (${ch.old_size} B → ${ch.new_size} B)`));
    if (ch.diff) renderDiff(block, ch.diff);
    box.append(block);
  }
}

async function runGoodPreview() {
  const box = $("goodResult");
  const applyBtn = $("goodApplyBtn");
  applyBtn.disabled = true;
  state.goodPreviewJson = null;
  try {
    const payload = readGoodPayload();
    const data = await postJson("/api/goods/preview", payload);
    state.goodPreviewJson = JSON.stringify(payload);
    renderTxSuccess(box, data, false);
    applyBtn.disabled = false;
  } catch (error) {
    renderTxError(box, error);
  }
}

async function runGoodApply() {
  const box = $("goodResult");
  const applyBtn = $("goodApplyBtn");
  const payload = readGoodPayload();
  if (JSON.stringify(payload) !== state.goodPreviewJson) {
    applyBtn.disabled = true;
    renderTxError(box, new Error("Formularz zmienił się po podglądzie — kliknij ponownie 'Podgląd diff'."));
    return;
  }
  if (!window.confirm(`Zapisać nowe dobro #${payload.good_id} z backupem?`)) return;
  applyBtn.disabled = true;
  try {
    const data = await postJson("/api/goods/apply", payload);
    state.goodPreviewJson = null;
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
  const applyBtn = $("houseApplyBtn");
  applyBtn.disabled = true;
  state.housePreviewJson = null;
  try {
    const payload = readHousePayload();
    const data = await postJson("/api/houses/preview", payload);
    state.housePreviewJson = JSON.stringify(payload);
    renderTxSuccess(box, data, false);
    applyBtn.disabled = false;
  } catch (error) {
    renderTxError(box, error);
  }
}

async function runHouseApply() {
  const box = $("houseResult");
  const applyBtn = $("houseApplyBtn");
  const payload = readHousePayload();
  if (JSON.stringify(payload) !== state.housePreviewJson) {
    applyBtn.disabled = true;
    renderTxError(box, new Error("Formularz zmienił się po podglądzie — kliknij ponownie 'Podgląd diff'."));
    return;
  }
  if (!window.confirm(`Zapisać nowy budynek #${payload.house_id} z backupem?`)) return;
  applyBtn.disabled = true;
  try {
    const data = await postJson("/api/houses/apply", payload);
    state.housePreviewJson = null;
    state.options = null;
    renderTxSuccess(box, data, true);
    await loadReport();
    await ensureOptions();
  } catch (error) {
    renderTxError(box, error);
  }
}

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
  $("goodRegToggle").addEventListener("change", (event) => {
    $("goodRegFields").hidden = !event.target.checked;
  });
  $("goodForm").addEventListener("input", () => {
    $("goodApplyBtn").disabled = true;
    state.goodPreviewJson = null;
  });
  $("goodForm").addEventListener("change", () => {
    $("goodApplyBtn").disabled = true;
    state.goodPreviewJson = null;
  });
  $("houseForm").addEventListener("input", () => {
    $("houseApplyBtn").disabled = true;
    state.housePreviewJson = null;
  });
  $("houseForm").addEventListener("change", () => {
    $("houseApplyBtn").disabled = true;
    state.housePreviewJson = null;
  });
  $("goodPreviewBtn").addEventListener("click", runGoodPreview);
  $("goodApplyBtn").addEventListener("click", runGoodApply);
  $("housePreviewBtn").addEventListener("click", runHousePreview);
  $("houseApplyBtn").addEventListener("click", runHouseApply);
}

bindEvents();
refresh();
