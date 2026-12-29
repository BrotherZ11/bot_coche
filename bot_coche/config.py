"""Configuracion centralizada de bot_coche."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "si", "on")


def _env_str(name: str, default: str = "") -> str:
    raw = os.getenv(name)
    return raw.strip() if raw is not None else default


@dataclass
class Settings:
    """Parametros de configuracion del sistema."""

    max_price_eur: int = 15000
    exception_max_price_eur: int = 16800
    budget10_max_price_eur: int = 10000
    budget10_exception_max_price_eur: int = 11200
    budget10_exception_min_score: int = 76
    max_km: int = 100000
    exception_max_km: int = 130000
    min_year: int = 2014

    notify_min_score: int = 62
    exception_min_score: int = 78
    price_drop_notify_eur: int = 300

    scan_interval_minutes: int = 30
    enrich_top_n: int = 220

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    db_path: Path = BASE_DIR / "data" / "bot_coche.db"
    docs_dir: Path = BASE_DIR / "docs"
    dashboard_host: str = "127.0.0.1"
    dashboard_port: int = 8765
    dashboard_public_url: str = "https://brotherz11.github.io/bot_coche/"
    send_telegram_in_local_server: bool = False

    @classmethod
    def from_env(cls, env_path: Path | None = None) -> "Settings":
        target_env = env_path or (BASE_DIR / ".env")
        if target_env.exists():
            load_dotenv(dotenv_path=target_env, override=True)

        db_raw = _env_str("DB_PATH", "data/bot_coche.db")
        db_path = Path(db_raw)
        if not db_path.is_absolute():
            db_path = BASE_DIR / db_path

        return cls(
            max_price_eur=_env_int("MAX_PRICE_EUR", 15000),
            exception_max_price_eur=_env_int("EXCEPTION_MAX_PRICE_EUR", 16800),
            budget10_max_price_eur=_env_int("BUDGET10_MAX_PRICE_EUR", 10000),
            budget10_exception_max_price_eur=_env_int("BUDGET10_EXCEPTION_MAX_PRICE_EUR", 11200),
            budget10_exception_min_score=_env_int("BUDGET10_EXCEPTION_MIN_SCORE", 76),
            max_km=_env_int("MAX_KM", 100000),
            exception_max_km=_env_int("EXCEPTION_MAX_KM", 130000),
            min_year=_env_int("MIN_YEAR", 2014),
            notify_min_score=_env_int("NOTIFY_MIN_SCORE", 62),
            exception_min_score=_env_int("EXCEPTION_MIN_SCORE", 78),
            price_drop_notify_eur=_env_int("PRICE_DROP_NOTIFY_EUR", 300),
            scan_interval_minutes=_env_int("SCAN_INTERVAL_MINUTES", 30),
            enrich_top_n=_env_int("ENRICH_TOP_N", 220),
            telegram_bot_token=_env_str("TELEGRAM_BOT_TOKEN", ""),
            telegram_chat_id=_env_str("TELEGRAM_CHAT_ID", ""),
            db_path=db_path,
            docs_dir=BASE_DIR / "docs",
            dashboard_host=_env_str("DASHBOARD_HOST", "127.0.0.1"),
            dashboard_port=_env_int("DASHBOARD_PORT", 8765),
            dashboard_public_url=_env_str("DASHBOARD_PUBLIC_URL", "https://brotherz11.github.io/bot_coche/"),
            send_telegram_in_local_server=_env_bool("SEND_TELEGRAM_IN_LOCAL_SERVER", False),
        )
