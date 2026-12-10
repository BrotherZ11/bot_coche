"""Scraper para Autohero Espana (entrega a domicilio y garantia)."""

from __future__ import annotations

import json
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
    normalize_fuel,
    parse_hp,
    parse_km,
    parse_price,
    parse_year,
)

BASE_URL = "https://www.autohero.com"


def _parse_autohero_html(html: str) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")
    products_by_id: dict[str, dict] = {}
    for s in soup.find_all("script", type="application/ld+json"):
        if not s.string:
            continue
        try:
            obj = json.loads(s.string)
            if isinstance(obj, dict) and obj.get("@type") == "Product" and obj.get("productID"):
                products_by_id[str(obj["productID"])] = obj
        except Exception:
            continue

    cards_by_id: dict[str, tuple[str, str]] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"]
        m = re.search(r"/id/([a-f0-9\-]+)/?", href)
        if m:
            pid = m.group(1)
            full_url = href if href.startswith("http") else f"{BASE_URL}{href}"
            cards_by_id[pid] = (full_url, a.get_text(" | ", strip=True))

    listings: list[RawListing] = []
    for pid, prod in products_by_id.items():
        make = str(prod.get("brand") or "").strip()
        name = str(prod.get("name") or "").strip()
        desc = str(prod.get("description") or "").strip()
        title = f"{name} {desc}".strip()
        model = name.replace(make, "", 1).strip() if make and name.lower().startswith(make.lower()) else name

        url, card_text = cards_by_id.get(pid, (str(prod.get("url") or ""), ""))
        if not url:
            continue

        offers = prod.get("offers") or []
        offer = offers[0] if isinstance(offers, list) and offers else (offers if isinstance(offers, dict) else {})
        listed_price = parse_price(offer.get("price"))
        price_cash, price_fin, eff_price, fin_only = extract_cash_and_financed_prices(card_text, listed_price)
        if not eff_price:
            continue

        year = parse_year(card_text)
        km_m = re.search(r"(\d{1,3}(?:\.\d{3})+|\d+)\s*km", card_text, re.I)
        km = parse_km(km_m.group(1)) if km_m else None
        fuel = normalize_fuel("", card_text)
        hp = parse_hp(f"{title} {card_text}")
        dgt = infer_dgt_label(fuel, year)

        if "manual" in card_text.lower() and "autom" not in card_text.lower():
            continue

        img = str(prod.get("image") or "").replace("{size}", "")
        has_cam, has_scr, has_sen, tags = detect_equipment(f"{title} {card_text}")

        listings.append(
            RawListing(
                source="autohero",
                external_id=pid,
                url=url,
                title=title,
                make=make,
                model=model,
                version=desc,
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
                city="Entrega a domicilio",
                province="Nacional",
                seller_type="compraventa",
                seller_name="Autohero España",
                image_url=img,
                description=card_text[:400],
                has_camera=has_cam,
                has_screen=has_scr,
                has_sensors=has_sen,
                equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
                equipment_tags=tags,
                raw_data={"productID": pid},
            )
        )
    return listings


def fetch_autohero(settings: Settings, max_pages: int = 4) -> list[RawListing]:
    results: dict[str, RawListing] = {}
    queries = [
        (settings.exception_max_price_eur, settings.exception_max_km, max_pages),
        (settings.budget10_exception_max_price_eur, 115000, 2),
    ]
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for max_p, max_k, pages in queries:
            for page in range(1, pages + 1):
                url = (
                    f"{BASE_URL}/es/search/"
                    f"?transmission=automatic&priceMax={max_p}"
                    f"&mileageMax={max_k}&page={page}"
                )
                resp = client.get(url)
                resp.raise_for_status()
                items = _parse_autohero_html(resp.text)
                if not items:
                    break
                for item in items:
                    results[item.external_id] = item
                time.sleep(0.4)
    return list(results.values())
