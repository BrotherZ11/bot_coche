"""Piezas comunes a los scrapers: peticiones educadas, deteccion de bloqueo y construccion de anuncios."""

from __future__ import annotations

import re
import time
from typing import Any, Callable, Iterable

import httpx

from ..models import RawListing
from .base import (
    DEFAULT_HEADERS,
    detect_equipment,
    infer_dgt_label,
    normalize_fuel,
    parse_hp,
)


class PortalBlocked(RuntimeError):
    """El portal rechaza consultas automaticas. Se respeta: no se reintenta ni se esquiva."""


_CHALLENGE_MARKERS = (
    "nos hizo pensar que eres un bot",
    "geetest",
    "captcha-delivery.com",
    "cf-challenge",
    "just a moment...",
    "pardon our interruption",
)


def get_page(client: httpx.Client, url: str) -> str | None:
    """Devuelve el HTML, None si no existe la pagina y PortalBlocked si el portal nos veta."""
    resp = client.get(url)
    if resp.status_code in (401, 403, 429, 503):
        raise PortalBlocked(f"HTTP {resp.status_code}: el portal no permite consultas automáticas desde aquí")
    if resp.status_code in (404, 410):
        return None
    resp.raise_for_status()
    html = resp.text
    if len(html) < 120_000 and any(mark in html.lower() for mark in _CHALLENGE_MARKERS):
        raise PortalBlocked("El portal pide un captcha: no permite consultas automáticas")
    return html


def crawl(
    urls: Iterable[str],
    parser: Callable[[str], list[RawListing]],
    max_price: int,
    delay: float = 0.5,
    stop_when_empty: bool = False,
) -> list[RawListing]:
    """Recorre paginas en serie con pausa. Si el portal bloquea a mitad, conserva lo ya leido."""
    found: dict[str, RawListing] = {}
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for i, url in enumerate(urls):
            if i:
                time.sleep(delay)
            try:
                html = get_page(client, url)
            except PortalBlocked:
                if found:
                    break
                raise
            except httpx.HTTPError:
                if i == 0:
                    raise
                continue
            items = parser(html) if html else []
            if stop_when_empty and not items:
                break
            for item in items:
                price = item.effective_price or 0
                if 0 < price <= max_price:
                    found[item.external_id] = item
    return list(found.values())


def to_int(value: object) -> int | None:
    """'16.890 €' -> 16890. Descarta decimales ('9990.0000' -> 9990)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(round(value))
    text = str(value).strip()
    if re.fullmatch(r"\d+\.\d{1,2}|\d+\.0+", text):
        return int(float(text))
    digits = re.sub(r"[^\d]", "", re.sub(r",\d{1,2}\b", "", text))
    return int(digits) if digits else None


def build_listing(
    *,
    source: str,
    external_id: str,
    url: str,
    make: str,
    model: str,
    version: str = "",
    year: int | None,
    km: int | None,
    cash: int | None,
    financed: int | None = None,
    fuel: str = "",
    hp: int | None = None,
    description: str = "",
    finance_offer: dict[str, Any] | None = None,
    **extra: Any,
) -> RawListing | None:
    """Normaliza un anuncio con el precio al contado y el financiado bien separados."""
    title = re.sub(r"\s+", " ", f"{make} {model} {version}").strip()
    if not title or not (cash or financed):
        return None
    if cash and financed and financed > cash:
        financed = None
    blob = f"{title} {description}"
    fuel_n = normalize_fuel(fuel, title)
    cam, screen, sensors, tags = detect_equipment(blob)
    return RawListing(
        source=source,
        external_id=str(external_id),
        url=url,
        title=title[:150],
        make=make.strip(),
        model=model.strip(),
        version=version.strip(),
        year=year,
        km=km,
        price_listed=cash or financed,
        price_cash=cash,
        price_financed=financed,
        effective_price=cash or financed,
        price_is_financed_only=cash is None,
        fuel=fuel_n,
        power_hp=hp or parse_hp(title),
        dgt_label=infer_dgt_label(fuel_n, year, extra.pop("dgt", "") or ""),
        description=description,
        has_camera=cam,
        has_screen=screen,
        has_sensors=sensors,
        equipment_status="confirmado" if (cam or screen or sensors) else "sin_confirmar",
        equipment_tags=tags,
        finance_offer={k: v for k, v in (finance_offer or {}).items() if v},
        **extra,
    )
