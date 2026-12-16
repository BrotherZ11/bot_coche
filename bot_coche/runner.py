"""Orquestador de escaneo multiplataforma, puntuacion, alertas y exportacion."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .config import Settings
from .database import Database, utc_now_iso
from .detail_enricher import enrich_listings, verify_listings_liveness
from .models import RawListing
from .notifier import TelegramNotifier, format_top10_ranking, format_url_analysis_reply, should_notify_listing
from .scoring import score_listing
from .scrapers.andalucia_dealers import fetch_andalucia_dealers
from .scrapers.autocasion import fetch_autocasion
from .scrapers.autohero import fetch_autohero
from .scrapers.autoscout24 import fetch_autoscout24
from .scrapers.clicars import fetch_clicars
from .scrapers.coches_com import fetch_coches_com
from .scrapers.custom_watchlist import analyze_and_save_url, fetch_watchlist
from .scrapers.driveris import fetch_driveris
from .scrapers.flexicar import fetch_flexicar
from .scrapers.mp_automocion import fetch_mp_automocion
from .scrapers.ocasionplus import fetch_ocasionplus
from .scrapers.syrsa_yamovil import fetch_syrsa_yamovil
from .scrapers.wallapop import fetch_wallapop
from .scrapers.web_discovery import fetch_web_discovery

SCRAPER_REGISTRY: dict[str, Callable[[Settings], list[RawListing]]] = {
    "wallapop": fetch_wallapop,
    "autoscout24": fetch_autoscout24,
    "coches_com": fetch_coches_com,
    "autocasion": fetch_autocasion,
    "mp_automocion": fetch_mp_automocion,
    "andalucia_dealers": fetch_andalucia_dealers,
    "syrsa_yamovil": fetch_syrsa_yamovil,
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
    dead_removed: int = 0


def export_static_ranking(db: Database, settings: Settings) -> str:
    """Genera docs/index.html, docs/data.json y estaticos con TODOS los coches para GitHub Pages."""
    settings.docs_dir.mkdir(parents=True, exist_ok=True)
    generated_at = utc_now_iso()
    items = db.get_all_listings_for_export()
    stats = db.get_stats()
    sources = db.get_latest_source_runs()

    payload = {
        "mode": "static",
        "generated_at": generated_at,
        "settings": {
            "max_price_eur": settings.max_price_eur,
            "exception_max_price_eur": settings.exception_max_price_eur,
            "budget10_max_price_eur": settings.budget10_max_price_eur,
            "budget10_exception_max_price_eur": settings.budget10_exception_max_price_eur,
            "max_km": settings.max_km,
            "exception_max_km": settings.exception_max_km,
            "scan_interval_minutes": settings.scan_interval_minutes,
        },
        "stats": stats,
        "sources": sources,
        "items": items,
    }
    (settings.docs_dir / "data.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )

    web_dir = Path(__file__).resolve().parent / "web"
    static_dir = web_dir / "static"
    for asset in ("styles.css", "app.js"):
        src_asset = static_dir / asset
        if src_asset.exists():
            shutil.copy2(src_asset, settings.docs_dir / asset)

    env = Environment(
        loader=FileSystemLoader(str(web_dir / "templates")),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("dashboard.html")
    html_doc = template.render(
        mode="static",
        css_href="./styles.css",
        js_src="./app.js",
        data_url="./data.json",
        repo_url="https://github.com/BrotherZ11/bot_coche",
        max_price=settings.max_price_eur,
        max_km=settings.max_km,
        interval_min=60,
    )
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

    if send_notifications and notifier.is_configured:
        try:
            last_upd = int(db.get_meta("telegram_last_update_id", "0") or 0)
            incoming_urls, new_last = notifier.fetch_incoming_urls(last_upd)
            if new_last > last_upd:
                db.set_meta("telegram_last_update_id", str(new_last))
            for in_url, _ in incoming_urls[:5]:
                res = analyze_and_save_url(in_url, settings, db, save_to_watchlist=True)
                notifier.send_text(format_url_analysis_reply(res, settings.dashboard_public_url))
        except Exception:
            pass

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

    existing_keys = {(r.source, r.external_id) for r in all_raw}
    unverified_cached = [
        r for r in db.get_unverified_autoscout_rows(40)
        if (r.source, r.external_id) not in existing_keys
    ]
    all_raw.extend(unverified_cached)

    enriched = enrich_listings(all_raw, settings)

    total_scored = 0
    new_saved = 0
    price_drops = 0
    notified = 0
    pending_new_notify: list[tuple[dict, int]] = []

    for raw in all_raw:
        scored = score_listing(raw, settings)
        if scored is None:
            db.delete_by_source_key(raw.source, raw.external_id)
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
    ok_sources = 0
    for src, st in source_stats.items():
        if st["status"] == "ok":
            ok_sources += 1
            db.record_source_run(src, now_iso, now_iso, "ok", st["found"], st["new"], "")

    seen_keys = {(r.source, r.external_id) for r in all_raw}
    if ok_sources >= 3:
        db.prune_stale_listings(max_age_days=3)

    db.deduplicate_and_clean_db()
    db.reconcile_and_rescore_db(settings)
    liveness = verify_listings_liveness(db, settings, seen_keys=seen_keys, max_checks=150)
    db.purge_old_discarded(max_age_days=7)

    top10_rows = db.get_listings(tab="ranking", budget="15k", limit=10)
    rank_by_id = {int(r["id"]): idx for idx, r in enumerate(top10_rows, 1)}
    top10_10k_rows = db.get_listings(tab="ranking", budget="10k", limit=10)
    rank10k_by_id = {int(r["id"]): idx for idx, r in enumerate(top10_10k_rows, 1)}

    if send_notifications and notifier.is_configured and pending_new_notify:
        if was_empty:
            if notifier.send_top10_ranking(
                top10_rows,
                highlight_ids=set(rank_by_id.keys()),
                dashboard_url=settings.dashboard_public_url,
            ):
                notified = len(top10_rows)
                for r in top10_rows:
                    db.mark_notified(int(r["id"]), r.get("effective_price"))
        else:
            # Limitar a max 8 alertas por ciclo para no inundar el movil
            pending_new_notify.sort(key=lambda x: int(x[0].get("score") or 0), reverse=True)
            entered_top10_ids: set[int] = set()
            entered_top10_10k_ids: set[int] = set()
            for row, drop_delta in pending_new_notify[:8]:
                rid = int(row["id"])
                fresh_row = db.get_listing_by_id(rid)
                if not fresh_row or fresh_row.get("user_status") == "discarded":
                    continue
                reason = "price_drop" if drop_delta > 0 else "new"
                rank_pos = rank_by_id.get(rid)
                rank_pos_10k = rank10k_by_id.get(rid)
                if notifier.send_listing_alert(
                    fresh_row,
                    reason=reason,
                    price_drop_delta=drop_delta,
                    rank_pos=rank_pos or rank_pos_10k,
                ):
                    notified += 1
                    db.mark_notified(rid, fresh_row.get("effective_price"))
                    if rank_pos is not None:
                        entered_top10_ids.add(rid)
                    if rank_pos_10k is not None:
                        entered_top10_10k_ids.add(rid)

            if entered_top10_ids:
                notifier.send_top10_ranking(
                    top10_rows,
                    highlight_ids=entered_top10_ids,
                    dashboard_url=settings.dashboard_public_url,
                )
            if entered_top10_10k_ids:
                notifier.send_text(
                    format_top10_ranking(
                        top10_10k_rows,
                        highlight_ids=entered_top10_10k_ids,
                        dashboard_url=settings.dashboard_public_url,
                        heading="🏷️ <b>RANKING PRESUPUESTO ≤ 10.000 € — TOP 10</b>",
                        use_10k_score=True,
                    )
                )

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
        dead_removed=liveness.get("removed_dead", 0),
    )
