"""Scraper para AutoScout24 Espana (__NEXT_DATA__)."""

from __future__ import annotations

import json
import re
import time
import httpx

from ..config import Settings
from ..models import RawListing
from .base import (
    DEFAULT_HEADERS,
    detect_equipment,
    extract_cash_and_financed_prices,
    has_explicit_cash_mention,
    infer_dgt_label,
    infer_seller_type,
    looks_like_financed_price,
    normalize_fuel,
    normalize_province,
    parse_hp,
    parse_km,
    parse_price,
    parse_year,
)

BASE_URL = "https://www.autoscout24.es"


def _parse_as24_listing(item: dict) -> RawListing | None:
    ad_id = str(item.get("id") or "").strip()
    rel_url = str(item.get("url") or "").strip()
    if not ad_id or not rel_url:
        return None
    url = rel_url if rel_url.startswith("http") else f"{BASE_URL}{rel_url}"

    veh = item.get("vehicle") or {}
    make = str(veh.get("make") or "").strip()
    model = str(veh.get("model") or "").strip()
    version = str(veh.get("modelVersionInput") or veh.get("variant") or "").strip()
    title = f"{make} {model} {version}".strip()
    if not title:
        return None

    trans = str(veh.get("transmission") or "Automático")
    if "manual" in trans.lower() and "auto" not in trans.lower():
        return None

    price_obj = item.get("price") or {}
    listed_price = parse_price(price_obj.get("priceRaw") or price_obj.get("priceFormatted"))
    is_cond = bool(price_obj.get("isConditionalPrice"))
    price_eval = price_obj.get("priceEvaluation")
    is_super = bool(item.get("superDeal"))

    details = item.get("vehicleDetails") or []
    km = parse_km(veh.get("mileageInKm"))
    year = None
    hp = None
    fuel_raw = str(veh.get("fuel") or "")
    for d in details:
        icon = str(d.get("iconName") or "")
        val = str(d.get("data") or "")
        if icon == "mileage_odometer" and km is None:
            km = parse_km(val)
        elif icon == "calendar" and year is None:
            year = parse_year(val)
        elif icon == "speedometer" and hp is None:
            hp = parse_hp(val)
        elif icon == "gas_pump" and not fuel_raw:
            fuel_raw = val

    fuel = normalize_fuel(fuel_raw, f"{title}")
    dgt = infer_dgt_label(fuel, year)

    loc = item.get("location") or {}
    city = str(loc.get("city") or "").strip().title()
    zip_code = str(loc.get("zip") or "").strip()
    province = normalize_province(city=city, zip_code=zip_code)

    seller = item.get("seller") or {}
    seller_name = str(seller.get("companyName") or seller.get("contactName") or "").strip()
    seller_type = infer_seller_type(str(seller.get("type") or ""), seller_name, "")

    imgs = item.get("images") or item.get("ocsImagesA") or []
    img_url = str(imgs[0]) if imgs else ""

    sub = str(veh.get("subtitle") or "")
    has_cam, has_scr, has_sen, tags = detect_equipment(f"{title} {sub}")
    cash_p, fin_p, eff_p, fin_only = extract_cash_and_financed_prices(sub, listed_price)
    explicit_cash = has_explicit_cash_mention(sub)
    if is_cond or (not explicit_cash and looks_like_financed_price(listed_price, seller_name, sub)):
        cash_p = None
        fin_p = fin_p or listed_price
        eff_p = listed_price
        fin_only = True
    elif seller_type != "particular" and not explicit_cash:
        # En AutoScout24 muchos concesionarios esconden el precio contado real en "Comentarios" de la ficha
        cash_p = None

    return RawListing(
        source="autoscout24",
        external_id=ad_id,
        url=url,
        title=title,
        make=make,
        model=model,
        version=version,
        year=year,
        km=km,
        price_listed=listed_price,
        price_cash=cash_p,
        price_financed=fin_p,
        effective_price=eff_p,
        price_is_financed_only=fin_only,
        transmission=trans,
        fuel=fuel,
        power_hp=hp,
        dgt_label=dgt,
        city=city,
        province=province,
        seller_type=seller_type,
        seller_name=seller_name,
        image_url=img_url,
        description=sub,
        has_camera=has_cam,
        has_screen=has_scr,
        has_sensors=has_sen,
        equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
        equipment_tags=tags,
        is_super_deal=is_super,
        price_evaluation=price_eval if isinstance(price_eval, int) else None,
        raw_data={"id": ad_id, "price": price_obj},
    )


def fetch_autoscout24(settings: Settings, max_pages: int = 5) -> list[RawListing]:
    results: dict[str, RawListing] = {}
    b10 = settings.budget10_exception_max_price_eur
    urls_to_fetch = [
        f"{BASE_URL}/lst?gear=A&cy=E&pricefrom=4500&priceto={settings.exception_max_price_eur}&kmto={settings.exception_max_km}&fregfrom={settings.min_year}&seatsfrom=5&damaged_listing=exclude&sort=age&desc=1&page={p}"
        for p in range(1, max_pages + 1)
    ] + [
        # Busqueda dedicada en radio de 200 km alrededor de Ronda (29400) / Setenil / Malaga / Cadiz / Sevilla
        f"{BASE_URL}/lst?gear=A&cy=E&pricefrom=4500&priceto={settings.exception_max_price_eur}&kmto={settings.exception_max_km}&fregfrom={settings.min_year}&seatsfrom=5&damaged_listing=exclude&zip=29400&zipr=200&sort=age&desc=1&page={p}"
        for p in range(1, 4)
    ] + [
        f"{BASE_URL}/lst?gear=A&cy=E&pricefrom=5500&priceto={settings.exception_max_price_eur}&kmto={settings.exception_max_km}&fregfrom=2019&seatsfrom=5&damaged_listing=exclude&sort=price&desc=0&page={p}"
        for p in range(1, 4)
    ] + [
        # Busqueda especial Km0 / seminuevos diciembre (2022+, <=40.000 km)
        f"{BASE_URL}/lst?gear=A&cy=E&pricefrom=6500&priceto={settings.exception_max_price_eur}&kmto=40000&fregfrom=2022&seatsfrom=5&damaged_listing=exclude&sort=price&desc=0&page={p}"
        for p in (1, 2)
    ] + [
        # Seccion Presupuesto <= 10.000 EUR (España + radio 200 km Ronda + marcas fiables)
        f"{BASE_URL}/lst?gear=A&cy=E&pricefrom=4500&priceto={b10}&kmto=120000&fregfrom={settings.min_year}&seatsfrom=5&damaged_listing=exclude&sort=age&desc=1&page={p}"
        for p in range(1, 4)
    ] + [
        f"{BASE_URL}/lst?gear=A&cy=E&pricefrom=4500&priceto={b10}&kmto=120000&fregfrom={settings.min_year}&seatsfrom=5&damaged_listing=exclude&zip=29400&zipr=200&sort=age&desc=1&page={p}"
        for p in (1, 2)
    ] + [
        f"{BASE_URL}/lst?gear=A&cy=E&pricefrom=4500&priceto={b10}&kmto=120000&fregfrom={settings.min_year}&seatsfrom=5&damaged_listing=exclude&zip=29400&zipr=200&sort=price&desc=0&page=1",
        f"{BASE_URL}/lst/toyota?gear=A&cy=E&pricefrom=4500&priceto={b10}&kmto=120000&fregfrom={settings.min_year}&seatsfrom=5&damaged_listing=exclude&sort=price&desc=0&page=1",
        f"{BASE_URL}/lst/toyota?gear=A&cy=E&pricefrom=4500&priceto={b10}&kmto=120000&fregfrom={settings.min_year}&seatsfrom=5&damaged_listing=exclude&sort=price&desc=0&page=2",
    ] + [
        f"{BASE_URL}/lst/{slug}?gear=A&cy=E&pricefrom=4500&priceto={b10}&kmto=120000&fregfrom={settings.min_year}&seatsfrom=5&damaged_listing=exclude&sort=price&desc=0&page=1"
        for slug in ("hyundai", "kia", "seat", "skoda", "volkswagen", "honda", "suzuki", "mazda", "dacia", "fiat")
    ]
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for url in urls_to_fetch:
            resp = client.get(url)
            resp.raise_for_status()
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
            if not m:
                continue
            data = json.loads(m.group(1))
            listings = data.get("props", {}).get("pageProps", {}).get("listings", [])
            for item in listings:
                parsed = _parse_as24_listing(item)
                if parsed:
                    results[parsed.external_id] = parsed
            time.sleep(0.25)
    return list(results.values())
