"""Scraper para Flexicar (compraventa nacional con centros en Andalucia)."""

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
    infer_dgt_label,
    normalize_fuel,
    normalize_province,
    parse_hp,
    parse_km,
    parse_price,
    parse_year,
)

BASE_URL = "https://www.flexicar.es"


def _parse_flexicar_item(item: dict) -> RawListing | None:
    vid = str(item.get("id") or "").strip()
    if not vid:
        return None

    make = str(item.get("brand") or "").strip()
    model = str(item.get("model") or "").strip()
    version = str(item.get("version") or item.get("motor") or "").strip()
    title = f"{make} {model} {version}".strip() or str(item.get("title") or "").strip()
    if not title:
        return None

    trans = str(item.get("transmission") or "Automático")
    if "manual" in trans.lower() and "auto" not in trans.lower():
        return None

    # Ojo: en Flexicar "price" es el precio FINANCIANDO y "cashPrice" el precio al contado
    cash_price = parse_price(item.get("cashPrice"))
    fin_price = parse_price(item.get("price"))
    conditions = item.get("financingConditions") or {}
    finance_offer = {
        "monthly": parse_price(conditions.get("quotaPrice") or item.get("quotaPrice")),
        "months": conditions.get("months"),
        "tin": conditions.get("TAN"),
        "tae": conditions.get("TAEG"),
    }
    effective_price = cash_price or fin_price
    if not effective_price:
        return None

    km = parse_km(item.get("km"))
    year = parse_year(item.get("year") or item.get("registrationYear"))
    fuel = normalize_fuel(str(item.get("fuel") or ""), title)
    hp = parse_hp(item.get("power") or item.get("cv") or title)
    dgt = infer_dgt_label(fuel, year, str(item.get("ecoSticker") or item.get("label") or ""))

    dealership = str(item.get("carDealership") or "").strip()
    province = normalize_province(city=dealership, province=str(item.get("province") or ""))

    slug = str(item.get("slug") or item.get("url") or "").strip()
    if slug.startswith("http"):
        url = slug
    elif slug.startswith("/"):
        url = f"{BASE_URL}{slug}"
    elif slug:
        url = f"{BASE_URL}/coches-ocasion/{slug}/"
    else:
        url = f"{BASE_URL}/coches-ocasion/{vid}/"

    img_url = str(item.get("image") or "")
    has_cam, has_scr, has_sen, tags = detect_equipment(title)

    return RawListing(
        source="flexicar",
        external_id=vid,
        url=url,
        title=title,
        make=make,
        model=model,
        version=version,
        year=year,
        km=km,
        price_listed=effective_price,
        price_cash=cash_price,
        price_financed=fin_price,
        effective_price=effective_price,
        price_is_financed_only=bool(fin_price and not cash_price),
        transmission=trans,
        fuel=fuel,
        power_hp=hp,
        dgt_label=dgt,
        city=dealership,
        province=province,
        seller_type="compraventa",
        seller_name=f"Flexicar {dealership}".strip(),
        image_url=img_url,
        description="",
        has_camera=has_cam,
        has_screen=has_scr,
        has_sensors=has_sen,
        equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
        equipment_tags=tags,
        raw_data={"id": vid},
        finance_offer={k: v for k, v in finance_offer.items() if v},
    )


def fetch_flexicar(settings: Settings) -> list[RawListing]:
    results: dict[str, RawListing] = {}
    urls = [f"{BASE_URL}/transmision-automatica/segunda-mano/"] + [
        f"{BASE_URL}/transmision-automatica/segunda-mano/{zona}/"
        for zona in ("malaga", "cadiz", "sevilla", "granada", "cordoba", "andalucia")
    ]
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for base in urls:
            resp = client.get(base)
            if resp.status_code == 404:
                continue
            resp.raise_for_status()
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
            if not m:
                continue
            pp = json.loads(m.group(1)).get("props", {}).get("pageProps", {})
            for item in pp.get("initialVehicles") or []:
                parsed = _parse_flexicar_item(item)
                if parsed and (parsed.effective_price or 0) <= settings.exception_max_price_eur:
                    results[parsed.external_id] = parsed
            time.sleep(0.35)
    return list(results.values())
