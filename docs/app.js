/* Dashboard dinamico completo bot_coche (compatible con modo local y GitHub Pages) */

const MODE = document.body.dataset.mode || "static";
const DATA_URL = document.body.dataset.url || "./data.json";
const LOCAL_PREFS_KEY = "bot_coche_user_prefs_v1";
const BUDGET_PREF_KEY = "bot_coche_budget_v1";

const ANDALUSIA = new Set([
  "malaga", "málaga", "cadiz", "cádiz", "sevilla", "cordoba", "córdoba",
  "granada", "huelva", "jaen", "jaén", "almeria", "almería"
]);

let rawPayload = null;
let allItems = [];
let filteredItems = [];
let activeBudget = "15k";
let currentTab = "ranking";
let viewMode = "cards";
let chartsVisible = true;
let compareIds = new Set();
let scanPoll = null;
let userPrefs = loadLocalPrefs();

const isInBudget = it => (activeBudget === "10k" ? it.score_10k != null : true);
const budgetPool = () => allItems.filter(isInBudget);
const itemScore = it => (activeBudget === "10k" && it.score_10k != null ? it.score_10k : (it.score || 0));
const itemIsExc = it => (activeBudget === "10k" ? !!it.is_exception_10k : !!it.is_exception);
const itemExcWorthy = it => (activeBudget === "10k" ? !!it.exception_worthy_10k : !!it.exception_worthy);
const itemExcReason = it => (activeBudget === "10k" ? (it.exception_reason_10k || "") : (it.exception_reason || ""));
const sliderMaxPrice = () => (activeBudget === "10k" ? 11500 : 17000);

function getInitialBudget() {
  const h = String(window.location.hash || "").toLowerCase();
  if (h === "#10k") return "10k";
  if (h === "#15k") return "15k";
  try {
    const saved = localStorage.getItem(BUDGET_PREF_KEY);
    if (saved === "10k" || saved === "15k") return saved;
  } catch (_) {}
  return "15k";
}

function setBudgetMode(mode, skipReload) {
  activeBudget = mode === "10k" ? "10k" : "15k";
  try {
    localStorage.setItem(BUDGET_PREF_KEY, activeBudget);
    if (window.location.hash !== `#${activeBudget}`) {
      history.replaceState(null, "", `#${activeBudget}`);
    }
  } catch (_) {}
  document.getElementById("btn-budget-15k")?.classList.toggle("active", activeBudget === "15k");
  document.getElementById("btn-budget-10k")?.classList.toggle("active", activeBudget === "10k");
  document.getElementById("budget10-guide")?.classList.toggle("hidden", activeBudget !== "10k");

  const sub = document.getElementById("header-sub");
  if (sub) {
    sub.textContent = activeBudget === "10k"
      ? "Automáticos · 5 plazas · Contado <10.000 € · <100.000 km · Cámara/Pantalla · Setenil / Ronda / Ronda–Málaga"
      : "Automáticos · 5 plazas · Contado <15.000 € · <100.000 km · Cámara/Pantalla · Setenil / Ronda / Ronda–Málaga";
  }
  const hint = document.getElementById("scatter-hint");
  if (hint) {
    hint.textContent = activeBudget === "10k"
      ? "Zona verde = objetivo (≤10.000 € y ≤100.000 km) · Haz clic en un punto para ver el coche"
      : "Zona verde = objetivo (≤15.000 € y ≤100.000 km) · Haz clic en un punto para ver el coche";
  }
  const rp = document.getElementById("r-price");
  if (rp) {
    const mx = sliderMaxPrice();
    rp.max = String(mx);
    rp.value = String(mx);
  }
  if (!skipReload) {
    populateDynamicSelects();
    applyFiltersAndRender();
  }
}

const fmtEur = v => (v == null ? "N/D" : Number(v).toLocaleString("es-ES") + " €");
const fmtKm = v => (v == null ? "N/D" : Number(v).toLocaleString("es-ES") + " km");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[c]));

function loadLocalPrefs() {
  try {
    const raw = localStorage.getItem(LOCAL_PREFS_KEY);
    if (raw) return JSON.parse(raw);
  } catch (_) {}
  return { statuses: {}, notes: {}, compare: [] };
}

function saveLocalPrefs() {
  try {
    userPrefs.compare = Array.from(compareIds);
    localStorage.setItem(LOCAL_PREFS_KEY, JSON.stringify(userPrefs));
  } catch (_) {}
}

function effectiveStatus(item) {
  if (MODE === "static" && userPrefs.statuses[item.id]) {
    return userPrefs.statuses[item.id];
  }
  return item.user_status || "active";
}

function effectiveNote(item) {
  if (MODE === "static" && Object.prototype.hasOwnProperty.call(userPrefs.notes, item.id)) {
    return userPrefs.notes[item.id];
  }
  return item.user_note || "";
}

function isAndalucia(item) {
  const p = String(item.province || item.city || "").toLowerCase();
  for (const ap of ANDALUSIA) {
    if (p.includes(ap)) return true;
  }
  return false;
}

function hasCriticalWarning(item) {
  return (item.warnings || []).some(w => String(w).includes("⚠️"));
}

function isNew24h(item) {
  if (!item.first_seen_at) return false;
  const dt = new Date(item.first_seen_at);
  return !isNaN(dt.getTime()) && (Date.now() - dt.getTime()) <= 24 * 3600 * 1000;
}

function isBaleares(item) {
  return String(item.province || "").toLowerCase().includes("baleares");
}

function estimatedSetenilPrice(item) {
  const base = item.effective_price;
  if (!base) return null;
  if (isBaleares(item)) return base + 750;
  if ((item.warnings || []).some(w => String(w).includes("Lejos de Setenil"))) return base + 550;
  return null;
}

function relativeTime(iso) {
  if (!iso) return "N/D";
  const dt = new Date(iso);
  if (isNaN(dt.getTime())) return iso;
  const mins = Math.max(0, Math.round((Date.now() - dt.getTime()) / 60000));
  if (mins < 2) return "Hace un momento";
  if (mins < 60) return `Hace ${mins} min`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `Hace ${hrs} h`;
  return dt.toLocaleString("es-ES", { dateStyle: "short", timeStyle: "short" });
}

async function loadAllData() {
  const sep = DATA_URL.includes("?") ? "&" : "?";
  const resp = await fetch(`${DATA_URL}${sep}_ts=${Date.now()}`, { cache: "no-store" });
  rawPayload = await resp.json();
  allItems = (rawPayload.items || []).map(it => ({
    ...it,
    _andalucia: isAndalucia(it),
    _critical: hasCriticalWarning(it),
    _new24: isNew24h(it),
    _baleares: isBaleares(it),
    _setenilEst: estimatedSetenilPrice(it),
  }));

  if (Array.isArray(userPrefs.compare) && compareIds.size === 0) {
    userPrefs.compare.forEach(id => compareIds.add(id));
  }

  populateDynamicSelects();
  renderHeaderAndSources();
  applyFiltersAndRender();
}

async function refreshStaticData() {
  const btn = document.getElementById("btn-refresh-static");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Actualizando...";
  }
  try {
    await loadAllData();
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "🔄 Actualizar datos";
    }
  }
}

function populateDynamicSelects() {
  const fillSelect = (id, labelAll, values) => {
    const sel = document.getElementById(id);
    const prev = sel.value;
    const sorted = Array.from(new Set(values.filter(Boolean))).sort((a, b) => a.localeCompare(b, "es"));
    sel.innerHTML = `<option value="">${labelAll}</option>` + sorted.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
    if (sorted.includes(prev)) sel.value = prev;
  };
  const pool = budgetPool();
  fillSelect("f-make", "Todas las marcas", pool.map(i => i.make));
  fillSelect("f-fuel", "Todos los combustibles", pool.map(i => i.fuel));
  fillSelect("f-province", "Todas las provincias", pool.map(i => i.province));
  fillSelect("f-source", "Todas las plataformas", pool.map(i => i.source));
}

function renderHeaderAndSources() {
  const upd = document.getElementById("updated-pill");
  const stamp = rawPayload.last_scan_at || rawPayload.generated_at || (rawPayload.stats || {}).last_seen_at;
  upd.textContent = `Actualizado: ${relativeTime(stamp)}`;
  upd.title = stamp || "";

  if (MODE === "local") {
    const tg = document.getElementById("tg-status");
    if (tg) {
      tg.textContent = rawPayload.telegram_configured ? "Telegram: activo ✅" : "Telegram: sin configurar";
      tg.className = "pill " + (rawPayload.telegram_configured ? "ok" : "");
    }
    const btnScan = document.getElementById("btn-scan");
    if (btnScan) {
      btnScan.disabled = !!rawPayload.is_scanning;
      btnScan.textContent = rawPayload.is_scanning ? "⏳ Escaneando..." : "🔄 Buscar ahora";
    }
    if (rawPayload.is_scanning && !scanPoll) {
      scanPoll = setInterval(loadAllData, 3500);
    } else if (!rawPayload.is_scanning && scanPoll) {
      clearInterval(scanPoll);
      scanPoll = null;
    }
  }

  const sb = document.getElementById("sources-bar");
  const selectedSource = document.getElementById("f-source").value;
  const runs = rawPayload.sources || [];
  sb.innerHTML = `<span class="pill">Fuentes (${runs.length}):</span>` + runs.map(s => {
    const sel = selectedSource === s.source ? "selected" : "";
    return `<button class="src-chip ${s.status === 'ok' ? 'ok' : 'err'} ${sel}" title="${esc(s.error_message || 'Clic para filtrar')}" onclick="toggleSourceFilter('${esc(s.source)}')">${esc(s.source)}: ${s.found_count} (+${s.new_count})</button>`;
  }).join("");
}

function toggleSourceFilter(src) {
  const sel = document.getElementById("f-source");
  sel.value = sel.value === src ? "" : src;
  renderHeaderAndSources();
  applyFiltersAndRender();
}

function updateTabCounts() {
  const activeAll = allItems.filter(i => effectiveStatus(i) !== "discarded");
  const b15El = document.getElementById("cnt-b15");
  const b10El = document.getElementById("cnt-b10");
  if (b15El) b15El.textContent = activeAll.filter(i => !i.is_exception || i.exception_worthy).length;
  if (b10El) b10El.textContent = activeAll.filter(i => i.score_10k != null && (!i.is_exception_10k || i.exception_worthy_10k)).length;

  const active = budgetPool().filter(i => effectiveStatus(i) !== "discarded");
  document.getElementById("cnt-ranking").textContent = active.filter(i => !itemIsExc(i) || itemExcWorthy(i)).length;
  document.getElementById("cnt-all").textContent = active.length;
  document.getElementById("cnt-new24").textContent = active.filter(i => i._new24).length;
  document.getElementById("cnt-budget").textContent = active.filter(i => !itemIsExc(i)).length;
  document.getElementById("cnt-exceptions").textContent = active.filter(i => itemIsExc(i)).length;
  document.getElementById("cnt-andalucia").textContent = active.filter(i => i._andalucia).length;
  document.getElementById("cnt-drops").textContent = active.filter(i => (i.price_drop_eur || 0) > 0).length;
  document.getElementById("cnt-favorites").textContent = budgetPool().filter(i => effectiveStatus(i) === "favorite").length;
  document.getElementById("cnt-compare").textContent = compareIds.size;
  document.getElementById("cnt-discarded").textContent = budgetPool().filter(i => effectiveStatus(i) === "discarded").length;
}

function getSliderValues() {
  return {
    maxPrice: Number(document.getElementById("r-price").value),
    maxKm: Number(document.getElementById("r-km").value),
    minYear: Number(document.getElementById("r-year").value),
    minScore: Number(document.getElementById("r-score").value),
  };
}

function syncSliderLabels() {
  const v = getSliderValues();
  const mxP = sliderMaxPrice();
  document.getElementById("lbl-price").textContent = v.maxPrice >= mxP ? `Sin tope (${fmtEur(mxP)})` : fmtEur(v.maxPrice);
  document.getElementById("lbl-km").textContent = v.maxKm >= 130000 ? "Sin tope (130.000 km)" : fmtKm(v.maxKm);
  document.getElementById("lbl-year").textContent = String(v.minYear);
  document.getElementById("lbl-score").textContent = `${v.minScore} pts`;
}

function applyFiltersAndRender() {
  syncSliderLabels();
  updateTabCounts();

  const sl = getSliderValues();
  const q = document.getElementById("f-q").value.trim().toLowerCase();
  const make = document.getElementById("f-make").value;
  const fuel = document.getElementById("f-fuel").value;
  const dgt = document.getElementById("f-dgt").value;
  const prov = document.getElementById("f-province").value;
  const source = document.getElementById("f-source").value;
  const seller = document.getElementById("f-seller").value;
  const peninsulaOnly = document.getElementById("f-peninsula").checked;
  const cashOnly = document.getElementById("f-cash").checked;
  const camOnly = document.getElementById("f-cam").checked;
  const scrOnly = document.getElementById("f-scr").checked;
  const ecoOnly = document.getElementById("f-eco").checked;
  const safeOnly = document.getElementById("f-safe").checked;
  const highRelOnly = !!document.getElementById("f-highrel")?.checked;
  const sortMode = document.getElementById("f-sort").value;

  filteredItems = allItems.filter(item => {
    const st = effectiveStatus(item);
    if (currentTab === "compare") {
      if (!compareIds.has(item.id)) return false;
    } else {
      if (!isInBudget(item)) return false;
      if (currentTab === "discarded") {
        if (st !== "discarded") return false;
      } else {
        if (st === "discarded") return false;
      }
    }

    if (currentTab === "ranking" && itemIsExc(item) && !itemExcWorthy(item)) return false;
    if (currentTab === "new24" && !item._new24) return false;
    if (currentTab === "budget" && itemIsExc(item)) return false;
    if (currentTab === "exceptions" && !itemIsExc(item)) return false;
    if (currentTab === "andalucia" && !item._andalucia) return false;
    if (currentTab === "drops" && !(item.price_drop_eur > 0)) return false;
    if (currentTab === "favorites" && st !== "favorite") return false;

    if (sl.maxPrice < sliderMaxPrice() && (item.effective_price || 999999) > sl.maxPrice) return false;
    if (sl.maxKm < 130000 && item.km != null && item.km > sl.maxKm) return false;
    if (sl.minYear > 2014 && item.year != null && item.year < sl.minYear) return false;
    if (sl.minScore > 0 && itemScore(item) < sl.minScore) return false;

    if (make && item.make !== make) return false;
    if (fuel && item.fuel !== fuel) return false;
    if (dgt && item.dgt_label !== dgt) return false;
    if (prov && item.province !== prov) return false;
    if (source && item.source !== source) return false;
    if (seller && item.seller_type !== seller) return false;

    if (peninsulaOnly && item._baleares) return false;
    if (cashOnly && item.price_is_financed_only) return false;
    if (camOnly && !item.has_camera) return false;
    if (scrOnly && !item.has_screen) return false;
    if (ecoOnly && !["ECO", "0"].includes(item.dgt_label)) return false;
    if (safeOnly && item._critical) return false;
    if (highRelOnly && (item.score_breakdown?.fiabilidad || 0) < 9) return false;

    if (q) {
      const hay = `${item.title} ${item.make} ${item.model} ${item.version} ${item.city} ${item.province} ${item.seller_name} ${item.description}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  filteredItems.sort((a, b) => {
    if (sortMode === "price_asc") return (a.effective_price || 999999) - (b.effective_price || 999999);
    if (sortMode === "price_desc") return (b.effective_price || 0) - (a.effective_price || 0);
    if (sortMode === "km_asc") return (a.km ?? 999999) - (b.km ?? 999999);
    if (sortMode === "year_desc") return (b.year || 0) - (a.year || 0);
    if (sortMode === "andalucia") return ((b.score_breakdown?.ubicacion || 0) - (a.score_breakdown?.ubicacion || 0)) || (itemScore(b) - itemScore(a));
    if (sortMode === "drop_desc") return (b.price_drop_eur || 0) - (a.price_drop_eur || 0) || (itemScore(b) - itemScore(a));
    if (sortMode === "newest") return String(b.first_seen_at || "").localeCompare(String(a.first_seen_at || ""));
    return (itemScore(b) - itemScore(a)) || ((a.effective_price || 999999) - (b.effective_price || 999999));
  });

  renderKpis();
  if (chartsVisible) renderCharts();
  renderMainView();
}

function renderKpis() {
  const n = filteredItems.length;
  const poolLen = budgetPool().length;
  document.getElementById("kpi-shown").textContent = `${n} / ${poolLen}`;
  if (!n) {
    document.getElementById("kpi-best").textContent = "-";
    document.getElementById("kpi-avg-price").textContent = "-";
    document.getElementById("kpi-avg-km").textContent = "-";
    document.getElementById("kpi-and").textContent = "0";
    document.getElementById("kpi-eq").textContent = "0";
    return;
  }
  const best = Math.max(...filteredItems.map(i => itemScore(i)));
  const prices = filteredItems.map(i => i.effective_price).filter(Boolean);
  const kms = filteredItems.map(i => i.km).filter(v => v != null);
  const avgP = prices.length ? Math.round(prices.reduce((a, b) => a + b, 0) / prices.length) : null;
  const avgKm = kms.length ? Math.round(kms.reduce((a, b) => a + b, 0) / kms.length) : null;

  document.getElementById("kpi-best").textContent = `${best}/100`;
  document.getElementById("kpi-avg-price").textContent = fmtEur(avgP);
  document.getElementById("kpi-avg-km").textContent = fmtKm(avgKm);
  document.getElementById("kpi-and").textContent = String(filteredItems.filter(i => i._andalucia).length);
  document.getElementById("kpi-eq").textContent = String(filteredItems.filter(i => (i.score_breakdown?.fiabilidad || 0) >= 9).length);
}

function renderCharts() {
  renderScatterChart();
  renderBarGroup("fuel-chart", filteredItems.map(i => `${i.fuel || "N/D"} (${i.dgt_label || "?"})`));
  renderBarGroup("make-chart", filteredItems.map(i => i.make || "Otra"));
}

function renderBarGroup(elId, values) {
  const el = document.getElementById(elId);
  const counts = {};
  values.forEach(v => { counts[v] = (counts[v] || 0) + 1; });
  const top = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 6);
  const max = top.length ? top[0][1] : 1;
  el.innerHTML = top.length ? top.map(([k, v]) => `
    <div class="bar-row">
      <span title="${esc(k)}" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(k)}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${Math.round((v / max) * 100)}%"></div></div>
      <span style="text-align:right;color:var(--muted);">${v}</span>
    </div>
  `).join("") : `<div class="muted-sm">Sin datos</div>`;
}

function renderScatterChart() {
  const wrap = document.getElementById("scatter-wrap");
  const pts = filteredItems.filter(i => i.effective_price && i.km != null);
  if (!pts.length) {
    wrap.innerHTML = `<div class="muted-sm">No hay coches con precio y km para graficar con estos filtros.</div>`;
    return;
  }
  const W = 640, H = 220, padL = 52, padR = 14, padT = 14, padB = 28;
  const maxP = activeBudget === "10k" ? 12000 : 17500, minP = 4000, maxK = 135000;
  const targetP = activeBudget === "10k" ? 10000 : 15000;
  const xOf = km => padL + (Math.min(maxK, Math.max(0, km)) / maxK) * (W - padL - padR);
  const yOf = p => padT + (1 - (Math.min(maxP, Math.max(minP, p)) - minP) / (maxP - minP)) * (H - padT - padB);

  const zx = xOf(0), zy = yOf(targetP), zw = xOf(100000) - zx, zh = yOf(minP) - zy;
  const circles = pts.slice(0, 220).map(it => {
    const cx = xOf(it.km).toFixed(1), cy = yOf(it.effective_price).toFixed(1);
    const sc = itemScore(it);
    const fill = itemIsExc(it) ? "#f59e0b" : (sc >= 74 ? "#22c55e" : "#38bdf8");
    const r = sc >= 74 ? 5.2 : 4.1;
    return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${fill}" fill-opacity="0.86" stroke="#080d1a" stroke-width="1" style="cursor:pointer" data-id="${it.id}"/>`;
  }).join("");

  wrap.innerHTML = `
    <div id="scatter-tip" class="scatter-tooltip"></div>
    <svg class="scatter-svg" viewBox="0 0 ${W} ${H}">
      <rect x="${zx}" y="${zy}" width="${zw}" height="${zh}" fill="rgba(34,197,94,0.09)" stroke="rgba(34,197,94,0.35)" stroke-dasharray="4 3"/>
      <line x1="${padL}" y1="${yOf(targetP)}" x2="${W - padR}" y2="${yOf(targetP)}" stroke="#334155" stroke-dasharray="3 3"/>
      <line x1="${xOf(100000)}" y1="${padT}" x2="${xOf(100000)}" y2="${H - padB}" stroke="#334155" stroke-dasharray="3 3"/>
      <text x="6" y="${yOf(targetP) + 4}" fill="#94a3b8" font-size="10">${activeBudget === "10k" ? "10.000€" : "15.000€"}</text>
      <text x="6" y="${yOf(activeBudget === "10k" ? 7500 : 10000) + 4}" fill="#94a3b8" font-size="10">${activeBudget === "10k" ? "7.500€" : "10.000€"}</text>
      <text x="${xOf(50000) - 16}" y="${H - 8}" fill="#94a3b8" font-size="10">50k km</text>
      <text x="${xOf(100000) - 18}" y="${H - 8}" fill="#94a3b8" font-size="10">100k km</text>
      ${circles}
    </svg>
  `;

  const tip = document.getElementById("scatter-tip");
  wrap.querySelectorAll("circle").forEach(c => {
    const id = Number(c.dataset.id);
    const it = allItems.find(x => x.id === id);
    if (!it) return;
    c.addEventListener("mouseenter", e => {
      tip.innerHTML = `<strong>${esc(it.title)}</strong><br/>🏆 ${itemScore(it)}/100 · ${fmtEur(it.effective_price)} · ${fmtKm(it.km)}<br/>📍 ${esc(it.province || "España")}`;
      tip.style.display = "block";
      const rect = wrap.getBoundingClientRect();
      tip.style.left = Math.min(rect.width - 210, Math.max(8, e.clientX - rect.left + 10)) + "px";
      tip.style.top = Math.max(4, e.clientY - rect.top - 55) + "px";
    });
    c.addEventListener("mouseleave", () => { tip.style.display = "none"; });
    c.addEventListener("click", () => openModal(id));
  });
}

function renderMainView() {
  const root = document.getElementById("listings-root");
  if (currentTab === "compare") {
    renderCompareView(root);
    return;
  }
  if (!filteredItems.length) {
    root.innerHTML = `<div class="empty">Ningún coche cumple todos los filtros actuales. Prueba a ampliar el presupuesto/km o pulsa <b>↺ Limpiar filtros</b>.</div>`;
    return;
  }
  if (viewMode === "table") {
    renderTableView(root);
    return;
  }
  renderCardsView(root);
}

function renderCardsView(root) {
  root.innerHTML = filteredItems.map((c, idx) => {
    const st = effectiveStatus(c);
    const note = effectiveNote(c);
    const isFav = st === "favorite";
    const isDisc = st === "discarded";
    const isCmp = compareIds.has(c.id);
    const sc = itemScore(c);
    const isExc = itemIsExc(c);
    const excReason = itemExcReason(c);
    const scoreCls = sc >= 76 ? "score-hi" : (sc >= 60 ? "score-mid" : "score-lo");
    const imgHtml = c.image_url ? `<img src="${esc(c.image_url)}" alt="${esc(c.title)}" loading="lazy"/>` : `<div class="no-img">🚗</div>`;
    const eqText = (c.equipment_tags && c.equipment_tags.length)
      ? c.equipment_tags.join(" · ")
      : (c.equipment_status === "probable" ? "Equipo probable" : "Sin confirmar");
    const eqCls = c.equipment_status === "confirmado" ? "badge-green" : (c.equipment_status === "probable" ? "badge-amber" : "");
    const finSub = c.price_is_financed_only
      ? `<div class="price-sub">⚠️ Solo financiado (est. ~${fmtEur(Math.round(c.effective_price * 1.12))})</div>`
      : (c.price_financed && c.price_cash ? `<div class="price-sub">💵 Contado (financiado: ${fmtEur(c.price_financed)})</div>` : `<div class="price-sub">💵 Al contado</div>`);
    const setenilSub = c._setenilEst ? `<div class="price-sub" style="color:#fde68a;">≈ ${fmtEur(c._setenilEst)} puesto en Setenil</div>` : "";
    const newBadge = c._new24 ? `<span class="badge badge-green">🆕 Nuevo 24h</span>` : "";
    const excBadge = isExc ? `<span class="badge badge-amber">⭐ Excepción (${esc(excReason)})</span>` : "";
    const dropBadge = c.price_drop_eur > 0 ? `<span class="badge badge-green">📉 Baja -${fmtEur(c.price_drop_eur)}</span>` : "";
    const dgtBadge = c.dgt_label ? `<span class="badge">🏷 Etiqueta ${esc(c.dgt_label)}</span>` : "";
    const bd = c.score_breakdown || {};
    const relVal = bd.fiabilidad ?? 0;
    const relBadge = `<span class="badge ${relVal >= 9 ? 'badge-shield' : ''}">🛡️ Fiabilidad ${relVal}/12</span>`;
    const freshBadge = c.last_seen_at ? `<span class="badge fresh-pill">🕒 Verificado ${esc(relativeTime(c.last_seen_at))}</span>` : "";
    const alts = (c.alt_urls || []).map(a => `<a class="badge" href="${esc(a.url)}" target="_blank" rel="noopener">También en ${esc(a.source)}</a>`).join("");

    const bdItems = [
      ["Valor", bd.valor ?? 0, 25],
      ["Km", bd.kilometraje ?? 0, 18],
      ["Setenil/Málaga", bd.perfil_uso ?? 0, 22],
      ["Equipo", bd.equipamiento ?? 0, 15],
      ["Fiabilidad", bd.fiabilidad ?? 0, 12],
      ["Zona", bd.ubicacion ?? 0, 8],
    ].map(([lbl, val, max]) => `
      <div class="bd-item">
        <div class="bd-top"><span>${lbl}</span><strong>${val}/${max}</strong></div>
        <div class="bd-bar"><div style="width:${Math.round((val / max) * 100)}%"></div></div>
      </div>
    `).join("");

    const prosHtml = (c.pros && c.pros.length) ? `<div class="pros">✅ ${c.pros.map(esc).join(" · ")}</div>` : "";
    const warnsHtml = (c.warnings && c.warnings.length) ? `<div class="warns">⚠️ ${c.warnings.map(esc).join(" · ")}</div>` : "";

    return `
      <article class="card ${isExc ? 'is-exception' : ''}">
        <div class="thumb" onclick="openModal(${c.id})">
          ${imgHtml}
          <span class="rank-badge ${idx < 3 ? 'rank-gold' : ''}">#${idx + 1}</span>
          <span class="score-badge ${scoreCls}">${sc} pts</span>
        </div>
        <div>
          <div class="card-head">
            <h3 class="card-title"><a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.title)}</a></h3>
            <div class="price-box">
              <div class="price-main">${fmtEur(c.effective_price)}</div>
              ${finSub}${setenilSub}
            </div>
          </div>
          <div class="meta">
            📅 ${c.year || "N/D"} · 🛣 ${fmtKm(c.km)} · ⛽ ${esc(c.fuel || "N/D")}${c.power_hp ? ` (${c.power_hp} CV)` : ""} · 📍 ${esc([c.city, c.province].filter(Boolean).join(", ") || "España")} · 🏢 ${esc(c.source)} (${esc(c.seller_type)})
          </div>
          <div class="badges">
            <span class="badge ${eqCls}">📷 ${esc(eqText)}</span>
            ${relBadge}${freshBadge}${newBadge}${dgtBadge}${excBadge}${dropBadge}${alts}
          </div>
          <div class="breakdown-bars">${bdItems}</div>
          ${prosHtml}${warnsHtml}
          <div class="card-foot">
            <div class="note-box">
              <input class="input" id="note-${c.id}" value="${esc(note)}" placeholder="Nota personal (ej. llamado, consultar recall)..."/>
              <button class="btn btn-sm" onclick="saveNote(${c.id})">Guardar</button>
            </div>
            <div class="actions">
              <button class="btn btn-sm" onclick="openModal(${c.id})">🔍 Detalle y cuota</button>
              <a class="btn btn-sm" href="${esc(c.url)}" target="_blank" rel="noopener">Abrir ↗</a>
              <button class="btn btn-sm btn-cmp ${isCmp ? 'active' : ''}" onclick="toggleCompare(${c.id})">${isCmp ? '⚖️ Comparando' : '⚖️ Comparar'}</button>
              <button class="btn btn-sm btn-fav ${isFav ? 'active' : ''}" onclick="setStatus(${c.id}, '${isFav ? 'active' : 'favorite'}')">${isFav ? '★ Favorito' : '☆ Favorito'}</button>
              <button class="btn btn-sm btn-del" onclick="setStatus(${c.id}, '${isDisc ? 'active' : 'discarded'}')">${isDisc ? '↩ Restaurar' : '✕ Descartar'}</button>
            </div>
          </div>
        </div>
      </article>
    `;
  }).join("");
}

function renderTableView(root) {
  root.innerHTML = `
    <div class="table-wrap">
      <table class="data-table">
        <thead>
          <tr>
            <th>#</th><th>Pts</th><th>Vehículo</th><th>Precio contado</th><th>Km</th><th>Año</th>
            <th>Motor / DGT</th><th>Equipo</th><th>Ubicación</th><th>Fuente</th><th>Acciones</th>
          </tr>
        </thead>
        <tbody>
          ${filteredItems.map((c, idx) => {
            const st = effectiveStatus(c);
            const isFav = st === "favorite";
            const isCmp = compareIds.has(c.id);
            const sc = itemScore(c);
            const isExc = itemIsExc(c);
            return `
              <tr>
                <td><strong>#${idx + 1}</strong></td>
                <td><span class="pill ${sc >= 76 ? 'ok' : ''}">${sc}</span></td>
                <td><a href="${esc(c.url)}" target="_blank" rel="noopener" style="color:#f8fafc;font-weight:600;text-decoration:none;">${esc(c.title)}</a>${isExc ? ' <span class="badge badge-amber">⭐</span>' : ''}</td>
                <td><strong>${fmtEur(c.effective_price)}</strong>${c.price_is_financed_only ? '<br/><span class="muted-sm">⚠️ financiado</span>' : ''}</td>
                <td>${fmtKm(c.km)}</td>
                <td>${c.year || "N/D"}</td>
                <td>${esc(c.fuel || "-")} ${c.power_hp ? c.power_hp + "CV" : ""} · ${esc(c.dgt_label || "-")}</td>
                <td>${esc((c.equipment_tags || []).join(", ") || c.equipment_status)}</td>
                <td>${esc(c.province || c.city || "España")}</td>
                <td>${esc(c.source)}</td>
                <td style="white-space:nowrap;">
                  <button class="btn btn-sm" onclick="openModal(${c.id})">🔍</button>
                  <button class="btn btn-sm btn-cmp ${isCmp ? 'active' : ''}" onclick="toggleCompare(${c.id})">⚖️</button>
                  <button class="btn btn-sm btn-fav ${isFav ? 'active' : ''}" onclick="setStatus(${c.id}, '${isFav ? 'active' : 'favorite'}')">★</button>
                  <button class="btn btn-sm btn-del" onclick="setStatus(${c.id}, '${st === 'discarded' ? 'active' : 'discarded'}')">✕</button>
                </td>
              </tr>
            `;
          }).join("")}
        </tbody>
      </table>
    </div>
  `;
}

function renderCompareView(root) {
  if (!filteredItems.length) {
    root.innerHTML = `<div class="empty">Pulsa <b>⚖️ Comparar</b> en 2 a 4 coches del ranking para verlos lado a lado aquí.</div>`;
    return;
  }
  const cols = filteredItems.slice(0, 4);
  const rows = [
    ["Vehículo", c => `<a href="${esc(c.url)}" target="_blank" rel="noopener" style="color:#38bdf8;font-weight:700;">${esc(c.title)}</a>`],
    ["Puntuación", c => `<strong>🏆 ${itemScore(c)}/100</strong>`],
    ["Precio Contado", c => `<strong>${fmtEur(c.effective_price)}</strong>` + (c.price_financed ? ` (financiado: ${fmtEur(c.price_financed)})` : "") + (c._setenilEst ? `<br/><span class="muted-sm">≈ ${fmtEur(c._setenilEst)} puesto en Setenil</span>` : "")],
    ["Kilómetros", c => fmtKm(c.km)],
    ["Año", c => c.year || "N/D"],
    ["Motor / CV / DGT", c => `${esc(c.fuel || "-")} · ${c.power_hp || "?"} CV · Etiqueta ${esc(c.dgt_label || "?")}`],
    ["Ubicación", c => `${esc([c.city, c.province].filter(Boolean).join(", ") || "España")} (${c.score_breakdown?.ubicacion || 0}/8 pts)`],
    ["Equipamiento", c => esc((c.equipment_tags || []).join(", ") || c.equipment_status)],
    ["Pros", c => `<span style="color:#86efac;">${(c.pros || []).map(esc).join("<br/>") || "-"}</span>`],
    ["Alertas / Letra pequeña", c => `<span style="color:#fde047;">${(c.warnings || []).map(esc).join("<br/>") || "Sin alertas"}</span>`],
    ["Acción", c => `<button class="btn btn-sm" onclick="toggleCompare(${c.id})">Quitar</button> <button class="btn btn-sm" onclick="openModal(${c.id})">🔍 Detalle</button>`],
  ];
  root.innerHTML = `
    <div class="compare-grid">
      <table class="compare-table">
        ${rows.map(([label, fn]) => `<tr><th>${label}</th>${cols.map(c => `<td>${fn(c)}</td>`).join("")}</tr>`).join("")}
      </table>
    </div>
  `;
}

function calcLoan(principal, taePct, months, feePct = 0) {
  const P = Math.max(0, principal) * (1 + feePct / 100);
  const r = (taePct / 100) / 12;
  if (r <= 0) return { monthly: P / months, total: P };
  const monthly = (P * r) / (1 - Math.pow(1 + r, -months));
  return { monthly, total: monthly * months };
}

function updateModalCalc(cashPrice, finPrice) {
  const months = Number(document.getElementById("calc-months").value) || 48;
  const entry = Number(document.getElementById("calc-entry").value) || 0;
  const taePers = Number(document.getElementById("calc-tae-p").value) || 6.9;
  const taeDeal = Number(document.getElementById("calc-tae-d").value) || 11.5;

  const p1 = calcLoan(Math.max(0, cashPrice - entry), taePers, months, 0);
  const p2 = calcLoan(Math.max(0, finPrice - entry), taeDeal, months, 3.0);
  const saving = Math.round((entry + p2.total) - (entry + p1.total));

  document.getElementById("calc-out").innerHTML = `
    <div class="calc-card">
      <div class="stat-label">Tu Préstamo Personal (${taePers}% TAE)</div>
      <div class="stat-value" style="color:#86efac;">${Math.round(p1.monthly)} €/mes</div>
      <div class="muted-sm">Total pagado: ${fmtEur(Math.round(entry + p1.total))}</div>
    </div>
    <div class="calc-card">
      <div class="stat-label">Financiación Concesionario (${taeDeal}% + 3%)</div>
      <div class="stat-value" style="color:#fde047;">${Math.round(p2.monthly)} €/mes</div>
      <div class="muted-sm">Total pagado: ${fmtEur(Math.round(entry + p2.total))}</div>
    </div>
    <div class="calc-card">
      <div class="stat-label">Ahorro Real Al Contado</div>
      <div class="stat-value" style="color:${saving >= 0 ? '#22c55e' : '#38bdf8'};">${saving >= 0 ? '+' : ''}${fmtEur(saving)}</div>
      <div class="muted-sm">Ahorro neto al final del préstamo</div>
    </div>
  `;
}

function openModal(id) {
  const c = allItems.find(x => x.id === id);
  if (!c) return;
  const cashBase = c.price_cash || c.effective_price || 14000;
  const finBase = c.price_financed || Math.round(cashBase * 0.91);
  const histHtml = (c.price_history || []).length
    ? (c.price_history || []).map(h => `<span class="badge">${fmtEur(h.price)} (${relativeTime(h.seen_at)})</span>`).join(" ")
    : `<span class="muted-sm">Sin cambios registrados todavía</span>`;

  document.getElementById("modal-body").innerHTML = `
    <h2 style="margin:0 36px 8px 0;">${esc(c.title)}</h2>
    <div class="badges">
      <span class="badge badge-green">🏆 ${itemScore(c)}/100${c.score_10k != null ? ` · ≤10k: ${c.score_10k}/100` : ""}</span>
      <span class="badge">💶 ${fmtEur(c.effective_price)}</span>
      <span class="badge">🛣 ${fmtKm(c.km)}</span>
      <span class="badge">📅 ${c.year || "N/D"}</span>
      <span class="badge">⛽ ${esc(c.fuel || "-")} ${c.power_hp ? c.power_hp + " CV" : ""}</span>
      <span class="badge">🏷 Etiqueta ${esc(c.dgt_label || "?")}</span>
      <span class="badge">📍 ${esc([c.city, c.province].filter(Boolean).join(", ") || "España")}</span>
      <span class="badge">🏢 ${esc(c.source)}</span>
    </div>
    ${c.image_url ? `<img src="${esc(c.image_url)}" alt="${esc(c.title)}" style="width:100%;max-height:280px;object-fit:cover;border-radius:10px;margin:8px 0;"/>` : ""}
    ${(c.pros || []).length ? `<div class="pros">✅ ${(c.pros || []).map(esc).join(" · ")}</div>` : ""}
    ${(c.warnings || []).length ? `<div class="warns">⚠️ ${(c.warnings || []).map(esc).join(" · ")}</div>` : ""}
    <p style="font-size:0.86rem;color:#cbd5e1;white-space:pre-line;">${esc(c.description || "Sin descripción adicional en portada. Pulsa el enlace original para ver la ficha completa.")}</p>
    <div style="margin:8px 0;"><strong>Historial de precios:</strong> ${histHtml}</div>

    <div class="calc-box">
      <strong>🧮 Calculadora: Al Contado + Préstamo Personal vs Financiación Concesionario</strong>
      <div class="calc-grid">
        <label class="slider-box"><span>Entrada (€)</span><input class="input" id="calc-entry" type="number" value="3000" min="0" step="500"/></label>
        <label class="slider-box"><span>Plazo (meses)</span><input class="input" id="calc-months" type="number" value="48" min="12" max="96" step="12"/></label>
        <label class="slider-box"><span>TAE Personal (%)</span><input class="input" id="calc-tae-p" type="number" value="6.9" step="0.1"/></label>
        <label class="slider-box"><span>TAE Concesionario (%)</span><input class="input" id="calc-tae-d" type="number" value="11.5" step="0.1"/></label>
      </div>
      <div id="calc-out" class="calc-result"></div>
    </div>

    <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:14px;">
      <a class="btn btn-primary" href="${esc(c.url)}" target="_blank" rel="noopener">Abrir anuncio original ↗</a>
      <button class="btn" onclick="toggleCompare(${c.id}); openModal(${c.id});">${compareIds.has(c.id) ? '⚖️ Quitar de comparador' : '⚖️ Añadir a comparador'}</button>
    </div>
  `;

  ["calc-entry", "calc-months", "calc-tae-p", "calc-tae-d"].forEach(inp => {
    document.getElementById(inp).addEventListener("input", () => updateModalCalc(cashBase, finBase));
  });
  updateModalCalc(cashBase, finBase);
  document.getElementById("detail-modal").classList.remove("hidden");
}

function closeModal() {
  document.getElementById("detail-modal").classList.add("hidden");
}

function toggleCompare(id) {
  if (compareIds.has(id)) {
    compareIds.delete(id);
  } else {
    if (compareIds.size >= 4) {
      alert("Puedes comparar hasta 4 coches a la vez. Quita uno primero.");
      return;
    }
    compareIds.add(id);
  }
  saveLocalPrefs();
  applyFiltersAndRender();
}

async function setStatus(id, status) {
  if (MODE === "local") {
    await fetch(`/api/listings/${id}/status`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    const it = allItems.find(x => x.id === id);
    if (it) it.user_status = status;
  } else {
    userPrefs.statuses[id] = status;
    saveLocalPrefs();
  }
  applyFiltersAndRender();
}

async function saveNote(id) {
  const note = document.getElementById(`note-${id}`).value;
  if (MODE === "local") {
    await fetch(`/api/listings/${id}/note`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ note }),
    });
    const it = allItems.find(x => x.id === id);
    if (it) it.user_note = note;
  } else {
    userPrefs.notes[id] = note;
    saveLocalPrefs();
  }
}

async function triggerScan() {
  if (MODE !== "local") return;
  await fetch("/api/scan", { method: "POST" });
  await loadAllData();
}

async function testTelegram() {
  const r = await fetch("/api/telegram/test", { method: "POST" });
  const d = await r.json();
  alert(d.ok ? "✅ Mensaje de prueba enviado a tu Telegram." : "❌ " + (d.error || "No se pudo enviar."));
}

function toggleManualWatchlist() {
  const box = document.getElementById("w-manual-box");
  if (box) box.classList.toggle("hidden");
}

function collectManualOverrides() {
  const ov = {};
  const val = id => (document.getElementById(id)?.value || "").trim();
  if (val("w-title")) ov.title = val("w-title");
  if (val("w-price")) {
    const pNum = Number(val("w-price").replace(/[^\d]/g, ""));
    if (pNum > 0) ov.price_cash = pNum;
  }
  if (val("w-km")) {
    const kmNum = Number(val("w-km").replace(/[^\d]/g, ""));
    if (!Number.isNaN(kmNum)) ov.km = kmNum;
  }
  if (val("w-year")) ov.year = Number(val("w-year"));
  if (val("w-prov")) ov.province = val("w-prov");
  if (val("w-fuel")) ov.fuel = val("w-fuel");
  if (document.getElementById("w-cam")?.checked) ov.has_camera = true;
  if (document.getElementById("w-scr")?.checked) ov.has_screen = true;
  return ov;
}

function buildGitHubIssueUrl(url, ov) {
  const repo = document.body.dataset.repo || "https://github.com/BrotherZ11/bot_coche";
  const lines = [`url: ${url}`];
  if (ov.title) lines.push(`title: ${ov.title}`);
  if (ov.price_cash) lines.push(`price_cash: ${ov.price_cash}`);
  if (ov.km != null) lines.push(`km: ${ov.km}`);
  if (ov.year) lines.push(`year: ${ov.year}`);
  if (ov.province) lines.push(`province: ${ov.province}`);
  if (ov.fuel) lines.push(`fuel: ${ov.fuel}`);
  if (ov.has_camera) lines.push("camera: true");
  if (ov.has_screen) lines.push("screen: true");
  const title = `[COCHE] ${ov.title || url.slice(0, 70)}`;
  const qs = new URLSearchParams({ labels: "add-car", title, body: lines.join("\n") });
  return `${repo}/issues/new?${qs.toString()}`;
}

function renderWatchlistResult(d, url, ov, fromStaticBridge) {
  const box = document.getElementById("w-result");
  if (!box) return;
  box.className = "analysis-result-card";
  const ghUrl = buildGitHubIssueUrl(url, ov);

  if (d && d.accepted && d.item) {
    const it = d.item;
    const rankStr = d.rank_pos ? `Puesto <strong>#${d.rank_pos}</strong> de ${d.total_ranking || "?"}` : (it.is_exception ? "Guardado en <strong>Excepciones</strong>" : "Añadido al catálogo");
    const pros = (it.pros || []).slice(0, 3).map(esc).join(" · ");
    const warns = (it.warnings || []).slice(0, 3).map(esc).join(" · ");
    box.classList.add("analysis-ok");
    box.innerHTML = `
      <div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;align-items:center;">
        <div>
          <strong>✅ ${esc(it.title)}</strong> · 🏆 <strong>${it.score}/100</strong> · ${rankStr}
          <div class="muted-sm">💶 ${fmtEur(it.effective_price)} · 🛣 ${fmtKm(it.km)} · 📅 ${it.year || "N/D"} · ⛽ ${esc(it.fuel || "-")} · 📍 ${esc(it.province || "España")}</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="btn btn-sm btn-primary" onclick="openModal(${it.id})">🔍 Ver ficha completa</button>
          ${MODE === "static" ? `<a class="btn btn-sm" href="${esc(ghUrl)}" target="_blank" rel="noopener">☁️ Guardar en GitHub 24/7</a>` : ""}
        </div>
      </div>
      ${pros ? `<div class="pros" style="margin-top:6px;">✅ ${pros}</div>` : ""}
      ${warns ? `<div class="warns" style="margin-top:3px;">⚠️ ${warns}</div>` : ""}
    `;
    box.classList.remove("hidden");
    return;
  }

  const reason = (d && (d.rejection_reason || d.error)) || "No se pudo completar el análisis automático.";
  const ext = (d && d.extracted) || null;
  box.classList.add(d && d.analyzed ? "analysis-err" : "analysis-warn");
  box.innerHTML = `
    <div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;align-items:center;">
      <div>
        <strong>${d && d.analyzed ? "❌ Descartado por filtros:" : "⚠️ Análisis automático incompleto:"}</strong> ${esc(reason)}
        ${ext ? `<div class="muted-sm">Extraído: ${esc(ext.title || "")} · ${fmtEur(ext.effective_price)} · ${fmtKm(ext.km)} · ${ext.year || "N/D"} · ${esc(ext.fuel || "-")}</div>` : ""}
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn btn-sm" type="button" onclick="document.getElementById('w-manual-box').classList.remove('hidden')">⚙️ Completar datos manuales</button>
        ${MODE === "static" ? `<a class="btn btn-sm btn-primary" href="${esc(ghUrl)}" target="_blank" rel="noopener">🚀 Analizar y publicar en GitHub 24/7</a>` : ""}
      </div>
    </div>
  `;
  box.classList.remove("hidden");
}

async function addWatchlistUrl() {
  const input = document.getElementById("w-url");
  const msg = document.getElementById("w-msg");
  const btn = document.getElementById("btn-w-add");
  const url = (input.value || "").trim();
  if (!url) return;

  const ov = collectManualOverrides();
  if (btn) btn.disabled = true;
  msg.textContent = "Analizando y valorando enlace...";

  const targetEndpoint = MODE === "local" ? "/api/watchlist" : "http://127.0.0.1:8765/api/watchlist";
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), MODE === "local" ? 20000 : 4500);
    const r = await fetch(targetEndpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, overrides: ov }),
      signal: ctrl.signal,
    });
    clearTimeout(timer);
    const d = await r.json();
    renderWatchlistResult(d, url, ov, MODE === "static");
    if (d.accepted && d.item) {
      msg.textContent = `✅ Añadido: ${d.item.title} (${d.item.score}/100)`;
      if (MODE === "local") {
        await loadAllData();
      } else {
        const idx = allItems.findIndex(x => x.id === d.item.id || x.url === d.item.url);
        const enrichedItem = {
          ...d.item,
          _andalucia: isAndalucia(d.item),
          _critical: hasCriticalWarning(d.item),
          _new24: true,
          _baleares: isBaleares(d.item),
          _setenilEst: estimatedSetenilPrice(d.item),
        };
        if (idx >= 0) allItems[idx] = enrichedItem;
        else allItems.unshift(enrichedItem);
        populateDynamicSelects();
        applyFiltersAndRender();
      }
      input.value = "";
    } else {
      msg.textContent = d.rejection_reason || d.error || "Revisa el resultado abajo.";
    }
  } catch (_) {
    if (MODE === "static") {
      msg.textContent = "Servidor local no activo en este dispositivo: usa GitHub 24/7 abajo.";
      renderWatchlistResult(
        {
          analyzed: false,
          accepted: false,
          error: "Desde el móvil o sin el servidor local encendido en este PC, pulsa 'Analizar y publicar en GitHub 24/7' (tarda ~25 s y actualiza el ranking) o reenvía el enlace al bot de Telegram.",
        },
        url,
        ov,
        false
      );
    } else {
      msg.textContent = "❌ Error de red al analizar el enlace.";
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

function toggleCharts() {
  chartsVisible = !chartsVisible;
  document.getElementById("charts-panel").classList.toggle("hidden", !chartsVisible);
  if (chartsVisible) renderCharts();
}

function setViewMode(mode) {
  viewMode = mode;
  document.getElementById("btn-view-cards").classList.toggle("btn-active", mode === "cards");
  document.getElementById("btn-view-table").classList.toggle("btn-active", mode === "table");
  renderMainView();
}

function resetFilters() {
  document.getElementById("f-q").value = "";
  document.getElementById("r-price").value = sliderMaxPrice();
  document.getElementById("r-km").value = 130000;
  document.getElementById("r-year").value = 2014;
  document.getElementById("r-score").value = 0;
  ["f-make", "f-fuel", "f-dgt", "f-province", "f-source", "f-seller"].forEach(id => {
    document.getElementById(id).value = "";
  });
  ["f-peninsula", "f-cash", "f-cam", "f-scr", "f-eco", "f-safe", "f-highrel"].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.checked = false;
  });
  document.getElementById("f-sort").value = "score";
  renderHeaderAndSources();
  applyFiltersAndRender();
}

function exportUserPrefs() {
  const blob = new Blob([JSON.stringify(userPrefs, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "bot_coche_favoritos.json";
  a.click();
}

function importUserPrefs(ev) {
  const file = ev.target.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    try {
      const parsed = JSON.parse(String(reader.result || "{}"));
      userPrefs = { statuses: parsed.statuses || {}, notes: parsed.notes || {}, compare: parsed.compare || [] };
      compareIds = new Set(userPrefs.compare);
      saveLocalPrefs();
      applyFiltersAndRender();
    } catch (_) {
      alert("Archivo JSON no válido.");
    }
  };
  reader.readAsText(file);
}

document.querySelectorAll("#tabs .tab").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#tabs .tab").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    currentTab = btn.dataset.tab;
    applyFiltersAndRender();
  });
});

["r-price", "r-km", "r-year", "r-score"].forEach(id => {
  document.getElementById(id).addEventListener("input", applyFiltersAndRender);
});

["f-make", "f-fuel", "f-dgt", "f-province", "f-source", "f-seller", "f-sort",
 "f-peninsula", "f-cash", "f-cam", "f-scr", "f-eco", "f-safe", "f-highrel"].forEach(id => {
  const el = document.getElementById(id);
  if (el) el.addEventListener("change", () => {
    if (id === "f-source") renderHeaderAndSources();
    applyFiltersAndRender();
  });
});

document.getElementById("f-q").addEventListener("input", () => {
  clearTimeout(window._qTimer);
  window._qTimer = setTimeout(applyFiltersAndRender, 150);
});

setBudgetMode(getInitialBudget(), true);
setViewMode("cards");
loadAllData();
setInterval(loadAllData, MODE === "local" ? 45000 : 300000);
