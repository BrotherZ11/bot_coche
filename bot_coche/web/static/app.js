/* Pagina de bot_coche: funciona igual en local (API) y en GitHub Pages (data.json). */
"use strict";

const MODE = document.body.dataset.mode || "static";
const DATA_URL = document.body.dataset.url || "./data.json";
const REPO_URL = document.body.dataset.repo || "";
const PREFS_KEY = "bot_coche_user_prefs_v1";
const PROFILE_KEY = "bot_coche_perfil_v1";
const BUDGET_KEY = "bot_coche_budget_v1";
const PAGE = 24;
const NEAR = ["malaga", "cadiz", "sevilla", "cordoba", "granada"];

const $ = id => document.getElementById(id);
const norm = s => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = u => (/^https?:\/\//i.test(String(u || "")) ? esc(u) : "#");
const num = n => Math.round(Number(n)).toLocaleString("es-ES", { useGrouping: "always" });
const eur = v => (v == null || Number.isNaN(Number(v)) ? "—" : `${num(v)}\u00a0€`);
const km = v => (v == null ? "km sin indicar" : `${num(v)} km`);

const DEALS = {
  chollo: ["🔥", "Chollo"],
  buena: ["✅", "Buena compra"],
  justo: ["👍", "Precio justo"],
  caro: ["💸", "Caro"],
  sospechoso: ["⚠️", "Demasiado barato"],
  gancho: ["🎣", "Solo financiado"],
  sin_datos: ["❔", "Sin referencia"],
};
const SOURCES = {
  autoscout24: "AutoScout24", wallapop: "Wallapop", coches_com: "Coches.com", autocasion: "Autocasión", ocasionplus: "OcasionPlus",
  clicars: "Clicars", flexicar: "Flexicar", autohero: "Autohero", driveris: "Driveris", renew: "Renew (Renault)", hrmotor: "HR Motor",
  crestanevada: "Crestanevada", autosmoliere: "Autos Molière", canalcar: "Canalcar", mp_automocion: "MP Automoción",
  andalucia_dealers: "Concesionarios andaluces", syrsa_yamovil: "Syrsa y Yamóvil", web_discovery: "Descubrimiento web", watchlist: "Tus enlaces",
};
const srcName = s => SOURCES[s] || s;
const webOf = it => (it.source === "watchlist" && it.seller_name ? it.seller_name : srcName(it.source));
const pctTxt = v => String(v).replace(".", ",");

const PROFILE_FIELDS = [
  ["income", "Sueldo neto al mes", "€", 0],
  ["family_help", "Ayuda familiar al mes", "€", 0],
  ["extra_pay", "Pagas extra al año (netas)", "€", 0],
  ["expenses", "Gastos al mes", "€", 0],
  ["rent", "Alquiler, si no está en los gastos", "€", 0],
  ["investing", "Inversión mensual", "€", 0],
  ["savings", "Dinero en cuentas (sin fondos ni cripto)", "€", 0],
  ["cushion_months", "Colchón que no quieres tocar", "meses", 4],
  ["km_month", "Km que harías al mes", "km", 800],
  ["insurance", "Seguro del coche al mes", "€", 55],
  ["loan_tin", "Interés de un préstamo del banco (TIN)", "%", 7.5],
  ["loan_months", "Plazo del préstamo", "meses", 48],
];
const DEFAULTS = Object.fromEntries(PROFILE_FIELDS.map(([k, , , d]) => [k, d]));

let payload = null;
let cars = [];
let shown = [];
let limit = PAGE;
let quick = "top";
let budget = "15k";
let profile = null;
let compare = new Set();
let scanTimer = null;
let heroIds = new Set();
let prefs = readJson(PREFS_KEY) || {};
prefs = { statuses: prefs.statuses || {}, notes: prefs.notes || {}, compare: prefs.compare || [] };

function readJson(key) {
  try { return JSON.parse(localStorage.getItem(key) || "null"); } catch (_) { return null; }
}
function writeJson(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) { /* navegacion privada */ }
}

/* ---------------------------------------------------------------- Calculos */
function pmt(principal, tin, months) {
  if (principal <= 0 || months <= 0) return 0;
  const r = tin / 1200;
  return r === 0 ? principal / months : principal * r / (1 - Math.pow(1 + r, -months));
}
function principalFor(payment, tin, months) {
  if (payment <= 0) return 0;
  const r = tin / 1200;
  return r === 0 ? payment * months : payment * (1 - Math.pow(1 + r, -months)) / r;
}
const hasProfile = () => !!(profile && profile.income > 0);
const P = () => ({ ...DEFAULTS, ...(profile || {}) });

/* EUR cada 100 km: consumo mixto habitual por precio orientativo del combustible */
function fuelPer100(fuel) {
  const f = norm(fuel);
  if (f.includes("electric") && !f.includes("hibrid")) return 5.5;
  if (f.includes("enchuf")) return 7.5;
  if (f.includes("hibrid")) return 7;
  if (f.includes("diesel")) return 7.5;
  if (f.includes("glp")) return 7.5;
  return 9.5;
}
function runningCost(fuel, p = P()) {
  const parts = { Combustible: p.km_month * fuelPer100(fuel) / 100, Seguro: p.insurance, "Mantenimiento y ruedas": 45, "Impuesto de circulación": 8 };
  return { parts, total: Object.values(parts).reduce((a, b) => a + b, 0) };
}
function baseMargin(p = P()) {
  return p.income + p.family_help - p.expenses - p.rent - p.investing;
}
const cushion = (p = P()) => p.cushion_months * (p.expenses + p.rent);
const maxEntry = (p = P()) => Math.max(0, p.savings - cushion(p));

function budgetSummary(p = P()) {
  const run = runningCost("Gasolina", p).total;
  const margin = baseMargin(p) - run;
  const spare = Math.max(120, p.income * 0.1);
  const comfy = Math.max(0, margin - spare);
  const entry = Math.max(0, maxEntry(p) - 450);
  return {
    run, margin, entry, comfy, noFamily: margin - p.family_help,
    comfyPrice: Math.floor((entry + principalFor(comfy, p.loan_tin, p.loan_months)) / 250) * 250,
    limitPrice: Math.floor((entry + principalFor(Math.max(0, margin), p.loan_tin, p.loan_months)) / 250) * 250,
  };
}
const priceOf = it => it.price_cash || it.effective_price || 0;
const extrasOf = it => Object.values(it.analysis?.extras || {}).reduce((a, b) => a + b, 0);

function personal(it) {
  if (!hasProfile()) return null;
  const p = P();
  const price = priceOf(it);
  const entry = Math.min(price, Math.max(0, maxEntry(p) - extrasOf(it)));
  const quota = pmt(price - entry, p.loan_tin, p.loan_months);
  const run = runningCost(it.fuel, p);
  const left = baseMargin(p) - run.total - quota;
  const spare = Math.max(120, p.income * 0.1);
  const fit = left >= spare ? "ok" : left >= 0 ? "tight" : "over";
  return { entry, quota, months: p.loan_months, run, left, leftAlone: left - p.family_help, fit };
}
const FIT = { ok: ["Cómodo para ti", "ok"], tight: ["Justo para ti", "warn"], over: ["Se te va de presupuesto", "bad"] };

function rankOf(it) {
  const a = it.analysis || {};
  let r = budget === "10k" && it.score_10k != null ? it.score_10k + ((a.rank ?? it.score) - it.score) : (a.rank ?? it.score ?? 0);
  if (it._me) r += { ok: 4, tight: 0, over: -12 }[it._me.fit];
  return r;
}

/* ------------------------------------------------------------------- Datos */
const statusOf = it => (MODE === "static" && prefs.statuses[it.id]) || it.user_status || "active";
const noteOf = it => (MODE === "static" && it.id in prefs.notes ? prefs.notes[it.id] : it.user_note) || "";
const isNear = it => NEAR.includes(norm(it.province));
const isNew = it => Date.now() - new Date(it.first_seen_at || 0).getTime() < 48 * 3600e3;
const isEco = it => ["0", "ECO"].includes(it.dgt_label);
const isExc = it => (budget === "10k" ? !!it.is_exception_10k : !!it.is_exception);
const inBudget = it => (budget === "10k" ? it.score_10k != null : true);
const goodDeal = it => ["chollo", "buena"].includes(it.analysis?.deal);
const verified = it => !!it.analysis?.verified;

function cleanTitle(it) {
  let t = String(it.title || "Coche").replace(/^[¡!\s]*(?:s[oó]lo\s*)?\d[\d.]*\s*km[!,.\s]*/i, "");
  t = t.replace(/\s+\d+(?:[.,]\d+)?\s*kW\s*\((\d+)\s*CV\)/i, " $1 CV").replace(/\s{2,}/g, " ").trim();
  const words = t.split(" ");
  const out = words.filter((w, i) => i === 0 || norm(w) !== norm(words[i - 1]));
  return out.join(" ");
}
function decorate(it) {
  it._me = personal(it);
  it._title = cleanTitle(it);
  it._hay = norm(`${it.title} ${it.make} ${it.model} ${it.city} ${it.province} ${it.seller_name} ${srcName(it.source)}`);
  return it;
}

async function load(quiet) {
  try {
    const res = await fetch(`${DATA_URL}?_=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error(res.status);
    payload = await res.json();
  } catch (_) {
    if (!quiet) $("list").innerHTML = '<p class="empty">No se han podido cargar los coches. Comprueba la conexión y pulsa Actualizar.</p>';
    return;
  }
  cars = (payload.items || []).map(decorate);
  fillSelects();
  renderHeader();
  renderAll();
}
async function loadProfile() {
  profile = readJson(PROFILE_KEY);
  if (MODE === "local") {
    try {
      const saved = await (await fetch("/api/profile")).json();
      if (saved && saved.income) profile = saved;
    } catch (_) { /* sin perfil guardado */ }
  }
}

function ago(iso) {
  const mins = Math.round((Date.now() - new Date(iso || 0).getTime()) / 60000);
  if (!iso || Number.isNaN(mins)) return "sin datos";
  if (mins < 2) return "ahora mismo";
  if (mins < 60) return `hace ${mins} min`;
  if (mins < 48 * 60) return `hace ${Math.round(mins / 60)} h`;
  return `hace ${Math.round(mins / 1440)} días`;
}

/* ----------------------------------------------------------------- Pintado */
function renderHeader() {
  $("updated").textContent = `Actualizado ${ago(payload.last_scan_at || payload.generated_at)}`;
  const scan = $("btn-scan");
  if (scan) {
    scan.disabled = !!payload.is_scanning;
    scan.textContent = payload.is_scanning ? "Buscando…" : "Buscar ahora";
    clearTimeout(scanTimer);
    if (payload.is_scanning) scanTimer = setTimeout(() => load(true), 4000);
  }
  const label = { ok: "", empty: "sin resultados", blocked: "no permite bots", error: "falló" };
  $("sources").innerHTML = (payload.sources || [])
    .filter(s => SOURCES[s.source])
    .sort((a, b) => (b.found_count || 0) - (a.found_count || 0))
    .map(s => `<span class="src ${s.status === "ok" ? "" : "off"}" title="${esc(s.error_message || "")}">${esc(srcName(s.source))} <b>${label[s.status] || s.found_count}</b></span>`)
    .join("");
  const max = budget === "10k" ? 10000 : 15000;
  $("deep-links").innerHTML = [
    ["Milanuncios · Málaga", "https://www.milanuncios.com/coches-de-segunda-mano-en-malaga/automatico.htm"],
    ["Milanuncios · Cádiz", "https://www.milanuncios.com/coches-de-segunda-mano-en-cadiz/automatico.htm"],
    ["Milanuncios · Sevilla", "https://www.milanuncios.com/coches-de-segunda-mano-en-sevilla/automatico.htm"],
    ["Coches.net", "https://www.coches.net/segunda-mano/"],
    ["Wallapop", `https://es.wallapop.com/search?category_id=100&gearbox=automatic&max_sale_price=${max}`],
  ].map(([t, u]) => `<a class="btn ghost" href="${u}" target="_blank" rel="noopener noreferrer">${t} ↗</a>`).join("");
}

function renderSituation() {
  const el = $("situation");
  if (!hasProfile()) {
    el.innerHTML = `<div><b>¿Cuánto te puedes gastar?</b><p>Pon tu sueldo, gastos y ahorros y verás la cuota y qué coches te encajan. No sale de ${MODE === "local" ? "este ordenador" : "este navegador"}.</p></div>
      <button class="btn primary" data-act="open-profile">Calcular mi presupuesto</button>`;
    return;
  }
  const p = P();
  const b = budgetSummary(p);
  const alone = p.family_help > 0
    ? `<li class="${b.noFamily < 100 ? "bad" : ""}"><span>Si faltara la ayuda familiar</span><b>${eur(b.noFamily)}/mes</b><small>quedarían antes de pagar cuota</small></li>` : "";
  el.innerHTML = `<ul class="kpis">
      <li><span>Precio cómodo</span><b>${eur(b.comfyPrice)}</b><small>tope sin quedarte en cero: ${eur(b.limitPrice)}</small></li>
      <li><span>Entrada disponible</span><b>${eur(b.entry)}</b><small>dejando ${p.cushion_months} meses de colchón (${eur(cushion(p))})</small></li>
      <li><span>Te queda al mes con coche</span><b>${eur(b.margin)}</b><small>tras gastos, inversión y ${eur(b.run)} de uso del coche</small></li>
      ${alone}</ul>
    <button class="btn ghost" data-act="open-profile">Cambiar datos</button>`;
}

function badge(it) {
  const deal = it.analysis?.deal || "sin_datos";
  const [icon, text] = DEALS[deal] || DEALS.sin_datos;
  return `<span class="badge ${esc(deal)}">${icon} ${text}</span>`;
}
function photo(it) {
  const url = safeUrl(it.image_url);
  return url === "#" ? '<div class="nophoto" aria-hidden="true">🚗</div>' : `<img src="${url}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer"/>`;
}
function marketText(it) {
  const { market, pct } = it.analysis || {};
  if (!market || pct == null) return "Pocos anuncios parecidos para comparar";
  if (Math.abs(pct) <= 1) return `En su precio de mercado (${eur(market.price)})`;
  return `${Math.abs(pct)} % ${pct < 0 ? "por debajo" : "por encima"} del mercado (${eur(market.price)})`;
}
function gauge(it) {
  const { market, pct } = it.analysis || {};
  if (!market || pct == null) return "";
  const pos = Math.max(3, Math.min(97, 50 + pct * 1.7));
  return `<div class="gauge" aria-hidden="true"><i style="left:${pos}%"></i></div>`;
}
function payLine(it) {
  const pay = it.analysis?.payment || {};
  if (it.price_is_financed_only) return `<p class="pay warn">Ese precio obliga a financiar. Pide el precio al contado.</p>`;
  if (!pay.dealer_discount) return `<p class="pay">El vendedor no anuncia rebaja por financiar</p>`;
  const extra = pay.dealer_total - pay.cash_total;
  return `<p class="pay">Financiado ${eur(pay.dealer_price)}, pero en ${pay.months} meses pagarías <b>${eur(pay.dealer_total)}</b> (+${eur(extra)})</p>`;
}
const fuelName = it => (/\b(tgi|gnc|g-tec)\b|gas natural/i.test(`${it.title} ${it.description || ""}`) ? "Gas natural (GNC)" : it.fuel);
function facts(it) {
  return [it.year, km(it.km), fuelName(it), it.power_hp ? `${it.power_hp} CV` : "", it.dgt_label ? `Etiqueta ${it.dgt_label}` : ""].filter(Boolean).map(esc).join(" · ");
}
const place = it => (it.province === "Nacional" ? "Entrega en toda España" : [...new Set([it.city, it.province].filter(Boolean))].join(", ") || "Ubicación sin indicar");

function card(it, hero, pos) {
  const st = statusOf(it);
  const me = it._me;
  const fit = me ? `<span class="fit ${FIT[me.fit][1]}">${FIT[me.fit][0]}</span>` : "";
  const mine = me && !it.price_is_financed_only
    ? `<p class="mine"><b>${me.quota > 0 ? `${eur(me.quota)}/mes` : "Sin cuota"}</b> ${me.quota > 0 ? `× ${me.months} con ${eur(me.entry)} de entrada` : "lo cubre tu ahorro"} ${fit}</p>` : "";
  const good = (it.pros || []).map(tidy).find(t => !/auditor|potencia|tamaño/i.test(t));
  const bad = (it.warnings || []).map(tidy)[0];
  return `<article class="card ${hero ? "is-hero" : ""} ${st === "discarded" ? "is-off" : ""}" data-id="${it.id}">
    <button class="photo" data-act="detail" aria-label="Ver ${esc(it._title)}">${photo(it)}${hero ? `<span class="pos">${pos}</span>` : ""}${badge(it)}</button>
    <div class="body">
      <h3><button data-act="detail">${esc(it._title)}</button></h3>
      <p class="facts">${facts(it)}</p>
      <div class="price"><b>${eur(it.effective_price)}</b><span>${it.price_is_financed_only ? "solo financiando" : "al contado"}</span>${it.price_drop_eur > 0 ? `<em>↓ ${eur(it.price_drop_eur)}</em>` : ""}</div>
      ${payLine(it)}
      ${gauge(it)}<p class="market">${marketText(it)}</p>
      ${mine}
      ${good ? `<p class="note good">${esc(good)}</p>` : ""}${bad ? `<p class="note bad">${esc(bad)}</p>` : ""}
      <p class="where">📍 ${esc(place(it))} · ${esc(webOf(it))}${verified(it) ? "" : ' · <span class="pend">sin revisar</span>'}</p>
      <div class="acts">
        <button class="btn primary" data-act="detail">Ver análisis</button>
        <button class="ico ${st === "favorite" ? "on" : ""}" data-act="fav" aria-pressed="${st === "favorite"}" aria-label="Favorito" title="Favorito">${st === "favorite" ? "♥" : "♡"}</button>
        <button class="ico ${compare.has(it.id) ? "on" : ""}" data-act="cmp" aria-pressed="${compare.has(it.id)}" aria-label="Comparar" title="Comparar">⇄</button>
        <button class="ico" data-act="drop" aria-label="${st === "discarded" ? "Recuperar" : "Descartar"}" title="${st === "discarded" ? "Recuperar" : "No me interesa"}">${st === "discarded" ? "↺" : "✕"}</button>
      </div>
    </div></article>`;
}
const tidy = t => String(t).replace(/^[^\p{L}\p{N}+]+/u, "").trim();

const QUICK = [
  ["top", "Recomendados", it => verified(it) && !["sospechoso", "gancho"].includes(it.analysis?.deal)],
  ["deals", "🔥 Chollos y buenas compras", it => verified(it) && goodDeal(it)],
  ["fits", "💶 Cómodos de pagar", it => it._me?.fit === "ok" && !it.price_is_financed_only],
  ["near", "📍 Cerca", isNear],
  ["eco", "🌿 ECO o 0", isEco],
  ["new", "🆕 Últimas 48 h", isNew],
  ["drops", "📉 Han bajado", it => it.price_drop_eur > 0],
  ["fav", "♥ Favoritos", it => statusOf(it) === "favorite"],
  ["pending", "Sin revisar", it => !verified(it)],
  ["off", "Descartados", it => statusOf(it) === "discarded"],
];
function passQuick(it, key) {
  const off = statusOf(it) === "discarded";
  if (key === "off" ? !off : off) return false;
  return QUICK.find(q => q[0] === key)[2](it);
}
function filters() {
  return {
    q: norm($("f-q").value).split(/\s+/).filter(Boolean),
    price: +$("r-price").value, km: +$("r-km").value, year: +$("r-year").value,
    make: $("f-make").value, fuel: $("f-fuel").value, province: $("f-province").value, source: $("f-source").value, seller: $("f-seller").value,
    cam: $("f-cam").checked, rel: $("f-highrel").checked, exc: $("f-exc").checked,
  };
}
function passFilters(it, f) {
  if (!inBudget(it)) return false;
  const worthy = budget === "10k" ? it.exception_worthy_10k : it.exception_worthy;
  if (isExc(it) && !worthy && !f.exc && !["fav", "off"].includes(quick)) return false;
  if (f.price < +$("r-price").max && priceOf(it) > f.price) return false;
  if (f.km < 130000 && (it.km ?? 0) > f.km) return false;
  if (f.year > 2014 && (it.year || 0) < f.year) return false;
  if (f.make && it.make !== f.make) return false;
  if (f.fuel && it.fuel !== f.fuel) return false;
  if (f.province && it.province !== f.province) return false;
  if (f.source && it.source !== f.source) return false;
  if (f.seller && (it.seller_type === "particular") !== (f.seller === "particular")) return false;
  if (f.cam && !it.has_camera && !it.has_sensors) return false;
  if (f.rel && (it.score_breakdown?.fiabilidad || 0) < 9) return false;
  return f.q.every(w => it._hay.includes(w));
}
const SORTS = {
  best: (a, b) => rankOf(b) - rankOf(a) || priceOf(a) - priceOf(b),
  deal: (a, b) => (a.analysis?.pct ?? 99) - (b.analysis?.pct ?? 99),
  price: (a, b) => priceOf(a) - priceOf(b),
  km: (a, b) => (a.km ?? 1e9) - (b.km ?? 1e9),
  year: (a, b) => (b.year || 0) - (a.year || 0) || rankOf(b) - rankOf(a),
  near: (a, b) => (b.score_breakdown?.ubicacion || 0) - (a.score_breakdown?.ubicacion || 0) || rankOf(b) - rankOf(a),
  recent: (a, b) => String(b.first_seen_at).localeCompare(String(a.first_seen_at)) || rankOf(b) - rankOf(a),
};

function renderAll() {
  const f = filters();
  $("lbl-price").textContent = f.price >= +$("r-price").max ? "sin tope" : eur(f.price);
  $("lbl-km").textContent = f.km >= 130000 ? "sin tope" : km(f.km);
  $("lbl-year").textContent = f.year;
  const active = [f.price < +$("r-price").max, f.km < 130000, f.year > 2014, f.make, f.fuel, f.province, f.source, f.seller, f.cam, f.rel, f.exc].filter(Boolean).length;
  $("more-count").hidden = !active;
  $("more-count").textContent = active;

  const pool = cars.filter(it => passFilters(it, f));
  $("chips").innerHTML = QUICK.filter(([k]) => k !== "fits" || hasProfile()).map(([k, t]) => {
    const n = pool.filter(it => passQuick(it, k)).length;
    return `<button class="chip ${quick === k ? "on" : ""}" data-quick="${k}" aria-pressed="${quick === k}">${t} <b>${n}</b></button>`;
  }).join("");

  shown = pool.filter(it => passQuick(it, quick)).sort(SORTS[$("f-sort").value] || SORTS.best);
  renderSituation();
  renderHero(active || f.q.length || quick !== "top");
  renderList();
  renderCompareBar();
}
function renderHero(hidden) {
  const seen = new Set();
  const best = hidden ? [] : [...shown].sort(SORTS.best).filter(it => {
    const key = norm(`${it.make} ${it.model}`);
    if (["caro", "sin_datos"].includes(it.analysis?.deal) || seen.has(key)) return false;
    return seen.add(key);
  }).slice(0, 3);
  heroIds = new Set(best.length < 3 ? [] : best.map(it => it.id));
  $("hero").hidden = best.length < 3;
  $("hero-title").textContent = hasProfile() ? "Tus 3 mejores opciones ahora" : "Las 3 mejores opciones ahora";
  $("hero-sub").textContent = hasProfile()
    ? "Fichas revisadas, buen precio, mecánica fiable y cuota según tus números. Un modelo de cada."
    : "Fichas revisadas, buen precio y mecánica fiable. Un modelo de cada.";
  $("hero-cards").innerHTML = best.map((it, i) => card(it, true, i + 1)).join("");
}
function renderList() {
  $("result-title").textContent = QUICK.find(q => q[0] === quick)[1];
  $("result-count").textContent = `${shown.length} ${shown.length === 1 ? "coche" : "coches"}`;
  const rest = shown.filter(it => !heroIds.has(it.id));
  $("list").innerHTML = rest.length ? rest.slice(0, limit).map(it => card(it)).join("") : '<p class="empty">Ningún coche cumple estos filtros. Prueba a quitar alguno.</p>';
  $("btn-more").hidden = rest.length <= limit;
}
function fillSelects() {
  const fill = (id, all, values, name = v => v) => {
    const prev = $(id).value;
    const opts = [...new Set(values.filter(Boolean))].sort((a, b) => name(a).localeCompare(name(b), "es"));
    $(id).innerHTML = `<option value="">${all}</option>${opts.map(v => `<option value="${esc(v)}">${esc(name(v))}</option>`).join("")}`;
    $(id).value = opts.includes(prev) ? prev : "";
  };
  fill("f-make", "Todas", cars.map(i => i.make));
  fill("f-fuel", "Todos", cars.map(i => i.fuel));
  fill("f-province", "Todas", cars.map(i => i.province));
  fill("f-source", "Todas", cars.map(i => i.source), srcName);
}

/* ----------------------------------------------------------------- Detalle */
function payTable(it) {
  const pay = it.analysis?.payment || {};
  const rows = [];
  if (pay.cash_total) rows.push(["Al contado, con tu dinero", eur(pay.cash_total), "—", eur(pay.cash_total), "Sin intereses"]);
  if (pay.loan_total) rows.push([`Préstamo del banco (${pctTxt(P().loan_tin)} % TIN)`, eur(pay.cash_total), `${eur(pmt(pay.cash_total, P().loan_tin, pay.months))}`, eur(pmt(pay.cash_total, P().loan_tin, pay.months) * pay.months), null]);
  if (pay.dealer_price) rows.push([`Financiera del vendedor (${pctTxt(pay.dealer_tin)} % TIN${pay.dealer_tin_known ? "" : ", supuesto"})`, eur(pay.dealer_price), eur(pay.dealer_monthly), eur(pay.dealer_total), null]);
  const base = pay.cash_total;
  const totals = [pay.cash_total, pmt(pay.cash_total || 0, P().loan_tin, pay.months) * pay.months, pay.dealer_total];
  if (!base) totals.splice(0, 2);
  // Con el interes supuesto solo se senala una ganadora si la diferencia es clara
  const gap = base && pay.dealer_total ? Math.abs(totals[1] - totals[2]) / totals[1] : 0;
  const cheapest = gap > (pay.dealer_tin_known ? 0.005 : 0.04) ? (totals[1] <= totals[2] ? 1 : 2) : -1;
  return `<div class="scroll"><table class="tbl"><thead><tr><th>Forma de pago</th><th>Precio</th><th>Cuota × ${pay.months}</th><th>Total que pagas</th></tr></thead><tbody>
    ${rows.map((r, i) => `<tr class="${i === cheapest ? "best" : ""}"><td>${esc(r[0])}</td><td>${r[1]}</td><td>${r[2]}</td><td><b>${r[3]}</b><small>${r[4] || (base ? `+${eur(totals[i] - base)}${i === cheapest ? " · la más barata de las dos" : ""}` : "")}</small></td></tr>`).join("")}
  </tbody></table></div>
  <p class="soft">Sin entrada y al mismo plazo, para comparar de verdad.${cheapest < 0 && base ? " Las dos cuotas salen parecidas: decide el interés real que te den." : ""}${pay.dealer_tin_known ? "" : " Este vendedor no publica su interés: pide la TAE, la comisión de apertura y el «importe total adeudado» por escrito."} Si financias con el vendedor, pregunta si puedes cancelar pronto y con qué comisión.</p>`;
}
const EXTRA_NAMES = { viaje: "Viaje o transporte", impuesto: "Impuesto de transmisiones (4 %, orientativo)", trafico: "Tasa de Tráfico", revision: "Revisión en un taller", gestion: "Gestoría del vendedor" };

function questions(it) {
  const a = it.analysis || {};
  const q = [];
  if (!it.price_cash) q.push("¿Cuál es el precio final al contado, sin financiar?");
  else if (it.price_financed) q.push(`¿Se mantienen los ${eur(it.price_cash)} al contado, con transferencia y garantía incluidas?`);
  if (it.seller_type === "particular") q.push("¿Está pagado del todo, sin reserva de dominio ni embargos?");
  else q.push("¿Qué cubre la garantía y qué deja fuera? ¿Incluye cambio automático y parte híbrida?");
  q.push("¿Me pasas las facturas de mantenimiento y las ITV, para comprobar los km?");
  if ((a.highlights || []).some(h => /importad/i.test(h.text))) q.push("¿Qué historial tiene del país de origen?");
  if (norm(it.fuel).includes("hibrid") || norm(it.fuel).includes("electric")) q.push("¿Hay informe del estado de la batería y sigue en garantía?");
  if (it.year && new Date().getFullYear() - it.year >= 5) q.push("¿Se ha cambiado el aceite del cambio automático, y la correa si lleva?");
  if (!it.has_camera && !it.has_sensors) q.push("¿Lleva cámara trasera o sensores de aparcamiento?");
  q.push("¿Tiene hechas todas las llamadas a revisión de la marca?");
  q.push("¿Puedo llevarlo a revisar a un taller antes de dar señal?");
  return q;
}

function openDetail(id) {
  const it = cars.find(c => c.id === id);
  if (!it) return;
  const a = it.analysis || {};
  const me = it._me;
  const extras = Object.entries(a.extras || {}).filter(([, v]) => v > 0);
  const mark = { ok: "✓", warn: "?", bad: "✕" };
  const list = (items, cls) => (items.length ? `<ul class="ticks ${cls}">${items.map(t => `<li>${esc(t)}</li>`).join("")}</ul>` : "");
  const pros = [...(a.highlights || []).filter(h => h.type === "good").map(h => h.text), ...(it.pros || []).map(tidy)];
  const cons = [...(a.highlights || []).filter(h => h.type === "warn").map(h => h.text), ...(it.warnings || []).map(tidy)];
  const hist = it.price_history || [];
  const conf = { alta: "Referencia fiable", media: "Referencia razonable", baja: "Referencia con pocos datos", orientativa: "Solo orientativo: pocos coches parecidos" };
  const links = [{ url: it.url, source: it.source }, ...(it.alt_urls || [])];
  $("detail-body").innerHTML = `
    <div class="dlg-head"><h2>${esc(it._title)}</h2><button class="x" data-act="close" aria-label="Cerrar">✕</button></div>
    <div class="d-top"><div class="d-photo">${photo(it)}</div><div>
      ${badge(it)} ${me ? `<span class="fit ${FIT[me.fit][1]}">${FIT[me.fit][0]}</span>` : ""}
      <div class="price big"><b>${eur(it.effective_price)}</b><span>${it.price_is_financed_only ? "solo financiando" : "al contado"}</span></div>
      <p class="facts">${facts(it)}</p><p class="where">📍 ${esc(place(it))}${it.seller_name ? ` · ${esc(it.seller_name)}` : ""}</p>
      ${gauge(it)}<p class="market">${marketText(it)}${a.market ? `<br><small>${conf[a.market.confidence]} (${a.market.n} anuncios)</small>` : ""}</p>
      ${a.offer_target && a.offer_target < priceOf(it) ? `<p class="offer">Para negociar, empieza ofreciendo unos <b>${eur(a.offer_target)}</b></p>` : ""}
      <div class="acts">${links.slice(0, 4).map((l, i) => `<a class="btn ${i ? "ghost" : "primary"}" href="${safeUrl(l.url)}" target="_blank" rel="noopener noreferrer">${i ? "" : "Ver en "}${esc(i ? srcName(l.source) : webOf(it))}${i && l.price ? ` · ${eur(l.price)}` : ""} ↗</a>`).join("")}</div>
    </div></div>
    <section><h3>¿Contado o financiado?</h3>${payTable(it)}</section>
    ${me ? `<section><h3>Con tus números</h3><ul class="kpis small">
      <li><span>Entrada</span><b>${eur(me.entry)}</b></li><li><span>Cuota del préstamo</span><b>${eur(me.quota)}/mes</b><small>${me.months} meses</small></li>
      <li><span>Usar el coche</span><b>${eur(me.run.total)}/mes</b><small>${Object.entries(me.run.parts).map(([k, v]) => `${k.toLowerCase()} ${num(v)}`).join(", ")}</small></li>
      <li class="${me.left < 0 ? "bad" : ""}"><span>Te quedaría libre</span><b>${eur(me.left)}/mes</b>${P().family_help ? `<small class="${me.leftAlone < 0 ? "neg" : ""}">${me.leftAlone < 0 ? `sin la ayuda familiar te faltarían ${eur(-me.leftAlone)}` : `${eur(me.leftAlone)} sin la ayuda familiar`}</small>` : ""}</li></ul></section>` : ""}
    <section class="two"><div><h3>Coste hasta tenerlo en casa</h3><table class="tbl slim">
      <tr><td>Precio</td><td>${eur(priceOf(it))}</td></tr>${extras.map(([k, v]) => `<tr><td>${EXTRA_NAMES[k] || esc(k)}</td><td>${eur(v)}</td></tr>`).join("")}
      <tr class="sum"><td>Total aproximado</td><td>${eur(priceOf(it) + extrasOf(it))}</td></tr></table></div>
      <div><h3>Revisión de la ficha</h3><ul class="checks">${(a.checks || []).map(c => `<li class="${esc(c.state)}"><i>${mark[c.state] || "?"}</i><span>${esc(c.label)}${c.note ? `<small>${esc(c.note)}</small>` : ""}</span></li>`).join("")}</ul>
      ${a.reviewed_at ? `<p class="soft">Comprobado ${ago(a.reviewed_at)}. Lo que no dice el anuncio no se puede saber sin verlo.</p>` : ""}</div></section>
    <section class="two"><div><h3>A favor</h3>${list([...new Set(pros)], "good")}</div><div><h3>Ojo con</h3>${list([...new Set(cons)], "bad") || '<p class="soft">Nada destacable en el anuncio.</p>'}</div></section>
    <section><h3>Qué preguntar antes de ir</h3>${list(questions(it), "ask")}</section>
    ${hist.length > 1 ? `<section><h3>Historial de precio</h3><p>${hist.map(h => `${new Date(h.seen_at).toLocaleDateString("es-ES", { day: "numeric", month: "short" })}: <b>${eur(h.price)}</b>`).join(" → ")}</p></section>` : ""}
    <section><h3>Tus notas</h3><textarea id="note" class="field" rows="2" data-id="${it.id}" placeholder="Ej.: llamé el lunes, me rebajan 300 €">${esc(noteOf(it))}</textarea></section>`;
  openDialog("dlg-detail");
}

function renderCompareBar() {
  const items = cars.filter(c => compare.has(c.id));
  $("compare-bar").hidden = !items.length;
  $("compare-bar").innerHTML = `<span>${items.length} para comparar</span><button class="btn primary" data-act="open-compare" ${items.length < 2 ? "disabled" : ""}>Comparar</button><button class="btn ghost" data-act="clear-compare">Vaciar</button>`;
}
function openCompare() {
  const items = cars.filter(c => compare.has(c.id));
  const best = (fn, low = true) => { const v = items.map(fn).filter(x => x != null); return low ? Math.min(...v) : Math.max(...v); };
  const row = (name, val, fmt, low) => {
    const top = low === undefined || new Set(items.map(val)).size < 2 ? null : best(val, low);
    return `<tr><th>${name}</th>${items.map(it => { const v = val(it); return `<td class="${top != null && v === top ? "win" : ""}">${v == null ? "—" : fmt(v)}</td>`; }).join("")}</tr>`;
  };
  const me = hasProfile();
  $("compare-body").innerHTML = `<div class="dlg-head"><h2>Comparar</h2><button class="x" data-act="close" aria-label="Cerrar">✕</button></div>
    <div class="scroll"><table class="tbl cmp"><thead><tr><th></th>${items.map(it => `<th data-id="${it.id}">${photo(it)}<button data-act="detail">${esc(it._title)}</button></th>`).join("")}</tr></thead><tbody>
    <tr><th>Etiqueta</th>${items.map(it => `<td>${badge(it)}</td>`).join("")}</tr>
    ${row("Al contado", it => it.price_cash ?? null, eur, true)}
    ${row("Total en casa", it => priceOf(it) + extrasOf(it), eur, true)}
    ${row("Total financiado (60 meses)", it => it.analysis?.payment?.dealer_total ?? null, eur, true)}
    ${row("Frente al mercado", it => it.analysis?.pct ?? null, v => `${v > 0 ? "+" : ""}${v} %`, true)}
    ${me ? row("Tu cuota al mes", it => Math.round(it._me.quota), eur, true) + row("Uso al mes", it => Math.round(it._me.run.total), eur, true) : ""}
    ${row("Año", it => it.year ?? null, v => v, false)}
    ${row("Kilómetros", it => it.km ?? null, km, true)}
    ${row("Potencia", it => it.power_hp ?? null, v => `${v} CV`)}
    ${row("Combustible", it => fuelName(it) || null, esc)}
    ${row("Etiqueta DGT", it => it.dgt_label || null, esc)}
    ${row("Fiabilidad", it => it.score_breakdown?.fiabilidad ?? null, v => `${v}/12`, false)}
    ${row("Aparcamiento", it => [it.has_camera && "cámara", it.has_sensors && "sensores"].filter(Boolean).join(" y ") || "sin confirmar", esc)}
    ${row("Dónde", place, esc)}
    ${row("Puntos", it => it.score, v => `${v}/100`, false)}
    </tbody></table></div>`;
  openDialog("dlg-compare");
}

/* ------------------------------------------------------- Perfil y formularios */
function openDialog(id) {
  document.querySelectorAll("dialog[open]").forEach(d => d.id !== id && d.close());
  if (!$(id).open) $(id).showModal();
  $(id).scrollTop = 0;
}
function openProfile() {
  const p = P();
  $("profile-fields").innerHTML = PROFILE_FIELDS.map(([k, label, unit]) =>
    `<label>${label}<span class="unit"><input class="field" name="${k}" type="number" step="any" min="0" value="${p[k] || (DEFAULTS[k] ? p[k] : "")}"/><i>${unit}</i></span></label>`).join("");
  previewProfile();
  openDialog("dlg-profile");
}
function readProfileForm() {
  const out = {};
  for (const [k] of PROFILE_FIELDS) {
    const v = parseFloat($("profile-form").elements[k].value);
    out[k] = Number.isFinite(v) && v >= 0 ? v : 0;
  }
  if (!out.loan_months) out.loan_months = DEFAULTS.loan_months;
  return out;
}
function previewProfile() {
  const p = readProfileForm();
  if (!p.income) { $("profile-preview").textContent = "Pon tu sueldo para ver el resultado."; return; }
  const b = budgetSummary(p);
  const extra = p.extra_pay ? ` Las pagas extra suman unos ${eur(p.extra_pay / 12)} más al mes de media; no se cuentan aquí para ir sobre seguro.` : "";
  $("profile-preview").innerHTML = `Precio cómodo: <b>${eur(b.comfyPrice)}</b> · tope: <b>${eur(b.limitPrice)}</b>.${extra}`;
}
async function saveProfile(p) {
  profile = p;
  if (MODE === "local") await fetch("/api/profile", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(p || {}) }).catch(() => {});
  if (p) writeJson(PROFILE_KEY, p); else localStorage.removeItem(PROFILE_KEY);
  cars.forEach(decorate);
  renderAll();
}
function readFile(input, done) {
  const file = input.files?.[0];
  if (!file) return;
  file.text().then(t => done(JSON.parse(t))).catch(() => toast("Ese archivo no es válido"));
  input.value = "";
}
function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => { $("toast").hidden = true; }, 3200);
}

function overrides() {
  const out = {};
  for (const k of ["title", "price_cash", "price_financed", "km", "year", "province", "fuel"]) {
    const v = $(`w-${k}`).value.trim();
    if (v) out[k] = ["title", "province", "fuel"].includes(k) ? v : Number(v.replace(/[^\d]/g, ""));
  }
  return out;
}
async function addCar() {
  const url = $("w-url").value.trim();
  if (!/^https?:\/\//i.test(url)) return;
  const ov = overrides();
  const box = $("w-result");
  if (MODE === "static") {
    const body = [`url: ${url}`, ...Object.entries(ov).map(([k, v]) => `${k}: ${v}`)].join("\n");
    const issue = `${REPO_URL}/issues/new?labels=add-car&title=${encodeURIComponent(`[COCHE] ${ov.title || url}`.slice(0, 200))}&body=${encodeURIComponent(body)}`;
    box.innerHTML = `<p>Un último paso: pulsa el botón y luego <b>Create</b> en GitHub. En un par de minutos estará revisado aquí y en Telegram.</p><a class="btn primary" href="${esc(issue)}" target="_blank" rel="noopener">Enviar a revisar ↗</a><p class="soft">También puedes mandar el enlace a tu bot de Telegram.</p>`;
    return;
  }
  $("btn-w-add").disabled = true;
  box.innerHTML = '<p class="soft">Leyendo el anuncio…</p>';
  try {
    const res = await fetch("/api/watchlist", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url, overrides: ov }) });
    const d = await res.json();
    if (d.accepted && d.item) {
      await load(true);
      openDetail(d.item.id);
      toast("Coche añadido");
      $("add-form").reset();
      box.innerHTML = "";
    } else {
      box.innerHTML = `<p class="note bad"><b>No lo recomiendo.</b> ${esc(d.rejection_reason || d.error || "No cumple los filtros.")}</p>`;
    }
  } catch (_) {
    box.innerHTML = '<p class="note bad">No se ha podido analizar. Inténtalo otra vez.</p>';
  } finally {
    $("btn-w-add").disabled = false;
  }
}

async function setStatus(it, status) {
  if (MODE === "local") {
    const r = await fetch(`/api/listings/${it.id}/status`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }) });
    if (!r.ok) return toast("No se ha podido guardar");
    it.user_status = status;
  } else {
    prefs.statuses[it.id] = status;
    writeJson(PREFS_KEY, prefs);
  }
  renderAll();
}
async function saveNote(id, note) {
  const it = cars.find(c => c.id === id);
  if (!it) return;
  if (MODE === "local") {
    it.user_note = note;
    await fetch(`/api/listings/${id}/note`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ note }) });
  } else {
    prefs.notes[id] = note;
    writeJson(PREFS_KEY, prefs);
  }
  toast("Nota guardada");
}
function saveCompare() {
  prefs.compare = [...compare];
  writeJson(PREFS_KEY, prefs);
  renderAll();
}
function setBudget(b) {
  budget = b === "10k" ? "10k" : "15k";
  writeJson(BUDGET_KEY, budget);
  $("btn-budget-15k").classList.toggle("on", budget === "15k");
  $("btn-budget-10k").classList.toggle("on", budget === "10k");
  const max = budget === "10k" ? 11500 : 17000;
  $("r-price").max = max;
  $("r-price").value = max;
}
function resetFilters() {
  $("f-q").value = "";
  ["f-make", "f-fuel", "f-province", "f-source", "f-seller"].forEach(id => { $(id).value = ""; });
  ["f-cam", "f-highrel", "f-exc"].forEach(id => { $(id).checked = false; });
  $("r-price").value = $("r-price").max;
  $("r-km").value = 130000;
  $("r-year").value = 2014;
}

/* ----------------------------------------------------------------- Eventos */
const ACTIONS = {
  detail: it => openDetail(it.id),
  fav: it => setStatus(it, statusOf(it) === "favorite" ? "active" : "favorite"),
  drop: it => {
    const next = statusOf(it) === "discarded" ? "active" : "discarded";
    setStatus(it, next);
    toast(next === "discarded" ? "Descartado. Lo tienes en «Descartados»." : "Recuperado");
  },
  cmp: it => {
    if (compare.has(it.id)) compare.delete(it.id);
    else if (compare.size >= 4) return toast("Puedes comparar hasta 4 coches");
    else compare.add(it.id);
    saveCompare();
  },
  close: (_, el) => el.closest("dialog").close(),
  "open-add": () => openDialog("dlg-add"),
  "open-profile": openProfile,
  "clear-profile": () => { saveProfile(null); $("dlg-profile").close(); },
  "open-compare": openCompare,
  "clear-compare": () => { compare.clear(); saveCompare(); },
  more: () => { limit += PAGE; renderList(); },
  reset: () => { resetFilters(); limit = PAGE; renderAll(); },
  refresh: async () => { $("btn-refresh").disabled = true; await load(); $("btn-refresh").disabled = false; toast("Datos actualizados"); },
  scan: async () => { await fetch("/api/scan", { method: "POST" }); toast("Buscando en todas las webs: tarda un par de minutos"); setTimeout(() => load(true), 1200); },
  telegram: async () => { const r = await (await fetch("/api/telegram/test", { method: "POST" })).json(); toast(r.ok ? "Mensaje enviado a Telegram" : r.error || "No se ha podido enviar"); },
  "export-prefs": () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(prefs, null, 2)], { type: "application/json" }));
    a.download = "bot_coche_favoritos.json";
    a.click();
  },
};

document.addEventListener("click", ev => {
  const chip = ev.target.closest("[data-quick]");
  if (chip) { quick = chip.dataset.quick; limit = PAGE; return renderAll(); }
  const seg = ev.target.closest("[data-budget]");
  if (seg) { setBudget(seg.dataset.budget); limit = PAGE; renderHeader(); return renderAll(); }
  if (ev.target.matches("dialog")) return ev.target.close();
  const el = ev.target.closest("[data-act]");
  if (!el) return;
  const holder = el.closest("[data-id]");
  ACTIONS[el.dataset.act]?.(holder ? cars.find(c => c.id === Number(holder.dataset.id)) : null, el);
});
document.addEventListener("error", ev => {
  if (ev.target.tagName === "IMG") {
    const ph = document.createElement("div");
    ph.className = "nophoto";
    ph.textContent = "🚗";
    ev.target.replaceWith(ph);
  }
}, true);
document.addEventListener("change", ev => {
  if (ev.target.id === "note") saveNote(Number(ev.target.dataset.id), ev.target.value);
  if (ev.target.closest(".finder")) { limit = PAGE; renderAll(); }
});
$("f-q").addEventListener("input", () => { clearTimeout(load.q); load.q = setTimeout(() => { limit = PAGE; renderAll(); }, 160); });
["r-price", "r-km", "r-year"].forEach(id => $(id).addEventListener("input", () => { limit = PAGE; renderAll(); }));
$("profile-form").addEventListener("input", previewProfile);
$("profile-form").addEventListener("submit", () => { saveProfile(readProfileForm()); toast("Presupuesto guardado solo en este dispositivo"); });
$("add-form").addEventListener("submit", ev => { ev.preventDefault(); addCar(); });
$("import-profile").addEventListener("change", ev => readFile(ev.target, d => { saveProfile({ ...DEFAULTS, ...d }); openProfile(); }));
$("import-prefs").addEventListener("change", ev => readFile(ev.target, d => {
  prefs = { statuses: d.statuses || {}, notes: d.notes || {}, compare: d.compare || [] };
  compare = new Set(prefs.compare);
  saveCompare();
  toast("Copia recuperada");
}));

(async () => {
  compare = new Set(prefs.compare);
  const hash = location.hash.replace("#", "");
  const saved = readJson(BUDGET_KEY);
  setBudget(["10k", "15k"].includes(hash) ? hash : saved || "15k");
  await loadProfile();
  renderSituation();
  await load();
  setInterval(() => { if (!document.querySelector("dialog[open]") && !document.hidden) load(true); }, MODE === "local" ? 60000 : 600000);
})();
