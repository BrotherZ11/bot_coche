"""Orquestador de escaneo multiplataforma, puntuacion, alertas y exportacion."""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Callable

from .config import Settings
from .database import Database, utc_now_iso
from .detail_enricher import enrich_listings
from .models import RawListing
from .notifier import TelegramNotifier, should_notify_listing
from .scoring import score_listing
from .scrapers.andalucia_dealers import fetch_andalucia_dealers
from .scrapers.autocasion import fetch_autocasion
from .scrapers.autohero import fetch_autohero
from .scrapers.autoscout24 import fetch_autoscout24
from .scrapers.clicars import fetch_clicars
from .scrapers.coches_com import fetch_coches_com
from .scrapers.custom_watchlist import fetch_watchlist
from .scrapers.driveris import fetch_driveris
from .scrapers.flexicar import fetch_flexicar
from .scrapers.mp_automocion import fetch_mp_automocion
from .scrapers.ocasionplus import fetch_ocasionplus
from .scrapers.wallapop import fetch_wallapop
from .scrapers.web_discovery import fetch_web_discovery

SCRAPER_REGISTRY: dict[str, Callable[[Settings], list[RawListing]]] = {
    "wallapop": fetch_wallapop,
    "autoscout24": fetch_autoscout24,
    "coches_com": fetch_coches_com,
    "autocasion": fetch_autocasion,
    "mp_automocion": fetch_mp_automocion,
    "andalucia_dealers": fetch_andalucia_dealers,
    "ocasionplus": fetch_ocasionplus,
    "clicars": fetch_clicars,
    "flexicar": fetch_flexicar,
    "driveris": fetch_driveris,
    "autohero": fetch_autohero,
    "web_discovery": fetch_web_discovery,
    "watchlist": fetch_watchlist,
}


@dataclass
class ScanSummary:
    total_raw: int
    total_scored: int
    new_saved: int
    price_drops: int
    notified: int
    enriched: int
    source_stats: dict[str, dict]


def export_static_ranking(db: Database, settings: Settings) -> str:
    """Genera docs/index.html con el ranking actualizado para GitHub Pages / acceso directo."""
    settings.docs_dir.mkdir(parents=True, exist_ok=True)
    rows = db.get_listings(tab="ranking", limit=80)
    stats = db.get_stats()
    generated_at = utc_now_iso()

    cards_html: list[str] = []
    for idx, r in enumerate(rows, 1):
        title = html.escape(str(r.get("title") or ""))
        url = html.escape(str(r.get("url") or ""))
        prov = html.escape(str(r.get("province") or r.get("city") or "España"))
        source = html.escape(str(r.get("source") or ""))
        fuel = html.escape(str(r.get("fuel") or "N/D"))
        dgt = html.escape(str(r.get("dgt_label") or "-"))
        price_val = r.get("effective_price")
        price_str = f"{price_val:,} €".replace(",", ".") if price_val else "N/D"
        km_val = r.get("km")
        km_str = f"{km_val:,} km".replace(",", ".") if km_val is not None else "N/D"
        year = r.get("year") or "N/D"
        img = html.escape(str(r.get("image_url") or ""))
        eq_tags = ", ".join(r.get("equipment_tags") or []) or (
            "Probable" if r.get("equipment_status") == "probable" else "Sin confirmar"
        )
        exc_badge = (
            f"<span class='badge badge-exc'>⭐ Excepción: {html.escape(r.get('exception_reason') or '')}</span>"
            if r.get("is_exception")
            else ""
        )
        drop_badge = (
            f"<span class='badge badge-drop'>📉 -{r['price_drop_eur']:,} €</span>".replace(",", ".")
            if (r.get("price_drop_eur") or 0) > 0
            else ""
        )
        warn_html = (
            "<div class='warn'>⚠️ " + html.escape(" · ".join(r.get("warnings") or [])) + "</div>"
            if r.get("warnings")
            else ""
        )
        pros_html = (
            "<div class='pros'>✅ " + html.escape(" · ".join(r.get("pros") or [])) + "</div>"
            if r.get("pros")
            else ""
        )
        img_tag = f"<img src='{img}' alt='{title}' loading='lazy'/>" if img else "<div class='no-img'>🚗</div>"
        cards_html.append(
            f"""
            <article class="card">
              <div class="thumb">{img_tag}<span class="rank">#{idx}</span><span class="score">{r['score']} pts</span></div>
              <div class="body">
                <div class="top-row"><h3><a href="{url}" target="_blank" rel="noopener">{title}</a></h3><span class="price">{price_str}</span></div>
                <div class="meta">📅 {year} · 🛣 {km_str} · ⛽ {fuel} · 🏷 {dgt} · 📍 {prov} · 🏢 {source}</div>
                <div class="badges"><span class="badge">📷 {html.escape(eq_tags)}</span>{exc_badge}{drop_badge}</div>
                {pros_html}{warn_html}
              </div>
            </article>
            """
        )

    html_doc = f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <title>bot_coche — Ranking Automáticos &lt;15.000€</title>
  <style>
    body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#0f172a;color:#e2e8f0;margin:0;padding:24px;}}
    .wrap{{max-width:1050px;margin:0 auto;}}
    header{{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;margin-bottom:20px;border-bottom:1px solid #1e293b;padding-bottom:14px;}}
    h1{{margin:0;font-size:1.45rem;}}
    .stats{{color:#94a3b8;font-size:.9rem;}}
    .grid{{display:grid;gap:14px;}}
    .card{{display:grid;grid-template-columns:190px 1fr;gap:14px;background:#1e293b;border:1px solid #334155;border-radius:12px;overflow:hidden;padding:12px;}}
    @media(max-width:680px){{.card{{grid-template-columns:1fr;}}}}
    .thumb{{position:relative;height:130px;background:#0b1220;border-radius:8px;overflow:hidden;display:flex;align-items:center;justify-content:center;}}
    .thumb img{{width:100%;height:100%;object-fit:cover;}}
    .no-img{{font-size:2.4rem;}}
    .rank{{position:absolute;top:6px;left:6px;background:rgba(15,23,42,.85);padding:2px 8px;border-radius:999px;font-weight:700;font-size:.8rem;}}
    .score{{position:absolute;bottom:6px;right:6px;background:#16a34a;color:#fff;padding:3px 9px;border-radius:999px;font-weight:700;font-size:.85rem;}}
    .top-row{{display:flex;justify-content:space-between;gap:12px;align-items:flex-start;}}
    h3{{margin:0;font-size:1.05rem;}}
    h3 a{{color:#f8fafc;text-decoration:none;}}
    h3 a:hover{{text-decoration:underline;color:#38bdf8;}}
    .price{{font-size:1.15rem;font-weight:800;color:#38bdf8;white-space:nowrap;}}
    .meta{{color:#cbd5e1;font-size:.88rem;margin:6px 0;}}
    .badges{{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0;}}
    .badge{{background:#334155;padding:2px 8px;border-radius:6px;font-size:.78rem;}}
    .badge-exc{{background:#854d0e;color:#fef08a;}}
    .badge-drop{{background:#14532d;color:#bbf7d0;}}
    .pros{{color:#86efac;font-size:.83rem;margin-top:4px;}}
    .warn{{color:#fde047;font-size:.83rem;margin-top:4px;}}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>🚗 Ranking Automáticos (&lt;15.000 € · &lt;100.000 km · Cámara/Pantalla)</h1>
        <div class="stats">Setenil de las Bodegas / Ronda / Ronda–Málaga / Viajes · Actualizado: {generated_at}</div>
      </div>
      <div class="stats">En ranking: <b>{stats.get('ranking_count', 0)}</b> · Total BD: <b>{stats.get('total', 0)}</b></div>
    </header>
    <section class="grid">{''.join(cards_html) or '<p>No hay anuncios todavía.</p>'}</section>
  </div>
</body>
</html>"""

    out_path = settings.docs_dir / "index.html"
    out_path.write_text(html_doc, encoding="utf-8")
    return str(out_path)


def run_scan(
    settings: Settings,
    sources: list[str] | None = None,
    send_notifications: bool = True,
    export_static: bool = True,
) -> ScanSummary:
    db = Database(settings.db_path)
    was_empty = db.count_listings() == 0
    notifier = TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)

    selected_sources = sources or list(SCRAPER_REGISTRY.keys())
    all_raw: list[RawListing] = []
    source_stats: dict[str, dict] = {}

    for src in selected_sources:
        fn = SCRAPER_REGISTRY.get(src)
        if not fn:
            continue
        started = utc_now_iso()
        try:
            items = fn(settings)
            finished = utc_now_iso()
            all_raw.extend(items)
            source_stats[src] = {"status": "ok", "found": len(items), "new": 0, "error": ""}
        except Exception as exc:
            finished = utc_now_iso()
            err = f"{type(exc).__name__}: {exc}"
            source_stats[src] = {"status": "error", "found": 0, "new": 0, "error": err}
            db.record_source_run(src, started, finished, "error", 0, 0, err)

    enriched = enrich_listings(all_raw, settings)

    total_scored = 0
    new_saved = 0
    price_drops = 0
    notified = 0
    pending_new_notify: list[tuple[dict, int]] = []

    for raw in all_raw:
        scored = score_listing(raw, settings)
        if scored is None:
            continue
        total_scored += 1
        listing_id, is_new, drop_delta = db.upsert_listing(scored)
        if is_new:
            new_saved += 1
            if raw.source in source_stats:
                source_stats[raw.source]["new"] += 1
        if drop_delta > 0:
            price_drops += 1

        row = db.get_listing_by_id(listing_id)
        if row and send_notifications and notifier.is_configured:
            if should_notify_listing(row, settings, is_new=is_new, price_drop_delta=drop_delta):
                pending_new_notify.append((row, drop_delta if not is_new else 0))

    # Registrar ejecuciones exitosas en source_runs
    now_iso = utc_now_iso()
    for src, st in source_stats.items():
        if st["status"] == "ok":
            db.record_source_run(src, now_iso, now_iso, "ok", st["found"], st["new"], "")

    if send_notifications and notifier.is_configured and pending_new_notify:
        if was_empty:
            top_rows = db.get_listings(tab="ranking", limit=5)
            if notifier.send_initial_digest(top_rows):
                notified = len(top_rows)
                for r in top_rows:
                    db.mark_notified(int(r["id"]), r.get("effective_price"))
        else:
            # Limitar a max 8 alertas por ciclo para no inundar el movil
            pending_new_notify.sort(key=lambda x: int(x[0].get("score") or 0), reverse=True)
            for row, drop_delta in pending_new_notify[:8]:
                reason = "price_drop" if drop_delta > 0 else "new"
                if notifier.send_listing_alert(row, reason=reason, price_drop_delta=drop_delta):
                    notified += 1
                    db.mark_notified(int(row["id"]), row.get("effective_price"))

    if export_static:
        export_static_ranking(db, settings)

    return ScanSummary(
        total_raw=len(all_raw),
        total_scored=total_scored,
        new_saved=new_saved,
        price_drops=price_drops,
        notified=notified,
        enriched=enriched,
        source_stats=source_stats,
    )
