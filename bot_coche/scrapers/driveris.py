"""Scraper para Driveris (red andaluza de coches de ocasion: Malaga, Sevilla, Cadiz, Granada, Cordoba)."""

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
    normalize_province,
    parse_hp,
    parse_km,
    parse_price,
    parse_year,
)

BASE_URL = "https://www.driveris.es"


def _parse_driveris_page(html: str) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")
    # Mapa titulo/slug -> url real en la pagina
    card_urls: dict[str, tuple[str, str]] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/coches-segunda-mano/" in href and re.search(r"-\d+$", href):
            txt = a.get_text(" ", strip=True)
            full_url = href if href.startswith("http") else f"{BASE_URL}{href}"
            card_urls[full_url] = (txt, href)

    cars_ld: list[dict] = []
    for s in soup.find_all("script", type="application/ld+json"):
        if not s.string:
            continue
        try:
            obj = json.loads(s.string)
            if isinstance(obj, dict) and obj.get("@type") == "Car":
                cars_ld.append(obj)
        except Exception:
            continue

    url_list = list(card_urls.keys())
    listings: list[RawListing] = []
    for idx, car in enumerate(cars_ld):
        title = str(car.get("name") or "").strip()
        if not title:
            continue

        # Intentar emparejar enlace por similitud de nombre o indice
        matched_url = ""
        matched_card_text = ""
        slug_hint = re.sub(r"[^a-z0-9]+", "-", title.lower())[:25]
        for u, (ctxt, _) in card_urls.items():
            if slug_hint[:12] in u.lower():
                matched_url = u
                matched_card_text = ctxt
                break
        if not matched_url and idx < len(url_list):
            matched_url = url_list[idx]
            matched_card_text = card_urls[matched_url][0]
        if not matched_url:
            continue

        ext_id_m = re.search(r"-(\d+)$", matched_url)
        ext_id = ext_id_m.group(1) if ext_id_m else str(abs(hash(matched_url)))

        make = str((car.get("brand") or {}).get("name") or "").strip()
        model = str(car.get("model") or "").strip()
        version = str(car.get("vehicleConfiguration") or "").strip()
        year = parse_year(car.get("vehicleModelDate"))

        mileage_obj = car.get("mileageFromOdometer") or {}
        km = parse_km(mileage_obj.get("value") if isinstance(mileage_obj, dict) else mileage_obj)
        if km is None:
            km = parse_km(matched_card_text)

        offers = car.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        listed_price = parse_price(offers.get("price"))
        price_cash, price_fin, eff_price, fin_only = extract_cash_and_financed_prices(
            matched_card_text, listed_price
        )
        if not eff_price:
            continue

        fuel = normalize_fuel(str(car.get("fuelType") or ""), f"{title} {matched_card_text}")
        hp = parse_hp(f"{title} {matched_card_text}")
        dgt = infer_dgt_label(fuel, year)

        trans = str(car.get("vehicleTransmission") or "Automático")
        if "manual" in trans.lower() and "auto" not in trans.lower():
            continue

        prov = normalize_province(city=matched_card_text, province="Sevilla")
        img = str(car.get("image") or "")
        has_cam, has_scr, has_sen, tags = detect_equipment(f"{title} {matched_card_text}")

        listings.append(
            RawListing(
                source="driveris",
                external_id=ext_id,
                url=matched_url,
                title=title,
                make=make,
                model=model,
                version=version,
                year=year,
                km=km,
                price_listed=listed_price,
                price_cash=price_cash,
                price_financed=price_fin,
                effective_price=eff_price,
                price_is_financed_only=fin_only,
                transmission=trans,
                fuel=fuel,
                power_hp=hp,
                dgt_label=dgt,
                city="",
                province=prov,
                region="Andalucía",
                seller_type="compraventa",
                seller_name="Driveris Andalucía",
                image_url=img,
                description=matched_card_text[:400],
                has_camera=has_cam,
                has_screen=has_scr,
                has_sensors=has_sen,
                equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
                equipment_tags=tags,
                raw_data={"vin": car.get("vehicleIdentificationNumber")},
            )
        )
    return listings


def fetch_driveris(settings: Settings, max_pages: int = 2) -> list[RawListing]:
    results: dict[str, RawListing] = {}
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for page in range(1, max_pages + 1):
            url = f"{BASE_URL}/coches-segunda-mano?transmision=automatico&page={page}"
            resp = client.get(url)
            resp.raise_for_status()
            items = _parse_driveris_page(resp.text)
            if not items:
                break
            for item in items:
                if (item.effective_price or 0) <= settings.exception_max_price_eur:
                    results[item.external_id] = item
            time.sleep(0.35)
    return list(results.values())
