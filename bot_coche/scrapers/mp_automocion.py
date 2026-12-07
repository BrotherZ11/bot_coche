"""Scraper para MP Automocion (concesionario sin obligacion de financiar)."""

from __future__ import annotations

import hashlib
import re
import time
import httpx
from bs4 import BeautifulSoup

from ..config import Settings
from ..models import RawListing
from .base import (
    DEFAULT_HEADERS,
    detect_equipment,
    extract_cash_and_financed_prices,
    infer_dgt_label,
    is_explicitly_automatic_text,
    normalize_fuel,
    normalize_province,
    parse_hp,
    parse_km,
    parse_price,
    parse_price_strict_eur,
    parse_year,
    strip_accents,
)

CATALOG_URL = "https://www.mpautomocion.com/vehiculos-ocasion/"

AUTO_HINTS = (
    "automatico",
    "automático",
    "hybrid",
    "hibrido",
    "híbrido",
    "dsg",
    "eat8",
    "eat6",
    "cvt",
    "e-cvt",
    "dct",
    "tiptronic",
    "stronic",
    "s-tronic",
    "steptronic",
    "7g-dct",
    "electrico",
    "eléctrico",
)


def _extract_catalog_candidates(html: str) -> list[tuple[str, int | None, str]]:
    soup = BeautifulSoup(html, "lxml")
    seen: set[str] = set()
    candidates: list[tuple[str, int | None, str]] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/autos/" not in href or href in seen:
            continue
        seen.add(href)
        parent = a.find_parent(["article", "div", "li"])
        card_text = parent.parent.get_text(" ", strip=True) if (parent and parent.parent) else a.get_text(" ", strip=True)
        price = parse_price(card_text)
        candidates.append((href, price, card_text))
    return candidates


def parse_mp_detail(url: str, html: str) -> RawListing | None:
    soup = BeautifulSoup(html, "lxml")
    title_el = soup.find("h1") or soup.find("title")
    title = re.sub(r"\s*[–\-|]\s*MP Automocion.*$", "", title_el.get_text(" ", strip=True)).strip() if title_el else ""
    if not title:
        return None

    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    raw_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    # Cortar antes de los coches relacionados para no mezclar precios ni transmision de otros anuncios
    full_text = re.split(r"Relacionados\s+Con\s+Los\s+Coches|VIEW\s+ALL\s+CARS", raw_text, maxsplit=1, flags=re.I)[0]

    # Confirmar transmision automatica real (evitando 'encendido automatico', 'climatizador automatico', etc.)
    if not is_explicitly_automatic_text(f"{title} {full_text}"):
        return None

    listed_price = parse_price_strict_eur(full_text) or parse_price(full_text)
    price_cash, price_fin, eff_price, fin_only = extract_cash_and_financed_prices(full_text, listed_price)
    if not eff_price:
        return None

    km_m = re.search(r"(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*kms?", full_text, re.I)
    km = parse_km(km_m.group(1)) if km_m else None
    year = parse_year(full_text)
    hp = parse_hp(title) or parse_hp(full_text[:2500])
    fuel = normalize_fuel("", f"{title} {full_text[:1200]}")
    dgt = infer_dgt_label(fuel, year)

    og_img = soup.find("meta", property="og:image")
    img_url = str(og_img["content"]).strip() if (og_img and og_img.get("content")) else ""

    has_cam, has_scr, has_sen, tags = detect_equipment(full_text)
    ext_id = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]

    make_parts = title.split()
    make = make_parts[0].title() if make_parts else ""
    model = make_parts[1] if len(make_parts) > 1 else ""

    return RawListing(
        source="mp_automocion",
        external_id=ext_id,
        url=url,
        title=title,
        make=make,
        model=model,
        year=year,
        km=km,
        price_listed=listed_price,
        price_cash=price_cash,
        price_financed=price_fin,
        effective_price=eff_price,
        price_is_financed_only=fin_only,
        transmission="Automático",
        fuel=fuel,
        power_hp=hp,
        dgt_label=dgt,
        city="Barcelona",
        province=normalize_province(city="Barcelona", province="Barcelona"),
        seller_type="concesionario",
        seller_name="MP Automoción",
        image_url=img_url,
        description=full_text[:1500],
        has_camera=has_cam,
        has_screen=has_scr,
        has_sensors=has_sen,
        equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
        equipment_tags=tags,
        raw_data={"url": url},
    )


def fetch_mp_automocion(settings: Settings, max_pages: int = 12) -> list[RawListing]:
    results: dict[str, RawListing] = {}
    candidate_urls: list[str] = []
    seen_urls: set[str] = set()

    with httpx.Client(headers=DEFAULT_HEADERS, timeout=12.0, follow_redirects=True) as client:
        for page in range(1, max_pages + 1):
            url = CATALOG_URL if page == 1 else f"{CATALOG_URL}page/{page}/"
            resp = client.get(url)
            if resp.status_code == 404:
                break
            resp.raise_for_status()
            candidates = _extract_catalog_candidates(resp.text)
            if not candidates:
                break
            for item_url, card_price, card_text in candidates:
                if item_url in seen_urls:
                    continue
                seen_urls.add(item_url)
                if card_price and card_price > settings.exception_max_price_eur:
                    continue
                low_hint = strip_accents(f"{item_url} {card_text}").lower()
                if "manual" in low_hint and not any(h in low_hint for h in AUTO_HINTS):
                    continue
                if "velocidades" in low_hint and not any(h in low_hint for h in AUTO_HINTS):
                    continue
                candidate_urls.append(item_url)
            time.sleep(0.25)

        for item_url in candidate_urls[:30]:
            try:
                r = client.get(item_url)
                if r.status_code != 200:
                    continue
                parsed = parse_mp_detail(item_url, r.text)
                if parsed and (parsed.effective_price or 0) <= settings.exception_max_price_eur:
                    results[parsed.external_id] = parsed
                time.sleep(0.2)
            except Exception:
                continue

    return list(results.values())
