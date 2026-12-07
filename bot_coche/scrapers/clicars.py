"""Scraper para Clicars (separa precio al contado vs financiado y verifica automatico)."""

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
    infer_dgt_label,
    normalize_fuel,
    parse_hp,
    parse_km,
    parse_price,
    parse_year,
)

BASE_URL = "https://www.clicars.com"


def _parse_clicars_html(html: str) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")
    results: list[RawListing] = []
    for art in soup.find_all("article"):
        a = art.find("a", href=True)
        if not a:
            continue
        href = a["href"].strip()
        if "/coches-segunda-mano" not in href:
            continue
        url = href if href.startswith("http") else f"{BASE_URL}{href}"
        ext_m = re.search(r"-(\d+)$", url)
        ext_id = ext_m.group(1) if ext_m else str(abs(hash(url)))

        txt = re.sub(r"\s+", " ", art.get_text(" | ", strip=True))
        low = txt.lower()
        # Clicars a veces ignora el filtro en URL: validar estrictamente que no sea Manual
        if "manual" in low and "automático" not in low and "automatico" not in low:
            continue
        if "automático" not in low and "automatico" not in low:
            continue

        # Clicars muestra normalmente dos precios grandes (al contado primero o mayor, financiado menor)
        prices = [parse_price(m) for m in re.findall(r"(\d{1,2}\.\d{3})\s*€", txt)]
        prices = [p for p in prices if p and p >= 3500]
        if not prices:
            continue
        cash_price = max(prices)
        fin_price = min(prices) if len(prices) > 1 and min(prices) < cash_price else None

        km_m = re.search(r"(\d{1,3}(?:\.\d{3})+|\d+)\s*km", txt, re.I)
        km = parse_km(km_m.group(1)) if km_m else None
        year = parse_year(txt)
        hp = parse_hp(txt)
        fuel = normalize_fuel("", txt)
        dgt = infer_dgt_label(fuel, year)

        slug = url.rsplit("/", 1)[-1]
        title = re.sub(r"^comprar-", "", slug)
        title = re.sub(r"-\d{4}-\d+$", "", title).replace("-", " ").strip().title()
        parts = title.split()

        img_el = art.find("img")
        img_url = str(img_el.get("data-src") or img_el.get("src") or "") if img_el else ""
        has_cam, has_scr, has_sen, tags = detect_equipment(txt)

        results.append(
            RawListing(
                source="clicars",
                external_id=ext_id,
                url=url,
                title=title,
                make=parts[0] if parts else "",
                model=parts[1] if len(parts) > 1 else "",
                year=year,
                km=km,
                price_listed=cash_price,
                price_cash=cash_price,
                price_financed=fin_price,
                effective_price=cash_price,
                price_is_financed_only=False,
                transmission="Automático",
                fuel=fuel,
                power_hp=hp,
                dgt_label=dgt,
                city="Málaga / Entrega nacional",
                province="Málaga",
                seller_type="compraventa",
                seller_name="Clicars",
                image_url=img_url,
                description=txt[:500],
                has_camera=has_cam,
                has_screen=has_scr,
                has_sensors=has_sen,
                equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
                equipment_tags=tags,
                raw_data={"url": url},
            )
        )
    return results


def fetch_clicars(settings: Settings, max_pages: int = 2) -> list[RawListing]:
    results: dict[str, RawListing] = {}
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for page in range(1, max_pages + 1):
            url = (
                f"{BASE_URL}/coches-segunda-mano-ocasion"
                f"?gearbox=automatico&maxPrice={settings.exception_max_price_eur}&page={page}"
            )
            resp = client.get(url)
            if resp.status_code != 200:
                break
            items = _parse_clicars_html(resp.text)
            if not items:
                break
            for item in items:
                if (item.effective_price or 0) <= settings.exception_max_price_eur:
                    results[item.external_id] = item
            time.sleep(0.35)
    return list(results.values())
