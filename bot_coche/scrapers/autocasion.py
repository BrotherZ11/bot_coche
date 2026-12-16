"""Scraper para Autocasion.com (separa precio al contado y financiado explicitamente)."""

from __future__ import annotations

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
    infer_seller_type,
    is_manual_car,
    normalize_fuel,
    normalize_province,
    parse_hp,
    parse_km,
    parse_price_strict_eur,
    parse_year,
)

BASE_URL = "https://www.autocasion.com"


def _parse_autocasion_page(html: str) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")
    listings: list[RawListing] = []
    for art in soup.find_all("article"):
        a = art.find("a", href=True)
        if not a:
            continue
        href = a["href"].strip()
        if "/coches-" not in href:
            continue
        url = href if href.startswith("http") else f"{BASE_URL}{href}"
        ext_m = re.search(r"(ref\d+|[a-f0-9]{10,})", url)
        ext_id = ext_m.group(1) if ext_m else str(abs(hash(url)))

        text = re.sub(r"\s+", " ", art.get_text(" | ", strip=True))
        if "manual" in text.lower() and "autom" not in text.lower() and "dsg" not in text.lower():
            continue

        h_el = art.find(["h2", "h3"])
        title = h_el.get_text(" ", strip=True) if h_el else ""
        if not title:
            parts = [p.strip() for p in text.split("|") if len(p.strip()) > 4]
            title = parts[1] if len(parts) > 1 else (parts[0] if parts else "")
        if not title:
            continue
        if is_manual_car(title, "", "", text):
            continue

        cash, fin, eff, fin_only = extract_cash_and_financed_prices(text, None)
        if not eff:
            eff = parse_price_strict_eur(text)
            cash = eff
        if not eff or eff < 2500:
            continue

        km_m = re.search(r"(\d{1,3}(?:\.\d{3})+|\d+)\s*km", text, re.I)
        km = parse_km(km_m.group(1)) if km_m else None
        year = parse_year(text)
        hp = parse_hp(f"{title} {text}")
        fuel = normalize_fuel("", text)
        dgt = infer_dgt_label(fuel, year)

        # Provincia suele aparecer justo despues del kilometraje en la tarjeta
        prov_m = re.search(r"km\s*\|\s*([^|]+)", text, re.I)
        province = normalize_province(province=prov_m.group(1) if prov_m else "", city=text)

        img_el = art.find("img")
        img_url = ""
        if img_el:
            img_url = str(img_el.get("data-src") or img_el.get("src") or "")
            if img_url.startswith("//"):
                img_url = "https:" + img_url

        is_super = "súper oferta" in text.lower() or "super oferta" in text.lower() or "buen precio" in text.lower()
        parts_t = title.split()
        make = parts_t[0].title() if parts_t else ""
        model = parts_t[1] if len(parts_t) > 1 else ""

        has_cam, has_scr, has_sen, tags = detect_equipment(f"{title} {text}")
        listings.append(
            RawListing(
                source="autocasion",
                external_id=ext_id,
                url=url,
                title=title,
                make=make,
                model=model,
                year=year,
                km=km,
                price_listed=eff,
                price_cash=cash,
                price_financed=fin,
                effective_price=eff,
                price_is_financed_only=fin_only,
                transmission="Automático",
                fuel=fuel,
                power_hp=hp,
                dgt_label=dgt,
                province=province,
                seller_type=infer_seller_type("dealer", text[:80], text),
                image_url=img_url,
                description=text[:500],
                has_camera=has_cam,
                has_screen=has_scr,
                has_sensors=has_sen,
                equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
                equipment_tags=tags,
                is_super_deal=is_super,
                raw_data={"url": url},
            )
        )
    return listings


def fetch_autocasion(settings: Settings, max_pages: int = 5) -> list[RawListing]:
    results: dict[str, RawListing] = {}
    b10 = settings.budget10_exception_max_price_eur
    urls = [
        f"{BASE_URL}/coches-segunda-mano/cambio-automatic?precio_hasta={settings.exception_max_price_eur}&direction=desc&sort=updated_at&page={p}"
        for p in range(1, max_pages + 1)
    ] + [
        f"{BASE_URL}/coches-segunda-mano/cambio-automatic?precio_hasta={settings.exception_max_price_eur}&direction=asc&sort=price&page={p}"
        for p in range(1, 4)
    ] + [
        f"{BASE_URL}/coches-segunda-mano/cambio-automatic?precio_hasta={b10}&direction=desc&sort=updated_at&page={p}"
        for p in range(1, 4)
    ] + [
        f"{BASE_URL}/coches-segunda-mano/cambio-automatic?precio_hasta={b10}&direction=asc&sort=price&page={p}"
        for p in range(1, 4)
    ] + [
        f"{BASE_URL}/coches-segunda-mano/{slug}-cambio-automatic?precio_hasta={b10}&direction=asc&sort=price"
        for slug in ("toyota", "hyundai", "kia", "seat", "skoda", "volkswagen")
    ]

    with httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for url in urls:
            resp = client.get(url)
            if resp.status_code == 404:
                continue
            if resp.status_code in (403, 429):
                # Bloqueo anti-bot en IP de datacenter; salir limpiamente sin romper el escaneo
                return list(results.values())
            resp.raise_for_status()
            for item in _parse_autocasion_page(resp.text):
                if (item.effective_price or 0) <= settings.exception_max_price_eur:
                    results[item.external_id] = item
            time.sleep(0.25)
    return list(results.values())
