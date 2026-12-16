"""Scraper para Wallapop (particulares y profesionales en Andalucia y Espana)."""

from __future__ import annotations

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

WALLAPOP_API_URL = "https://api.wallapop.com/api/v3/search"


def _parse_wallapop_item(item: dict) -> RawListing | None:
    flags = item.get("flags") or {}
    if flags.get("sold") or flags.get("reserved") or flags.get("expired"):
        return None
    attrs = item.get("type_attributes") or {}
    gearbox = str(attrs.get("gearbox") or "")
    if gearbox and "manual" in gearbox.lower():
        return None

    title = str(item.get("title") or "").strip()
    desc = str(item.get("description") or "").strip()
    slug = str(item.get("web_slug") or "").strip()
    item_id = str(item.get("id") or slug)
    if not item_id or not title:
        return None

    url = f"https://es.wallapop.com/item/{slug}" if slug else f"https://es.wallapop.com/item/{item_id}"
    price_obj = item.get("price") or {}
    listed_price = parse_price(price_obj.get("amount"))
    price_cash, price_fin, eff_price, fin_only = extract_cash_and_financed_prices(desc, listed_price)
    if not has_explicit_cash_mention(desc) and looks_like_financed_price(listed_price, "", desc):
        price_cash = None
        price_fin = price_fin or listed_price
        eff_price = listed_price
        fin_only = True

    make = str(attrs.get("brand") or "").strip()
    model = str(attrs.get("model") or "").strip()
    version = str(attrs.get("version") or "").strip()
    year = parse_year(attrs.get("year"))
    km = parse_km(attrs.get("km"))
    hp = parse_hp(attrs.get("horsepower")) or parse_hp(f"{title} {version} {desc}")
    fuel = normalize_fuel(str(attrs.get("engine") or ""), f"{title} {version} {desc}")
    dgt = infer_dgt_label(fuel, year)

    loc = item.get("location") or {}
    city = str(loc.get("city") or "").strip()
    region = str(loc.get("region") or "").strip()
    prov_raw = str(loc.get("region2") or "").strip()
    zip_code = str(loc.get("postal_code") or "").strip()
    province = normalize_province(city=city, province=prov_raw, zip_code=zip_code)

    images = item.get("images") or []
    img_url = ""
    if images and isinstance(images[0], dict):
        urls = images[0].get("urls") or {}
        img_url = str(urls.get("big") or urls.get("medium") or urls.get("small") or "")

    is_pro = bool(item.get("is_top_profile"))
    seller_type = infer_seller_type("dealer" if is_pro else "particular", "", desc)

    has_cam, has_scr, has_sen, tags = detect_equipment(f"{title}\n{version}\n{desc}")

    return RawListing(
        source="wallapop",
        external_id=item_id,
        url=url,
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
        transmission=gearbox or "Automático",
        fuel=fuel,
        power_hp=hp,
        dgt_label=dgt,
        city=city,
        province=province,
        region=region,
        seller_type=seller_type,
        seller_name="",
        image_url=img_url,
        description=desc,
        has_camera=has_cam,
        has_screen=has_scr,
        has_sensors=has_sen,
        equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
        equipment_tags=tags,
        raw_data={"id": item_id, "attrs": attrs},
    )


def fetch_wallapop(settings: Settings, max_pages_per_query: int = 3) -> list[RawListing]:
    headers = {**DEFAULT_HEADERS, "X-DeviceOS": "0", "Accept": "application/json"}
    queries: list[dict[str, object]] = [
        {
            "name": "andalucia_recientes",
            "latitude": 36.7462,
            "longitude": -5.1612,
            "distance": 220000,
            "order_by": "newest",
            "min_sale_price": 4500,
            "pages": max_pages_per_query,
        },
        {
            "name": "andalucia_chollos",
            "latitude": 36.7462,
            "longitude": -5.1612,
            "distance": 220000,
            "order_by": "price_low_to_high",
            "min_sale_price": 5000,
            "pages": 2,
        },
        {
            "name": "espana_recientes",
            "latitude": 40.4168,
            "longitude": -3.7038,
            "order_by": "newest",
            "min_sale_price": 4500,
            "pages": max_pages_per_query,
        },
        {
            "name": "espana_hibrido",
            "latitude": 40.4168,
            "longitude": -3.7038,
            "keywords": "automatico hibrido",
            "order_by": "newest",
            "min_sale_price": 5000,
            "pages": 2,
        },
        {
            "name": "espana_camara",
            "latitude": 40.4168,
            "longitude": -3.7038,
            "keywords": "automatico camara",
            "order_by": "newest",
            "min_sale_price": 5000,
            "pages": 2,
        },
        {
            "name": "espana_km0",
            "latitude": 40.4168,
            "longitude": -3.7038,
            "keywords": "km0 automatico",
            "order_by": "newest",
            "min_sale_price": 6500,
            "pages": 1,
        },
        {
            "name": "espana_10k",
            "latitude": 40.4168,
            "longitude": -3.7038,
            "order_by": "newest",
            "min_sale_price": 4500,
            "max_sale_price": settings.budget10_exception_max_price_eur,
            "max_km": 115000,
            "pages": 3,
        },
        {
            "name": "andalucia_10k",
            "latitude": 36.7462,
            "longitude": -5.1612,
            "distance": 220000,
            "order_by": "newest",
            "min_sale_price": 4500,
            "max_sale_price": settings.budget10_exception_max_price_eur,
            "max_km": 120000,
            "pages": 2,
        },
        {
            "name": "andalucia_10k_baratos",
            "latitude": 36.7462,
            "longitude": -5.1612,
            "distance": 220000,
            "order_by": "price_low_to_high",
            "min_sale_price": 4500,
            "max_sale_price": settings.budget10_exception_max_price_eur,
            "max_km": 120000,
            "pages": 2,
        },
        *[
            {
                "name": f"espana_10k_{brand}",
                "latitude": 40.4168,
                "longitude": -3.7038,
                "keywords": brand,
                "order_by": "newest",
                "min_sale_price": 4500,
                "max_sale_price": settings.budget10_exception_max_price_eur,
                "max_km": 120000,
                "pages": 2 if brand in ("toyota", "hyundai", "kia", "seat", "skoda", "volkswagen") else 1,
            }
            for brand in ("toyota", "hyundai", "kia", "seat", "skoda", "volkswagen", "honda", "suzuki", "mazda", "dacia")
        ],
    ]

    results: dict[str, RawListing] = {}
    with httpx.Client(headers=headers, timeout=15.0, follow_redirects=True) as client:
        for q in queries:
            params: dict[str, object] = {
                "source": "search_box",
                "category_id": 100,
                "latitude": q["latitude"],
                "longitude": q["longitude"],
                "min_sale_price": q.get("min_sale_price", 4500),
                "max_sale_price": q.get("max_sale_price", settings.exception_max_price_eur),
                "max_km": q.get("max_km", settings.exception_max_km),
                "min_year": settings.min_year,
                "gearbox": "automatic",
                "order_by": q.get("order_by", "newest"),
            }
            if "distance" in q:
                params["distance"] = q["distance"]
            if "keywords" in q:
                params["keywords"] = q["keywords"]

            next_page: str | None = None
            n_pages = int(q.get("pages") or max_pages_per_query)
            for _ in range(n_pages):
                req_params = {"next_page": next_page} if next_page else params
                resp = client.get(WALLAPOP_API_URL, params=req_params)
                resp.raise_for_status()
                payload = resp.json()
                items = (
                    payload.get("data", {})
                    .get("section", {})
                    .get("payload", {})
                    .get("items", [])
                )
                for item in items:
                    parsed = _parse_wallapop_item(item)
                    if parsed:
                        results[parsed.external_id] = parsed

                next_page = (payload.get("meta") or {}).get("next_page")
                if not next_page:
                    break
                time.sleep(0.25)

    return list(results.values())
