"""Scraper para OcasionPlus (ordenado por precio al contado real)."""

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
    normalize_fuel,
    parse_hp,
    parse_km,
    parse_price,
    parse_year,
)

BASE_URL = "https://www.ocasionplus.com"


def _parse_ocasionplus_html(html: str) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")
    results: list[RawListing] = []
    seen: set[str] = set()

    # Extraer objetos Product/Offer embebidos en JSON
    for m in re.finditer(
        r'"price"\s*:\s*(\d{4,6})\s*,[^\}]{0,300}"url"\s*:\s*"(https://www\.ocasionplus\.com/coches-segunda-mano/[^"]+)"',
        html,
    ):
        cash_price = parse_price(m.group(1))
        url = m.group(2)
        if not cash_price or url in seen:
            continue
        seen.add(url)

        slug = url.rsplit("/", 1)[-1]
        km_m = re.search(r"con-(\d+)km", slug)
        km = parse_km(km_m.group(1)) if km_m else None
        year_m = re.search(r"-((?:19|20)\d{2})-[a-z0-9]+$", slug)
        year = parse_year(year_m.group(1)) if year_m else parse_year(slug)

        clean_title = re.sub(r"-con-\d+km.*$", "", slug).replace("-", " ").strip().title()
        if not clean_title:
            continue

        parts = clean_title.split()
        make = parts[0] if parts else ""
        model = parts[1] if len(parts) > 1 else ""
        fuel = normalize_fuel("", clean_title)
        hp = parse_hp(clean_title)
        dgt = infer_dgt_label(fuel, year)
        has_cam, has_scr, has_sen, tags = detect_equipment(clean_title)
        ext_id = slug.rsplit("-", 1)[-1] if "-" in slug else slug

        results.append(
            RawListing(
                source="ocasionplus",
                external_id=ext_id,
                url=url,
                title=clean_title,
                make=make,
                model=model,
                year=year,
                km=km,
                price_listed=cash_price,
                price_cash=cash_price,
                effective_price=cash_price,
                price_is_financed_only=False,
                transmission="Automático",
                fuel=fuel,
                power_hp=hp,
                dgt_label=dgt,
                city="Entrega nacional",
                province="Nacional",
                seller_type="compraventa",
                seller_name="OcasionPlus",
                has_camera=has_cam,
                has_screen=has_scr,
                has_sensors=has_sen,
                equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
                equipment_tags=tags,
                raw_data={"slug": slug},
            )
        )

    # Complementar con tarjetas HTML si existen
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/coches-segunda-mano/" not in href or "-con-" not in href:
            continue
        full_url = href if href.startswith("http") else f"{BASE_URL}{href}"
        if full_url in seen:
            continue
        txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        if "€" not in txt:
            continue
        price = parse_price(txt)
        if not price or price < 3500:
            continue
        seen.add(full_url)
        slug = full_url.rsplit("/", 1)[-1]
        km_m = re.search(r"con-(\d+)km", slug)
        km = parse_km(km_m.group(1)) if km_m else parse_km(txt)
        year = parse_year(slug) or parse_year(txt)
        clean_title = re.sub(r"-con-\d+km.*$", "", slug).replace("-", " ").strip().title()
        parts = clean_title.split()
        results.append(
            RawListing(
                source="ocasionplus",
                external_id=slug.rsplit("-", 1)[-1],
                url=full_url,
                title=clean_title,
                make=parts[0] if parts else "",
                model=parts[1] if len(parts) > 1 else "",
                year=year,
                km=km,
                price_listed=price,
                price_cash=price,
                effective_price=price,
                transmission="Automático",
                fuel=normalize_fuel("", f"{clean_title} {txt}"),
                dgt_label=infer_dgt_label(normalize_fuel("", clean_title), year),
                city="Entrega nacional",
                province="Nacional",
                seller_type="compraventa",
                seller_name="OcasionPlus",
            )
        )
    return results


def fetch_ocasionplus(settings: Settings, max_pages: int = 2) -> list[RawListing]:
    results: dict[str, RawListing] = {}
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for page in range(1, max_pages + 1):
            url = f"{BASE_URL}/coches-segunda-mano/automaticos?orderBy=price_asc&page={page}"
            resp = client.get(url)
            if resp.status_code != 200:
                break
            items = _parse_ocasionplus_html(resp.text)
            if not items:
                break
            for item in items:
                if (item.effective_price or 0) <= settings.exception_max_price_eur:
                    results[item.external_id] = item
            time.sleep(0.35)
    return list(results.values())
