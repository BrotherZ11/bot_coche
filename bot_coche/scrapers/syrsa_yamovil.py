"""Scraper modular para concesionarios con CMS kws.kaavan.es (Syrsa Andalucia y Yamovil)."""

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
    is_explicitly_automatic_text,
    normalize_fuel,
    normalize_province,
    parse_hp,
    parse_km,
    parse_price_strict_eur,
    parse_year,
)


def _parse_kws_page(
    html: str,
    base_url: str,
    dealer_label: str,
    default_province: str,
    default_city: str,
    seller_type: str,
) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")

    card_urls: dict[str, tuple[str, str]] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/coches-segunda-mano/" in href and re.search(r"-\d+$", href):
            full_url = href if href.startswith("http") else f"{base_url}{href}"
            card_urls[full_url] = (a.get_text(" ", strip=True), href)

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

        trans = str(car.get("vehicleTransmission") or "")
        combined_trans = f"{trans} {title} {matched_card_text}"
        if "manual" in trans.lower() and "auto" not in trans.lower():
            continue
        if not trans and not is_explicitly_automatic_text(combined_trans):
            # En la URL filtrada por transmision=automatico, solo descartar si dice Manual en tarjeta
            if "manual" in matched_card_text.lower():
                continue

        ext_m = re.search(r"-(\d+)$", matched_url)
        ext_id = f"{dealer_label.lower()[:3]}_{ext_m.group(1) if ext_m else abs(hash(matched_url))}"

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
        listed_price = parse_price_strict_eur(offers.get("price")) or parse_price_strict_eur(matched_card_text)
        price_cash, price_fin, eff_price, fin_only = extract_cash_and_financed_prices(
            matched_card_text, listed_price
        )
        if not eff_price or eff_price < 2500:
            continue

        fuel = normalize_fuel(str(car.get("fuelType") or ""), f"{title} {matched_card_text}")
        hp = parse_hp(f"{title} {matched_card_text}")
        dgt = infer_dgt_label(fuel, year)
        province = normalize_province(city=matched_card_text, province=default_province)
        img = str(car.get("image") or "")
        has_cam, has_scr, has_sen, tags = detect_equipment(f"{title} {matched_card_text}")

        listings.append(
            RawListing(
                source="syrsa_yamovil",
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
                transmission="Automático",
                fuel=fuel,
                power_hp=hp,
                dgt_label=dgt,
                city=default_city,
                province=province,
                seller_type=seller_type,
                seller_name=dealer_label,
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


def fetch_syrsa_yamovil(settings: Settings) -> list[RawListing]:
    targets = [
        ("https://www.syrsa.com", "/coches-segunda-mano?transmision=automatico", "Syrsa Andalucía", "Sevilla", "Sevilla / Andalucía", "concesionario_oficial"),
        ("https://www.yamovil.es", "/coches-segunda-mano?transmision=automatico", "Yamovil", "Madrid", "Madrid", "compraventa"),
    ]
    results: dict[str, RawListing] = {}
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=14.0, follow_redirects=True) as client:
        for base_url, path, label, def_prov, def_city, stype in targets:
            for page in (1, 2, 3):
                try:
                    sep = "&" if "?" in path else "?"
                    resp = client.get(f"{base_url}{path}{sep}page={page}")
                    if resp.status_code != 200:
                        break
                    items = _parse_kws_page(resp.text, base_url, label, def_prov, def_city, stype)
                    if not items:
                        break
                    for it in items:
                        if (it.effective_price or 0) <= settings.exception_max_price_eur:
                            results[it.external_id] = it
                    time.sleep(0.3)
                except Exception:
                    break
    return list(results.values())
