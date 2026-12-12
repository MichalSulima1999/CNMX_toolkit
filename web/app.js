/* CNMX Toolkit — M0 (read-only inventory) */
"use strict";

const state = {
  report: null,
  tab: null,
  rows: [],
  issueIds: new Set(),
  query: "",
  onlyIssues: false,
};

const $ = (id) => document.getElementById(id);

const FLAGS = [
  ["isInputGoodFlag", "wej"],
  ["isProducedInHouseFlag", "bud"],
  ["isProducedOnMapFlag", "mapa"],
];

async function api(path) {
  const res = await fetch(path, { cache: "no-store" });
  let data;
  try {
    data = await res.json();
  } catch {
    throw new Error(`HTTP ${res.status}`);
  }
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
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
    const haystack = [
      row.id,
      row.name,
      JSON.stringify(row.fields || {}),
    ]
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

async function selectTab(name) {
  state.tab = name;
  state.query = "";
  state.onlyIssues = false;
  $("search").value = "";
  $("onlyIssues").checked = false;
  document.querySelectorAll(".tab").forEach((button) => {
    button.classList.toggle("active", button.dataset.tab === name);
  });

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
    await loadReport();
    const tab = state.report.tables[state.tab] ? state.tab : "goods";
    await selectTab(tab);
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
}

bindEvents();
refresh();
