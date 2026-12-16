"""Enriquecedor de fichas: confirma vigencia real, camara/pantalla, plazas y precio contado."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
import json
import re
from typing import TYPE_CHECKING, Any, Callable
import httpx
from bs4 import BeautifulSoup

from .config import Settings
from .models import RawListing
from .scoring import score_listing
from .scrapers.base import (
    DEFAULT_HEADERS,
    detect_equipment,
    extract_cash_and_financed_prices,
    has_salvage_or_damage_text,
    infer_dgt_label,
    parse_hp,
    strip_accents,
)

if TYPE_CHECKING:
    from .database import Database

DEAD_PAGE_PHRASES = (
    "este anuncio ya no esta disponible",
    "este vehiculo ya ha sido vendido",
    "este coche ya se ha vendido",
    "vehiculo vendido",
    "coche vendido",
    "anuncio eliminado",
    "anuncio caducado",
    "ya no esta publicado",
    "esta oferta ya no esta disponible",
    "este anuncio no existe",
    "oferta finalizada",
    "vehiculo no disponible",
    "offer is no longer available",
    "has been sold",
)


def _is_listing_dead_response(url: str, resp: httpx.Response) -> tuple[bool, str]:
    """Comprueba si la URL devuelve 404/410, redirige a portada/buscador o indica vendido/reservado."""
    if resp.status_code in (404, 410):
        return True, f"HTTP {resp.status_code}"
    if resp.status_code in (403, 429) or resp.status_code >= 500:
        return False, "blocked"
    if resp.status_code != 200:
        return False, ""

    orig_low = url.lower()
    final_url = str(resp.url).lower()
    if "autoscout24." in orig_low and ("/lst" in final_url or "/anuncios/" not in final_url):
        return True, "Redirección fuera del anuncio AutoScout24"
    if "wallapop." in orig_low and "/item/" not in final_url:
        return True, "Redirección fuera del anuncio Wallapop"
    if "coches.com" in orig_low and "id=" not in final_url and "/ocasion-" not in final_url:
        return True, "Redirección fuera del anuncio Coches.com"
    if "autohero." in orig_low and "/search" in final_url and "/id/" not in final_url:
        return True, "Redirección fuera del anuncio Autohero"
    if "flexicar." in orig_low and (final_url.rstrip("/").endswith("/segunda-mano") or final_url.rstrip("/").endswith("/coches-ocasion")):
        return True, "Redirección fuera del anuncio Flexicar"

    html = resp.text or ""
    if "wallapop." in orig_low:
        m_nd = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
        if m_nd:
            try:
                nd = json.loads(m_nd.group(1))
                item_obj = nd.get("props", {}).get("pageProps", {}).get("item") or {}
                flags = item_obj.get("flags") or {}
                if flags.get("sold") or flags.get("reserved") or flags.get("expired") or flags.get("onHold"):
                    return True, "Wallapop vendido/reservado/caducado"
            except Exception:
                pass

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    body_norm = strip_accents(soup.get_text(" ", strip=True)).lower()
    for phrase in DEAD_PAGE_PHRASES:
        if phrase in body_norm:
            return True, f"Anuncio retirado ({phrase})"
    return False, ""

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
        dead, reason = _is_listing_dead_response(item.url, resp)
        if dead:
            if "[ANUNCIO_RETIRADO]" not in item.description:
                item.description = f"[ANUNCIO_RETIRADO] ({reason}) {item.description}".strip()
            return True
        if resp.status_code != 200:
            return False
        soup = BeautifulSoup(resp.text, "lxml")
        for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
            tag.decompose()
        page_text = soup.get_text(" ", strip=True)
        if has_salvage_or_damage_text(page_text[:7000]):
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
    """Visita hasta settings.enrich_top_n fichas prioritarias por score para confirmar precio contado, plazas y extras."""
    scored_candidates: list[tuple[RawListing, bool, int]] = []
    for item in listings:
        if item.source not in ENRICHABLE_SOURCES:
            continue
        if (item.effective_price or 0) > settings.exception_max_price_eur:
            continue

        desc_low = (item.description or "").lower()
        if "precio al contado:" in desc_low and item.price_cash is not None and item.equipment_status == "confirmado":
            continue

        needs_price = (
            item.price_is_financed_only
            or item.price_cash is None
            or (item.source == "autoscout24" and "contado" not in desc_low)
        )
        needs_eq = item.equipment_status != "confirmado"
        if not needs_price and not needs_eq:
            continue

        prelim = score_listing(replace(item), settings)
        if prelim is None:
            continue

        best_sc = max(prelim.score, prelim.score_10k or 0)
        scored_candidates.append((item, needs_price, best_sc))

    scored_candidates.sort(
        key=lambda t: (
            0 if t[1] else 1,
            -t[2],
            t[0].effective_price or 999999,
        )
    )
    to_visit = [t[0] for t in scored_candidates[: settings.enrich_top_n]]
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


def verify_listings_liveness(
    db: "Database",
    settings: Settings,
    seen_keys: set[tuple[str, str]],
    max_checks: int = 160,
    client_factory: Callable[[], httpx.Client] | None = None,
) -> dict[str, int]:
    """Comprueba URLs activas no vistas en este escaneo y purga las vendidas o retiradas."""
    candidates = db.get_unseen_active_for_liveness(seen_keys, limit=max_checks)
    if not candidates:
        return {"checked": 0, "removed_dead": 0, "confirmed_live": 0, "skipped_blocked": 0}

    def _probe(client: httpx.Client, row: dict[str, Any]) -> tuple[dict[str, Any], str, str]:
        try:
            resp = client.get(row["url"])
            dead, reason = _is_listing_dead_response(row["url"], resp)
            if dead:
                return row, "dead", reason
            if reason == "blocked" or resp.status_code != 200:
                return row, "blocked", reason or f"HTTP {resp.status_code}"
            return row, "live", ""
        except Exception:
            return row, "blocked", "timeout"

    factory = client_factory or (
        lambda: httpx.Client(
            headers=DEFAULT_HEADERS,
            timeout=7.5,
            follow_redirects=True,
            limits=httpx.Limits(max_connections=12, max_keepalive_connections=8),
        )
    )

    removed_dead = 0
    confirmed_live = 0
    skipped_blocked = 0
    with factory() as client:
        with ThreadPoolExecutor(max_workers=10) as pool:
            futures = [pool.submit(_probe, client, row) for row in candidates]
            for fut in as_completed(futures):
                row, state, reason = fut.result()
                rid = int(row["id"])
                if state == "dead":
                    db.mark_listing_dead(rid, reason=reason or "Anuncio retirado/vendido")
                    removed_dead += 1
                elif state == "live":
                    db.touch_last_seen(rid)
                    confirmed_live += 1
                else:
                    skipped_blocked += 1

    return {
        "checked": len(candidates),
        "removed_dead": removed_dead,
        "confirmed_live": confirmed_live,
        "skipped_blocked": skipped_blocked,
    }
