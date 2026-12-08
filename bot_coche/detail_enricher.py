"""Enriquecedor de fichas: visita anuncios prometedores para confirmar camara/pantalla y precio contado."""

from __future__ import annotations

import re
import time
import httpx
from bs4 import BeautifulSoup

from .config import Settings
from .models import RawListing
from .scrapers.base import (
    DEFAULT_HEADERS,
    detect_equipment,
    extract_cash_and_financed_prices,
    infer_dgt_label,
    parse_hp,
)

ENRICHABLE_SOURCES = {
    "autoscout24",
    "coches_com",
    "driveris",
    "autohero",
    "flexicar",
    "autocasion",
    "ocasionplus",
    "clicars",
    "mp_automocion",
    "andalucia_dealers",
    "syrsa_yamovil",
}


def enrich_listings(listings: list[RawListing], settings: Settings) -> int:
    """Visita hasta settings.enrich_top_n fichas para confirmar precio al contado y camara/pantalla."""
    candidates = [
        item
        for item in listings
        if item.source in ENRICHABLE_SOURCES
        and (item.price_is_financed_only or item.price_cash is None or item.equipment_status != "confirmado")
        and (item.effective_price or 0) <= settings.exception_max_price_eur
    ]
    # Priorizar primero los anuncios sin precio al contado confirmado, y luego por precio/km
    candidates.sort(
        key=lambda x: (
            0 if (x.price_is_financed_only or x.price_cash is None) else 1,
            x.effective_price or 999999,
            x.km or 999999,
        )
    )
    to_visit = candidates[: settings.enrich_top_n]
    if not to_visit:
        return 0

    enriched = 0
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=8.0, follow_redirects=True) as client:
        for item in to_visit:
            try:
                resp = client.get(item.url)
                if resp.status_code != 200:
                    continue
                soup = BeautifulSoup(resp.text, "lxml")
                for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
                    tag.decompose()
                page_text = soup.get_text(" ", strip=True)

                if re.search(
                    r"(?:transmisi[oó]n|cambio|caja(?:\s+de\s+cambios)?)\s*[:\-|]?\s*manual\b|\bmanual\s+(?:gasolina|di[eé]sel|h[ií]brido|glp|gnc|el[eé]ctrico)\b",
                    page_text[:5000],
                    re.I,
                ):
                    if not re.search(r"(?:transmisi[oó]n|cambio)\s*[:\-|]?\s*autom[aá]tic", page_text[:5000], re.I):
                        item.transmission = "Manual"
                        continue

                dgt_m = re.search(
                    r"etiqueta\s+(?:medioambiental\s+|dgt\s+)?[:\-]?\s*(0|cero|eco|c|b)\b",
                    page_text[:6000],
                    re.I,
                )
                if dgt_m:
                    item.dgt_label = infer_dgt_label(item.fuel, item.year, explicit_label=dgt_m.group(1))

                has_cam, has_scr, has_sen, tags = detect_equipment(page_text)
                if has_cam or has_scr or has_sen:
                    item.has_camera = item.has_camera or has_cam
                    item.has_screen = item.has_screen or has_scr
                    item.has_sensors = item.has_sensors or has_sen
                    item.equipment_tags = sorted(set(item.equipment_tags) | set(tags))
                    item.equipment_status = "confirmado"

                cash, fin, eff, fin_only = extract_cash_and_financed_prices(
                    page_text, item.effective_price or item.price_listed
                )
                if cash and (not item.price_cash or cash != item.price_cash):
                    item.price_cash = cash
                    item.effective_price = eff
                    item.price_is_financed_only = fin_only
                if fin and not item.price_financed:
                    item.price_financed = fin

                if not item.power_hp:
                    hp = parse_hp(page_text[:4000])
                    if hp:
                        item.power_hp = hp

                enriched += 1
                time.sleep(0.35)
            except Exception:
                continue
    return enriched
