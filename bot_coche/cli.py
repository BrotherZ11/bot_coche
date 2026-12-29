"""Interfaz de linea de comandos para bot_coche."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
from rich.console import Console
from rich.table import Table

from .config import Settings
from .database import Database
from .detail_enricher import failures, verify_listings_liveness
from .notifier import TelegramNotifier, format_url_analysis_reply
from .runner import SCRAPER_REGISTRY, export_static_ranking, run_scan
from .scrapers.custom_watchlist import analyze_and_save_url


def _cmd_scan(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    console = Console()
    sources = args.sources.split(",") if args.sources else None
    console.print("[bold cyan]Iniciando escaneo multiplataforma...[/bold cyan]")
    summary = run_scan(
        settings,
        sources=sources,
        send_notifications=not args.no_notify,
        export_static=True,
    )

    table = Table(title="Resumen por plataforma")
    table.add_column("Fuente")
    table.add_column("Estado")
    table.add_column("Encontrados", justify="right")
    table.add_column("Nuevos", justify="right")
    table.add_column("Detalle")
    for src, st in summary.source_stats.items():
        status_str = {"ok": "[green]OK[/green]", "blocked": "[yellow]BLOQUEADO[/yellow]", "empty": "[yellow]VACÍO[/yellow]"}.get(
            st["status"], "[red]ERROR[/red]"
        )
        table.add_row(src, status_str, str(st["found"]), str(st["new"]), st["error"][:60])
    console.print(table)
    console.print(
        f"[bold]Total válidos:[/bold] {summary.total_scored} | "
        f"[bold]Nuevos:[/bold] {summary.new_saved} | "
        f"[bold]Bajadas:[/bold] {summary.price_drops} | "
        f"[bold]Enriquecidos:[/bold] {summary.enriched} | "
        f"[bold]Retirados purgados:[/bold] {summary.dead_removed} | "
        f"[bold]Notificados:[/bold] {summary.notified}"
    )
    if failures:
        console.print("Fichas sin abrir: " + " · ".join(f"{k} ×{n}" for k, n in failures.most_common(8)))
    return 0


def _cmd_ranking(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    db = Database(settings.db_path)
    budget = getattr(args, "budget", "15k")
    rows = db.get_best(budget=budget, limit=args.limit) if args.tab == "ranking" and not args.andalucia else db.get_listings(
        tab=args.tab,
        andalucia_only=args.andalucia,
        limit=args.limit,
        budget=budget,
    )
    console = Console()
    table = Table(title=f"Ranking bot_coche ({args.tab} · {budget}) — Top {len(rows)}")
    table.add_column("#", justify="right")
    table.add_column("Pts", justify="right")
    table.add_column("Coche")
    table.add_column("Precio", justify="right")
    table.add_column("Km", justify="right")
    table.add_column("Año", justify="right")
    table.add_column("Equipo")
    table.add_column("Provincia")
    table.add_column("Fuente")

    for i, r in enumerate(rows, 1):
        price = f"{r['effective_price']:,} €".replace(",", ".") if r.get("effective_price") else "N/D"
        km = f"{r['km']:,}".replace(",", ".") if r.get("km") is not None else "N/D"
        eq = ", ".join(r.get("equipment_tags") or []) or r.get("equipment_status", "")
        title = r["title"][:42]
        is_exc = r.get("is_exception_10k") if budget == "10k" else r.get("is_exception")
        sc_val = r.get("score_10k") if (budget == "10k" and r.get("score_10k") is not None) else r["score"]
        if is_exc:
            title = f"[yellow]⭐ {title}[/yellow]"
        table.add_row(
            str(i),
            str(sc_val),
            title,
            price,
            km,
            str(r.get("year") or "N/D"),
            eq[:24],
            r.get("province") or "-",
            r["source"],
        )
    console.print(table)
    return 0


def _cmd_detect_chat_id(_: argparse.Namespace) -> int:
    settings = Settings.from_env()
    if not settings.telegram_bot_token:
        print("Falta TELEGRAM_BOT_TOKEN en .env")
        return 1
    chats = TelegramNotifier.detect_chat_id(settings.telegram_bot_token)
    if not chats:
        print("No hay mensajes recientes. Envia primero 'hola' a tu bot en Telegram y vuelve a ejecutar.")
        return 1
    for c in chats:
        print(f"CHAT_ID={c['id']} | tipo={c['type']} | nombre={c['title']}")
    return 0


def _cmd_test_telegram(_: argparse.Namespace) -> int:
    settings = Settings.from_env()
    notifier = TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)
    if not notifier.is_configured:
        print("Falta TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en .env")
        return 1
    ok = notifier.send_text("✅ <b>bot_coche conectado</b>\nLas alertas de coches automáticos ya están activas.")
    print("Enviado OK" if ok else "Error al enviar")
    return 0 if ok else 1


def _cmd_export_static(_: argparse.Namespace) -> int:
    settings = Settings.from_env()
    db = Database(settings.db_path)
    out = export_static_ranking(db, settings)
    print(f"Exportado: {out}")
    return 0


def _cmd_cleanup(_: argparse.Namespace) -> int:
    settings = Settings.from_env()
    db = Database(settings.db_path)
    console = Console()
    clean_res = db.deduplicate_and_clean_db()
    rescore_res = db.reconcile_and_rescore_db(settings)
    live_res = verify_listings_liveness(db, settings, seen_keys=set(), max_checks=400)
    stale_cnt = db.prune_stale_listings(max_age_days=3)
    purged_disc = db.purge_old_discarded(max_age_days=7)
    db.analyze_all()
    out = export_static_ranking(db, settings)
    console.print(
        f"[bold green]Limpieza completada:[/bold green] "
        f"re-auditados/eliminados={rescore_res['removed']} | "
        f"duplicados/manuales={clean_res['merged_dupes'] + clean_res['removed_manual']} | "
        f"comprobados_url={live_res['checked']} (retirados={live_res['removed_dead']}, vivos={live_res['confirmed_live']}, bloqueados={live_res['skipped_blocked']}) | "
        f"caducados_3d={stale_cnt} | purgados_disc={purged_disc} | exportado={out}"
    )
    return 0


def _cmd_serve(_: argparse.Namespace) -> int:
    from .web.app import run_server_with_scheduler

    run_server_with_scheduler()
    return 0


def parse_issue_car_submission(issue_title: str, issue_body: str) -> tuple[str, dict]:
    """Extrae URL y overrides tipo 'key: value' desde un Issue de GitHub o texto."""
    combined = f"{issue_title or ''}\n{issue_body or ''}"
    m_url = re.search(r"https?://[^\s<>\"']+", combined)
    url = m_url.group(0).rstrip(".,);]") if m_url else ""
    overrides: dict = {}
    key_map = {
        "title": "title",
        "titulo": "title",
        "price_cash": "price_cash",
        "precio": "price_cash",
        "contado": "price_cash",
        "price_financed": "price_financed",
        "financiado": "price_financed",
        "km": "km",
        "kilometros": "km",
        "year": "year",
        "ano": "year",
        "año": "year",
        "province": "province",
        "provincia": "province",
        "fuel": "fuel",
        "combustible": "fuel",
        "hp": "power_hp",
        "cv": "power_hp",
        "camera": "has_camera",
        "camara": "has_camera",
        "screen": "has_screen",
        "pantalla": "has_screen",
    }
    for line in (issue_body or "").splitlines():
        if ":" not in line:
            continue
        k_raw, v_raw = line.split(":", 1)
        k_norm = k_raw.strip().lower()
        v_clean = v_raw.strip()
        if k_norm in key_map and v_clean:
            dest = key_map[k_norm]
            if dest in ("has_camera", "has_screen"):
                overrides[dest] = v_clean.lower() in ("1", "true", "si", "sí", "yes")
            else:
                overrides[dest] = v_clean
    return url, overrides


def _cmd_add_url(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    db = Database(settings.db_path)
    console = Console()

    url = (args.url or "").strip()
    overrides: dict = {}
    if getattr(args, "from_issue_env", False):
        parsed_url, parsed_ov = parse_issue_car_submission(
            os.getenv("ISSUE_TITLE", ""),
            os.getenv("ISSUE_BODY", ""),
        )
        url = url or parsed_url
        overrides.update(parsed_ov)

    for k, attr in (
        ("title", "title"),
        ("price_cash", "price_cash"),
        ("price_financed", "price_financed"),
        ("km", "km"),
        ("year", "year"),
        ("province", "province"),
        ("fuel", "fuel"),
        ("power_hp", "hp"),
    ):
        val = getattr(args, attr, None)
        if val not in (None, ""):
            overrides[k] = val
    if args.camera:
        overrides["has_camera"] = True
    if args.screen:
        overrides["has_screen"] = True

    res = analyze_and_save_url(
        url,
        settings,
        db,
        overrides=overrides or None,
        save_to_watchlist=not args.no_save,
    )
    if res.get("accepted"):
        export_static_ranking(db, settings)
        it = res["item"]
        console.print(
            f"[green]✅ Añadido al ranking:[/green] {it['title']} · "
            f"[bold]{it['score']}/100[/bold] (Puesto #{res.get('rank_pos') or '?'}) · "
            f"{it['effective_price']} €"
        )
    else:
        console.print(f"[yellow]⚠️ No añadido:[/yellow] {res.get('rejection_reason') or res.get('error')}")

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")

    if args.notify:
        notifier = TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id)
        if notifier.is_configured:
            notifier.send_text(format_url_analysis_reply(res, settings.dashboard_public_url))

    return 0 if res.get("accepted") or res.get("saved") else 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="bot_coche", description="Buscador continuo de coches automaticos")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="Ejecuta un escaneo completo")
    p_scan.add_argument("--no-notify", action="store_true", help="No enviar alertas a Telegram")
    p_scan.add_argument(
        "--sources",
        default="",
        help=f"Fuentes separadas por coma ({','.join(SCRAPER_REGISTRY.keys())})",
    )
    p_scan.set_defaults(func=_cmd_scan)

    p_rank = sub.add_parser("ranking", help="Muestra el ranking actual en consola")
    p_rank.add_argument("--limit", type=int, default=20)
    p_rank.add_argument("--tab", default="ranking", choices=["ranking", "budget", "exceptions", "favorites", "drops"])
    p_rank.add_argument("--budget", default="15k", choices=["15k", "10k"])
    p_rank.add_argument("--andalucia", action="store_true")
    p_rank.set_defaults(func=_cmd_ranking)

    p_serve = sub.add_parser("serve", help="Arranca dashboard web + planificador continuo")
    p_serve.set_defaults(func=_cmd_serve)

    p_det = sub.add_parser("detect-chat-id", help="Detecta tu TELEGRAM_CHAT_ID")
    p_det.set_defaults(func=_cmd_detect_chat_id)

    p_test = sub.add_parser("test-telegram", help="Envia un mensaje de prueba a Telegram")
    p_test.set_defaults(func=_cmd_test_telegram)

    p_exp = sub.add_parser("export-static", help="Regenera docs/index.html")
    p_exp.set_defaults(func=_cmd_export_static)

    p_cln = sub.add_parser("cleanup", help="Audita fiabilidad y verifica anuncios vivos en la BD")
    p_cln.set_defaults(func=_cmd_cleanup)

    p_add = sub.add_parser("add-url", help="Analiza, valora y añade una URL concreta al ranking")
    p_add.add_argument("url", nargs="?", default="", help="URL del anuncio a analizar")
    p_add.add_argument("--title", default="")
    p_add.add_argument("--price-cash", type=int, default=None)
    p_add.add_argument("--price-financed", type=int, default=None)
    p_add.add_argument("--km", type=int, default=None)
    p_add.add_argument("--year", type=int, default=None)
    p_add.add_argument("--province", default="")
    p_add.add_argument("--fuel", default="")
    p_add.add_argument("--hp", type=int, default=None)
    p_add.add_argument("--camera", action="store_true")
    p_add.add_argument("--screen", action="store_true")
    p_add.add_argument("--notify", action="store_true", help="Enviar análisis a Telegram")
    p_add.add_argument("--no-save", action="store_true", help="No guardar en data/watchlist.json")
    p_add.add_argument("--from-issue-env", action="store_true", help="Leer ISSUE_TITLE e ISSUE_BODY del entorno")
    p_add.add_argument("--json-out", default="", help="Ruta para guardar el resultado JSON")
    p_add.set_defaults(func=_cmd_add_url)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
