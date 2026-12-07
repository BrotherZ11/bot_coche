"""Descubrimiento web via Bing RSS para portales cerrados y concesionarios locales."""

from __future__ import annotations

import hashlib
import re
import time
import xml.etree.ElementTree as ET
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

BING_RSS_URL = "https://www.bing.com/search"

DISCOVERY_QUERIES = [
    'site:coches.net "automático" (cámara OR pantalla) (Málaga OR Ronda OR Cádiz OR Sevilla)',
    'site:milanuncios.com coche automatico (Málaga OR Cádiz OR Sevilla) menos 15000',
    'site:spoticar.es OR site:dasweltauto.es OR site:toyota.es automatico ocasion',
    'concesionario ocasion automatico (Málaga OR Ronda OR Marbella OR Sevilla OR Cádiz) € km',
]


def _parse_rss_items(xml_text: str) -> list[RawListing]:
    listings: list[RawListing] = []
    root = ET.fromstring(xml_text)
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc = (item.findtext("description") or "").strip()
        if not title or not link:
            continue

        # Ignorar paginas genericas de indice sin indicios de vehiculo concreto
        combined = f"{title} {desc}"
        price = parse_price(combined)
        if not price or price < 2500:
            continue

        km = parse_km(combined)
        year = parse_year(combined)
        hp = parse_hp(combined)
        fuel = normalize_fuel("", combined)
        dgt = infer_dgt_label(fuel, year)
        province = normalize_province(city=combined, province=combined)
        has_cam, has_scr, has_sen, tags = detect_equipment(combined)

        if "manual" in combined.lower() and "autom" not in combined.lower():
            continue

        ext_id = hashlib.sha1(link.encode("utf-8")).hexdigest()[:16]
        listings.append(
            RawListing(
                source="web_discovery",
                external_id=ext_id,
                url=link,
                title=title[:140],
                year=year,
                km=km,
                price_listed=price,
                price_cash=price,
                effective_price=price,
                transmission="Automático",
                fuel=fuel,
                power_hp=hp,
                dgt_label=dgt,
                province=province,
                seller_type="descubrimiento_web",
                seller_name=re.sub(r"^https?://(?:www\.)?([^/]+).*$", r"\1", link),
                description=desc[:600],
                has_camera=has_cam,
                has_screen=has_scr,
                has_sensors=has_sen,
                equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
                equipment_tags=tags,
                raw_data={"rss_link": link},
            )
        )
    return listings


def fetch_web_discovery(settings: Settings) -> list[RawListing]:
    results: dict[str, RawListing] = {}
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=12.0, follow_redirects=True) as client:
        for query in DISCOVERY_QUERIES:
            try:
                resp = client.get(BING_RSS_URL, params={"format": "rss", "q": query, "mkt": "es-ES"})
                if resp.status_code != 200:
                    continue
                for item in _parse_rss_items(resp.text):
                    if (item.effective_price or 0) <= settings.exception_max_price_eur:
                        results[item.external_id] = item
                time.sleep(0.4)
            except Exception:
                continue
    return list(results.values())
