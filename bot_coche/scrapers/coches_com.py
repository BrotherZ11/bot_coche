"""Scraper para Coches.com (__NEXT_DATA__ con precio al contado y financiado)."""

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
    infer_dgt_label,
    infer_seller_type,
    normalize_fuel,
    normalize_province,
    parse_hp,
    parse_km,
    parse_price,
    parse_year,
)

BASE_URL = "https://www.coches.com"


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _extract_links_map(html: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "lxml")
    mapping: dict[str, str] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/coches-segunda-mano/ocasion-" in href and "id=" in href:
            m = re.search(r"id=([^&]+)", href)
            if m:
                full = href if href.startswith("http") else f"{BASE_URL}{href}"
                mapping[m.group(1)] = full
    return mapping


def _parse_coches_com_item(item: dict, links_map: dict[str, str]) -> RawListing | None:
    ad_id = str(item.get("id") or "").strip()
    visible_id = str(item.get("visibleId") or "").strip()
    if not ad_id:
        return None

    make = str((item.get("make") or {}).get("name") or "").strip().title()
    model = str((item.get("model") or {}).get("name") or "").strip()
    version = str((item.get("version") or {}).get("name") or "").strip()
    title = f"{make} {model} {version}".strip()
    if not title:
        return None

    trans = str((item.get("transmission") or {}).get("name") or "Automático")
    if "manual" in trans.lower() and "auto" not in trans.lower():
        return None

    cash_price = parse_price((item.get("price") or {}).get("amount"))
    offer_price = parse_price((item.get("priceOffer") or {}).get("amount"))
    effective_price = cash_price or offer_price
    if not effective_price:
        return None

    km = parse_km((item.get("mileage") or {}).get("amount"))
    reg = item.get("registration") or {}
    year = parse_year(reg.get("year"))

    engine = item.get("engine") or {}
    hp = parse_hp(engine.get("horsePower") or engine.get("cv") or version)
    v_up = f"{title} {version}".upper()
    if "120H" in v_up and (hp is None or hp < 100):
        hp = 116
    elif "140H" in v_up and (hp is None or hp < 110):
        hp = 140
    elif "125H" in v_up and (hp is None or hp < 105):
        hp = 122
    fuel_raw = str((item.get("fuel") or {}).get("name") or "")
    fuel = normalize_fuel(fuel_raw, version)

    tag_obj = item.get("pollutionTag") or {}
    dgt_raw = str(tag_obj.get("name") or tag_obj.get("label") or "") if isinstance(tag_obj, dict) else str(tag_obj)
    dgt = infer_dgt_label(fuel, year, dgt_raw)

    prov_raw = str((item.get("currentProvince") or {}).get("name") or "").strip()
    dealer = item.get("dealer") or {}
    showrooms = item.get("showroomList") or []
    sr_city = ""
    sr_prov = ""
    if showrooms and isinstance(showrooms[0], dict):
        raw_sr_city = showrooms[0].get("city") or showrooms[0].get("town") or ""
        sr_city = str(raw_sr_city.get("Name") or raw_sr_city.get("name") or "" if isinstance(raw_sr_city, dict) else raw_sr_city).strip()
        raw_sr_prov = showrooms[0].get("province") or ""
        sr_prov = str(raw_sr_prov.get("Name") or raw_sr_prov.get("name") or "" if isinstance(raw_sr_prov, dict) else raw_sr_prov).strip()
    seller_name = str(dealer.get("name") or dealer.get("companyName") or "").strip()
    city = str(dealer.get("city") or sr_city or "").strip()
    province = normalize_province(city=city, province=sr_prov or prov_raw)
    seller_type = infer_seller_type("dealer" if dealer or not item.get("isIndividual") else "particular", seller_name, "")

    url = links_map.get(visible_id) or links_map.get(ad_id)
    if not url:
        slug = _slugify(f"{make} {model} {version}")
        url = f"{BASE_URL}/coches-segunda-mano/ocasion-{slug}.htm?id={visible_id or ad_id}"

    img_url = str(item.get("image") or "")
    extra_str = json.dumps(item.get("extraData") or {}, ensure_ascii=False)
    has_cam, has_scr, has_sen, tags = detect_equipment(f"{title} {extra_str}")

    return RawListing(
        source="coches_com",
        external_id=ad_id,
        url=url,
        title=title,
        make=make,
        model=model,
        version=version,
        year=year,
        km=km,
        price_listed=cash_price or offer_price,
        price_cash=cash_price,
        price_financed=offer_price if (offer_price and cash_price and offer_price < cash_price) else None,
        effective_price=effective_price,
        price_is_financed_only=bool(offer_price and not cash_price),
        transmission=trans,
        fuel=fuel,
        power_hp=hp,
        dgt_label=dgt,
        city=city,
        province=province,
        seller_type=seller_type,
        seller_name=seller_name,
        image_url=img_url,
        description="",
        has_camera=has_cam,
        has_screen=has_scr,
        has_sensors=has_sen,
        equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
        equipment_tags=tags,
        raw_data={"id": ad_id, "visibleId": visible_id},
    )


def fetch_coches_com(settings: Settings, max_pages: int = 5) -> list[RawListing]:
    results: dict[str, RawListing] = {}
    b10 = settings.budget10_exception_max_price_eur
    urls = [
        f"{BASE_URL}/coches-segunda-mano/coches-automaticos.htm?precio_hasta={settings.exception_max_price_eur}&km_hasta={settings.exception_max_km}&page={p}"
        for p in range(1, max_pages + 1)
    ] + [
        f"{BASE_URL}/coches-segunda-mano/automaticos-en-malaga.htm?precio_hasta={settings.exception_max_price_eur}&km_hasta={settings.exception_max_km}",
        f"{BASE_URL}/coches-segunda-mano/automaticos-en-cadiz.htm?precio_hasta={settings.exception_max_price_eur}&km_hasta={settings.exception_max_km}",
        f"{BASE_URL}/coches-segunda-mano/automaticos-en-sevilla.htm?precio_hasta={settings.exception_max_price_eur}&km_hasta={settings.exception_max_km}",
        f"{BASE_URL}/coches-segunda-mano/automaticos-en-cordoba.htm?precio_hasta={settings.exception_max_price_eur}&km_hasta={settings.exception_max_km}",
        f"{BASE_URL}/coches-segunda-mano/automaticos-en-granada.htm?precio_hasta={settings.exception_max_price_eur}&km_hasta={settings.exception_max_km}",
        f"{BASE_URL}/km0/coches-automaticos.htm?precio_hasta={settings.exception_max_price_eur}",
    ] + [
        # Seccion Presupuesto <= 10.000 EUR (España + Andalucia + marcas fiables)
        f"{BASE_URL}/coches-segunda-mano/coches-automaticos.htm?precio_hasta={b10}&km_hasta=120000&page={p}"
        for p in range(1, 4)
    ] + [
        f"{BASE_URL}/coches-segunda-mano/automaticos-en-{prov}.htm?precio_hasta={b10}&km_hasta=120000"
        for prov in ("malaga", "sevilla", "cadiz", "cordoba", "granada")
    ] + [
        f"{BASE_URL}/coches-segunda-mano/{slug}-automaticos.htm?precio_hasta={b10}&km_hasta=120000"
        for slug in ("toyota", "hyundai", "kia", "seat", "skoda", "volkswagen", "dacia", "honda", "suzuki", "mazda")
    ]
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for url in urls:
            resp = client.get(url)
            if resp.status_code == 404:
                continue
            resp.raise_for_status()
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.S)
            if not m:
                continue
            links_map = _extract_links_map(resp.text)
            data = json.loads(m.group(1))
            cl = (
                data.get("props", {})
                .get("pageProps", {})
                .get("classifieds", {})
                .get("classifiedList", [])
            )
            if not cl:
                continue
            for item in cl:
                parsed = _parse_coches_com_item(item, links_map)
                if parsed:
                    results[parsed.external_id] = parsed
            time.sleep(0.25)
    return list(results.values())
