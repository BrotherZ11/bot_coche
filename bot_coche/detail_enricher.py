"""Enriquecedor de fichas: confirma vigencia real, camara/pantalla, plazas y precio contado."""

from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import datetime, timezone
import json
import re
import threading
import time
from urllib.parse import urlparse
from typing import TYPE_CHECKING, Any, Callable
import httpx
from bs4 import BeautifulSoup

from .config import Settings
from .finance import extract_finance_offer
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
    "hrmotor",
    "crestanevada",
    "autosmoliere",
    "canalcar",
    "renew",
}

# Portales que publican contado y financiado en datos estructurados: su precio manda sobre el texto de la ficha
STRUCTURED_PRICE_SOURCES = {
    "flexicar", "clicars", "ocasionplus", "autocasion", "hrmotor", "crestanevada", "autosmoliere", "renew",
}

# Anuncios cuyo texto completo ya llega en el listado (no hace falta abrir la ficha)
FULL_TEXT_SOURCES = {"wallapop", "milanuncios"}

_REVIEW_FIELDS = (
    "price_cash", "price_financed", "effective_price", "price_is_financed_only", "transmission", "dgt_label",
    "power_hp", "has_camera", "has_screen", "has_sensors", "equipment_status", "equipment_tags",
)
_FLAGS = ("[ANUNCIO_RETIRADO]", "[AVERIADO/SINIESTRO]", "[4 PLAZAS]")

_HIGHLIGHTS = (
    ("good", "Único propietario", r"\b(?:un[io]co?|1|solo un|un solo)\s+(?:propietario|dueno)\b"),
    ("good", "Libro de mantenimiento", r"libro\s+(?:de\s+)?(?:revisiones|mantenimiento)|revisiones\s+(?:oficiales|en\s+(?:la\s+)?casa|selladas)|mantenimiento\s+al\s+dia"),
    ("good", "Vehículo nacional", r"\b(?:vehiculo|coche)\s+nacional\b|procedencia\s*:?\s*nacional"),
    ("good", "ITV al día", r"itv\s+(?:al\s+dia|vigente|en\s+vigor|pasada|recien|hasta)"),
    ("good", "Permite devolverlo", r"\d+\s+dias\s+(?:de\s+prueba|para\s+devolver)|devolucion\s+(?:gratuita|garantizada)"),
    ("warn", "Importado: pide historial de km", r"\b(?:importado|importacion|procedencia\s*:?\s*(?:alemania|belgica|francia|italia|holanda))\b"),
    ("warn", "Procede de alquiler o renting", r"\b(?:ex[\s-]?(?:renting|alquiler|rent)|procede(?:nte)?\s+de\s+(?:renting|alquiler)|rent\s*a\s*car|procedencia\s*:?\s*(?:renting|alquiler))\b"),
    ("warn", "Correa o cadena: pide factura", r"(?:correa|cadena)\s+(?:de\s+)?distribucion\s+(?:pendiente|por\s+hacer)"),
    ("warn", "Más de un propietario", r"\b(?:[2-5]|dos|tres)\s+(?:propietarios|duenos)\b"),
)


def find_highlights(text: str) -> list[dict[str, str]]:
    low = strip_accents(text or "").lower()
    return [{"type": kind, "text": label} for kind, label, pat in _HIGHLIGHTS if re.search(pat, low)]


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _snapshot(item: RawListing, base_price: int | None, text: str, via: str) -> dict[str, Any]:
    flag = next((f for f in _FLAGS if f in item.description), "")
    return {
        "status": "rechazado" if flag or item.transmission == "Manual" else "ok",
        "via": via,
        "at": _now(),
        "base": base_price,
        "flag": flag,
        "highlights": find_highlights(text),
        "finance_offer": item.finance_offer,
        "fields": {k: getattr(item, k) for k in _REVIEW_FIELDS},
    }


def apply_cached_reviews(listings: list[RawListing], reviews: dict[str, dict[str, Any]]) -> int:
    """Reutiliza la revision de una ficha si el precio publicado no ha cambiado."""
    applied = 0
    for item in listings:
        cached = reviews.get(item.url)
        if not cached or cached.get("base") != (item.price_listed or item.effective_price):
            continue
        for key, value in (cached.get("fields") or {}).items():
            setattr(item, key, value)
        item.finance_offer = {**cached.get("finance_offer", {}), **item.finance_offer}
        if cached.get("flag"):
            item.description = f"{cached['flag']} {item.description}".strip()
        elif item.price_cash and "contado" not in item.description.lower():
            item.description = f"{item.description} | Precio al contado: {item.price_cash:,} €".replace(",", ".").strip(" |")
        item.review = {**cached, "cached": True}
        applied += 1
    return applied


# Fichas que no se han podido abrir en el ultimo escaneo, por motivo
failures: Counter[str] = Counter()


def _enrich_one(client: httpx.Client, item: RawListing) -> bool:
    """Abre la ficha, confirma los datos y deja constancia de la revision."""
    base_price = item.price_listed or item.effective_price
    page: dict[str, str] = {}
    done = _read_detail_page(client, item, page)
    if done:
        text = page.get("text", "")
        for key, value in extract_finance_offer(text).items():
            item.finance_offer.setdefault(key, value)
        snap = _snapshot(item, base_price, f"{item.description} {text}", "ficha")
        # Paginas casi vacias (contenido cargado con JavaScript): no se dan por revisadas salvo dato estructurado
        if snap["status"] == "ok" and len(text) < 500 and item.source not in STRUCTURED_PRICE_SOURCES:
            snap["status"] = "parcial"
        item.review = snap
    else:
        failures[f"{item.source}: {page.get('error', '')}"] += 1
    return done


def _read_detail_page(client: httpx.Client, item: RawListing, page: dict[str, str]) -> bool:
    try:
        try:
            resp = client.get(item.url)
        except httpx.TransportError:
            time.sleep(1.5)
            resp = client.get(item.url)
        page["error"] = f"HTTP {resp.status_code}"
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
        page["text"] = page_text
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
        if item.source in STRUCTURED_PRICE_SOURCES and item.price_cash:
            cash, fin, eff, fin_only = item.price_cash, item.price_financed, item.price_cash, False
        else:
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
    except Exception as exc:
        page["error"] = type(exc).__name__
        return False


def enrich_listings(listings: list[RawListing], settings: Settings) -> int:
    """Revisa las fichas pendientes mas prometedoras (hasta enrich_top_n), con pocas peticiones a la vez por web."""
    pending: list[tuple[int, int, RawListing]] = []
    for item in listings:
        price = item.effective_price or 0
        if item.review or not 0 < price <= settings.exception_max_price_eur:
            continue
        prelim = score_listing(replace(item, equipment_tags=list(item.equipment_tags)), settings)
        if prelim is None:
            continue
        if item.source in FULL_TEXT_SOURCES:
            if len(item.description) >= 60:
                item.review = _snapshot(item, item.price_listed or price, f"{item.title} {item.description}", "anuncio")
            continue
        if item.source in ENRICHABLE_SOURCES:
            pending.append((-max(prelim.score, prelim.score_10k or 0), price, item))

    pending.sort(key=lambda t: t[:2])
    failures.clear()
    to_visit = [t[2] for t in pending[: settings.enrich_top_n]]
    if not to_visit:
        return 0

    per_host: dict[str, threading.Semaphore] = defaultdict(lambda: threading.Semaphore(3))
    gates = {item.url: per_host[urlparse(item.url).netloc] for item in to_visit}
    limits = httpx.Limits(max_connections=20, max_keepalive_connections=12)
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=10, follow_redirects=True, limits=limits) as client:

        def _visit(item: RawListing) -> bool:
            with gates[item.url]:
                return _enrich_one(client, item)

        with ThreadPoolExecutor(max_workers=14) as pool:
            return sum(pool.map(_visit, to_visit))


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
