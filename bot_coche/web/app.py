"""Aplicacion web Starlette + planificador continuo APScheduler."""

from __future__ import annotations

import contextlib
import json
import threading
from pathlib import Path
from typing import Any

import uvicorn
from apscheduler.schedulers.background import BackgroundScheduler
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from ..config import Settings
from ..database import Database, utc_now_iso
from ..finance import assumptions
from ..notifier import TelegramNotifier
from ..runner import export_static_ranking, run_scan, slim_item
from ..scrapers.custom_watchlist import (
    analyze_and_save_url,
    fetch_single_url,
    load_watchlist_entries,
    load_watchlist_urls,
)

LOCAL_HOSTS = ("127.0.0.1", "localhost", "testserver")
WEB_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))


class ScanCoordinator:
    """Coordina escaneos manuales y automaticos evitando solapamientos."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.lock = threading.Lock()
        self.is_scanning = False
        self.last_scan_at: str = ""
        self.last_summary: dict[str, Any] = {}
        self.last_error: str = ""
        self.scheduler: BackgroundScheduler | None = None

    def trigger_async(self) -> bool:
        if self.is_scanning:
            return False
        t = threading.Thread(target=self.run_once, daemon=True)
        t.start()
        return True

    def run_once(self) -> None:
        if not self.lock.acquire(blocking=False):
            return
        self.is_scanning = True
        self.last_error = ""
        try:
            summary = run_scan(
                self.settings,
                send_notifications=self.settings.send_telegram_in_local_server,
                export_static=True,
            )
            self.last_scan_at = utc_now_iso()
            self.last_summary = {
                "total_raw": summary.total_raw,
                "total_scored": summary.total_scored,
                "new_saved": summary.new_saved,
                "price_drops": summary.price_drops,
                "notified": summary.notified,
                "enriched": summary.enriched,
            }
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
        finally:
            self.is_scanning = False
            self.lock.release()


def create_app(settings: Settings | None = None, with_scheduler: bool = False) -> Starlette:
    use_env_reload = settings is None
    cfg = settings or Settings.from_env()
    db = Database(cfg.db_path)
    coordinator = ScanCoordinator(cfg)

    def _effective_cfg() -> Settings:
        if use_env_reload:
            fresh = Settings.from_env()
            coordinator.settings = fresh
            return fresh
        return cfg

    async def index(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request,
            "dashboard.html",
            {
                "mode": "local",
                "css_href": "/static/styles.css",
                "js_src": "/static/app.js",
                "data_url": "/api/export",
                "repo_url": "https://github.com/BrotherZ11/bot_coche",
                "max_price": cfg.max_price_eur,
                "max_km": cfg.max_km,
                "interval_min": cfg.scan_interval_minutes,
            },
        )

    async def api_export(_: Request) -> JSONResponse:
        active_cfg = _effective_cfg()
        next_run = None
        if coordinator.scheduler:
            job = coordinator.scheduler.get_job("car_scan")
            if job and job.next_run_time:
                next_run = job.next_run_time.isoformat()

        notifier = TelegramNotifier(active_cfg.telegram_bot_token, active_cfg.telegram_chat_id)
        return JSONResponse(
            {
                "mode": "local",
                "generated_at": utc_now_iso(),
                "settings": {
                    "max_price_eur": active_cfg.max_price_eur,
                    "exception_max_price_eur": active_cfg.exception_max_price_eur,
                    "budget10_max_price_eur": active_cfg.budget10_max_price_eur,
                    "budget10_exception_max_price_eur": active_cfg.budget10_exception_max_price_eur,
                    "max_km": active_cfg.max_km,
                    "exception_max_km": active_cfg.exception_max_km,
                    "scan_interval_minutes": active_cfg.scan_interval_minutes,
                },
                "is_scanning": coordinator.is_scanning,
                "last_scan_at": coordinator.last_scan_at,
                "last_summary": coordinator.last_summary,
                "last_error": coordinator.last_error,
                "next_run_at": next_run,
                "telegram_configured": notifier.is_configured,
                "stats": db.get_stats(),
                "sources": db.get_latest_source_runs(),
                "assumptions": assumptions(),
                "items": [slim_item(it) for it in db.get_all_listings_for_export()],
            }
        )

    async def api_profile(request: Request) -> JSONResponse:
        """Perfil economico privado: solo existe en este ordenador (data/perfil.json, fuera de git)."""
        origin = request.headers.get("origin", "")
        host = request.headers.get("host", "").split(":")[0]
        if origin and origin.split("//")[-1].split(":")[0] not in ("127.0.0.1", "localhost") or host not in LOCAL_HOSTS:
            return JSONResponse({"error": "Solo accesible desde este equipo"}, status_code=403)
        path = cfg.db_path.parent / "perfil.json"
        if request.method == "GET":
            try:
                return JSONResponse(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                return JSONResponse({})
        body = await request.json()
        clean = {str(k)[:30]: float(v) for k, v in body.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
        path.write_text(json.dumps(clean, indent=2), encoding="utf-8")
        return JSONResponse({"ok": True})

    async def api_listings(request: Request) -> JSONResponse:
        qp = request.query_params
        tab = qp.get("tab", "ranking")
        budget = "10k" if qp.get("budget") == "10k" else "15k"
        source = qp.get("source", "")
        andalucia_only = qp.get("andalucia_only", "0") in ("1", "true", "yes")
        camera_only = qp.get("camera_only", "0") in ("1", "true", "yes")
        cash_only = qp.get("cash_only", "0") in ("1", "true", "yes")
        q = qp.get("q", "")
        try:
            min_score = int(qp.get("min_score", "0") or 0)
        except ValueError:
            min_score = 0
        try:
            limit = min(200, max(1, int(qp.get("limit", "100") or 100)))
        except ValueError:
            limit = 100

        rows = db.get_listings(
            tab=tab,
            source=source,
            andalucia_only=andalucia_only,
            camera_only=camera_only,
            cash_only=cash_only,
            q=q,
            min_score=min_score,
            limit=limit,
            budget=budget,
        )
        return JSONResponse({"items": rows, "stats": db.get_stats()})

    async def api_status(_: Request) -> JSONResponse:
        active_cfg = _effective_cfg()
        next_run = None
        if coordinator.scheduler:
            job = coordinator.scheduler.get_job("car_scan")
            if job and job.next_run_time:
                next_run = job.next_run_time.isoformat()

        notifier = TelegramNotifier(active_cfg.telegram_bot_token, active_cfg.telegram_chat_id)
        return JSONResponse(
            {
                "is_scanning": coordinator.is_scanning,
                "last_scan_at": coordinator.last_scan_at,
                "last_summary": coordinator.last_summary,
                "last_error": coordinator.last_error,
                "next_run_at": next_run,
                "telegram_configured": notifier.is_configured,
                "stats": db.get_stats(),
                "sources": db.get_latest_source_runs(),
            }
        )

    async def api_scan(_: Request) -> JSONResponse:
        _effective_cfg()
        started = coordinator.trigger_async()
        return JSONResponse(
            {"started": started, "is_scanning": coordinator.is_scanning},
            status_code=202 if started else 200,
        )

    async def api_watchlist_get(_: Request) -> JSONResponse:
        return JSONResponse({"urls": load_watchlist_urls(), "entries": load_watchlist_entries()})

    async def api_watchlist_add(request: Request) -> JSONResponse:
        body = await request.json()
        url = str(body.get("url") or "").strip()
        overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
        if not url.startswith("http"):
            return JSONResponse({"error": "URL inválida"}, status_code=400)
        active_cfg = _effective_cfg()
        res = analyze_and_save_url(
            url,
            active_cfg,
            db,
            overrides=overrides,
            save_to_watchlist=True,
            fetcher=fetch_single_url,
        )
        if res.get("accepted"):
            try:
                export_static_ranking(db, active_cfg)
            except Exception:
                pass
        return JSONResponse(res)

    async def api_set_status(request: Request) -> JSONResponse:
        listing_id = int(request.path_params["listing_id"])
        body = await request.json()
        status = str(body.get("status") or "")
        try:
            ok = db.set_user_status(listing_id, status)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if not ok:
            return JSONResponse({"error": "No encontrado"}, status_code=404)
        return JSONResponse({"ok": True, "status": status})

    async def api_set_note(request: Request) -> JSONResponse:
        listing_id = int(request.path_params["listing_id"])
        body = await request.json()
        note = str(body.get("note") or "")
        ok = db.set_user_note(listing_id, note)
        if not ok:
            return JSONResponse({"error": "No encontrado"}, status_code=404)
        return JSONResponse({"ok": True, "note": note})

    async def api_test_telegram(_: Request) -> JSONResponse:
        active_cfg = _effective_cfg()
        notifier = TelegramNotifier(active_cfg.telegram_bot_token, active_cfg.telegram_chat_id)
        if not notifier.is_configured:
            return JSONResponse(
                {"ok": False, "error": "Falta TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en .env"},
                status_code=400,
            )
        ok = notifier.send_text("✅ <b>bot_coche</b>: prueba de conexión desde el dashboard web.")
        return JSONResponse({"ok": ok})

    routes = [
        Route("/", index, methods=["GET"]),
        Route("/api/export", api_export, methods=["GET"]),
        Route("/api/profile", api_profile, methods=["GET", "POST"]),
        Route("/api/listings", api_listings, methods=["GET"]),
        Route("/api/status", api_status, methods=["GET"]),
        Route("/api/scan", api_scan, methods=["POST"]),
        Route("/api/watchlist", api_watchlist_get, methods=["GET"]),
        Route("/api/watchlist", api_watchlist_add, methods=["POST"]),
        Route("/api/listings/{listing_id:int}/status", api_set_status, methods=["POST"]),
        Route("/api/listings/{listing_id:int}/note", api_set_note, methods=["POST"]),
        Route("/api/telegram/test", api_test_telegram, methods=["POST"]),
        Mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static"),
    ]

    scheduler: BackgroundScheduler | None = None
    lifespan_cm = None

    if with_scheduler:
        scheduler = BackgroundScheduler()
        scheduler.add_job(
            coordinator.run_once,
            "interval",
            minutes=cfg.scan_interval_minutes,
            id="car_scan",
            max_instances=1,
            coalesce=True,
        )
        coordinator.scheduler = scheduler

        @contextlib.asynccontextmanager
        async def _lifespan(_: Starlette):
            scheduler.start()
            if db.count_listings() == 0:
                coordinator.trigger_async()
            try:
                yield
            finally:
                scheduler.shutdown(wait=False)

        lifespan_cm = _lifespan

    class _PNAMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next):
            response = await call_next(request)
            if request.headers.get("access-control-request-private-network") or request.headers.get("origin"):
                response.headers["Access-Control-Allow-Private-Network"] = "true"
            return response

    app = Starlette(routes=routes, lifespan=lifespan_cm)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["https://brotherz11.github.io", "http://127.0.0.1:8765", "http://localhost:8765"],
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )
    app.add_middleware(_PNAMiddleware)

    app.state.coordinator = coordinator
    app.state.db = db

    return app


def run_server_with_scheduler() -> None:
    cfg = Settings.from_env()
    app = create_app(cfg, with_scheduler=True)
    uvicorn.run(app, host=cfg.dashboard_host, port=cfg.dashboard_port, log_level="info")
