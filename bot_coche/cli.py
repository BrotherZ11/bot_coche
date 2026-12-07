"""Interfaz de linea de comandos para bot_coche."""

from __future__ import annotations

import argparse
from rich.console import Console
from rich.table import Table

from .config import Settings
from .database import Database
from .notifier import TelegramNotifier
from .runner import SCRAPER_REGISTRY, export_static_ranking, run_scan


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
        status_str = "[green]OK[/green]" if st["status"] == "ok" else "[red]ERROR[/red]"
        table.add_row(src, status_str, str(st["found"]), str(st["new"]), st["error"][:60])
    console.print(table)
    console.print(
        f"[bold]Total válidos:[/bold] {summary.total_scored} | "
        f"[bold]Nuevos:[/bold] {summary.new_saved} | "
        f"[bold]Bajadas:[/bold] {summary.price_drops} | "
        f"[bold]Enriquecidos:[/bold] {summary.enriched} | "
        f"[bold]Notificados:[/bold] {summary.notified}"
    )
    return 0


def _cmd_ranking(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    db = Database(settings.db_path)
    rows = db.get_listings(
        tab=args.tab,
        andalucia_only=args.andalucia,
        limit=args.limit,
    )
    console = Console()
    table = Table(title=f"Ranking bot_coche ({args.tab}) — Top {len(rows)}")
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
        if r.get("is_exception"):
            title = f"[yellow]⭐ {title}[/yellow]"
        table.add_row(
            str(i),
            str(r["score"]),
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


def _cmd_serve(_: argparse.Namespace) -> int:
    from .web.app import run_server_with_scheduler

    run_server_with_scheduler()
    return 0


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

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
