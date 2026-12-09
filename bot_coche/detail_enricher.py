"""Enriquecedor de fichas: visita anuncios prometedores para confirmar camara/pantalla, plazas y precio contado."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import httpx
from bs4 import BeautifulSoup

from .config import Settings
from .models import RawListing
from .scrapers.base import (
    DEFAULT_HEADERS,
    detect_equipment,
    extract_cash_and_financed_prices,
    infer_dgt_label,
    is_fewer_than_5_seats,
    is_long_range_ev,
    is_manual_car,
    parse_hp,
    strip_accents,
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


def _enrich_one(client: httpx.Client, item: RawListing) -> bool:
    try:
        resp = client.get(item.url)
        if resp.status_code != 200:
            return False
        soup = BeautifulSoup(resp.text, "lxml")
        for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
            tag.decompose()
        page_text = soup.get_text(" ", strip=True)
        page_norm = strip_accents(page_text[:7000]).lower()
        salvage_markers = (
            "para reparar", "a reparar", "se inundo", "inundado", "inundacion",
            "no da contacto", "vehiculo accidentado", "siniestradosyaveriados",
            "peritaciones autoventa", "solo profesionales", "venta a profesionales",
            "siniestro", "siniestrado", "para piezas", "despiece", "no arranca",
            "motor roto", "caja rota", "culata",
        )
        if any(m in page_norm for m in salvage_markers):
            if "[AVERIADO/SINIESTRO]" not in item.description:
                item.description = f"[AVERIADO/SINIESTRO] {item.description}".strip()
            return True

        # Rechazar coches con menos de 5 plazas (4/2 plazas en ficha)
        if re.search(
            r"(?:plazas\s*[:\-]?\s*[234]\b|\b[234]\s*plazas\b|\b(?:dos|cuatro)\s+plazas\b)",
            page_text[:6000],
            re.I,
        ) and not re.search(r"(?:plazas\s*[:\-]?\s*5\b|\b5\s*plazas\b)", page_text[:6000], re.I):
            if "[4 PLAZAS]" not in item.description:
                item.description = f"[4 PLAZAS] {item.description}".strip()
            return True

        if re.search(
            r"(?:transmisi[oó]n|cambio|caja(?:\s+de\s+cambios)?)\s*[:\-|]?\s*manual\b|\bmanual\s+(?:gasolina|di[eé]sel|h[ií]brido|glp|gnc|el[eé]ctrico)\b",
            page_text[:5000],
            re.I,
        ):
            if not re.search(r"(?:transmisi[oó]n|cambio)\s*[:\-|]?\s*autom[aá]tic", page_text[:5000], re.I):
                item.transmission = "Manual"
                return True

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

        base_listed = item.price_listed or item.effective_price
        cash, fin, eff, fin_only = extract_cash_and_financed_prices(page_text, base_listed)
        if cash is not None and not fin_only:
            item.price_cash = cash
            item.effective_price = cash
            item.price_is_financed_only = False
            if fin:
                item.price_financed = fin
            elif base_listed and cash > base_listed + 150:
                item.price_financed = base_listed
            note = f"Precio al contado: {cash:,} €".replace(",", ".")
            if "contado" not in (item.description or "").lower():
                item.description = f"{item.description} | {note}".strip(" |")
        elif fin_only:
            item.price_cash = None
            item.price_financed = fin or base_listed
            item.effective_price = eff or base_listed
            item.price_is_financed_only = True
        elif item.price_cash is None and base_listed:
            item.price_cash = base_listed
            item.effective_price = base_listed
            item.price_is_financed_only = False

        if not item.power_hp:
            hp = parse_hp(page_text[:4000])
            if hp:
                item.power_hp = hp

        return True
    except Exception:
        return False


def enrich_listings(listings: list[RawListing], settings: Settings) -> int:
    """Visita hasta settings.enrich_top_n fichas para confirmar precio al contado, plazas y camara/pantalla."""
    candidates: list[RawListing] = []
    for item in listings:
        if item.source not in ENRICHABLE_SOURCES:
            continue
        if (item.effective_price or 0) > settings.exception_max_price_eur:
            continue
        if is_manual_car(item.title, item.version, item.transmission, item.description):
            continue
        if is_fewer_than_5_seats(item.title, item.make, item.model, item.description):
            continue
        if strip_accents(item.fuel or "").lower() == "electrico" and not is_long_range_ev(
            item.title, item.make, item.model, item.description
        ):
            continue
        if (
            item.price_is_financed_only
            or item.price_cash is None
            or item.source == "autoscout24"
            or item.equipment_status != "confirmado"
        ):
            candidates.append(item)

    candidates.sort(
        key=lambda x: (
            0 if (x.price_cash is None or x.price_is_financed_only) else 1,
            0 if x.source == "autoscout24" else 1,
            x.effective_price or 999999,
            x.km or 999999,
        )
    )
    to_visit = candidates[: settings.enrich_top_n]
    if not to_visit:
        return 0

    enriched = 0
    limits = httpx.Limits(max_connections=10, max_keepalive_connections=6)
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=8.5, follow_redirects=True, limits=limits) as client:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(_enrich_one, client, item) for item in to_visit]
            for fut in as_completed(futures):
                if fut.result():
                    enriched += 1
    return enriched
