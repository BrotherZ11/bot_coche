"""OcasionPlus: tarjetas con precio al contado, precio financiado y cuota."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from ..config import Settings
from ..models import RawListing
from .base import normalize_province, parse_hp, parse_km, parse_year
from .common import build_listing, crawl, to_int

BASE_URL = "https://www.ocasionplus.com"


def _parse_ocasionplus_html(html: str) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")
    out: list[RawListing] = []
    for card in soup.find_all("div", class_=re.compile(r"cardVehicle-module.*__card$")):
        link = card.find("a", href=re.compile(r"^/coches-segunda-mano/.+-con-\d+km-"))
        if not link:
            continue
        parts = [p.strip() for p in card.get_text("|", strip=True).split("|") if p.strip()]
        text = "|".join(parts)
        if "Automático" not in parts:
            continue
        auto_i = parts.index("Automático")
        prices = [to_int(p) for p in re.findall(r"(?:^|\|)(\d{1,3}\.\d{3})\s*\|?€", text.split("desde")[0])]
        price_i = next((i for i, p in enumerate(parts) if re.match(r"\d{1,3}\.\d{3}", p)), 2)
        km_m = re.search(r"([\d.]+)\s*\|?Km", text, re.I)
        monthly = re.search(r"desde\|(\d+)\|", text)
        name = parts[max(0, price_i - 2)]
        version = parts[price_i - 1] if price_i >= 2 else ""
        make, _, model = name.partition(" ")
        slug = link["href"].rsplit("/", 1)[-1]
        # Antes del centro pueden salir distintivos ("Unico propietario", "Libro de revisiones")
        tail = parts[auto_i + 1:]
        center = next((p for p in tail if " - " in p), tail[-1] if tail else "")
        img = next((i for i in card.find_all("img") if i.get("alt") != "water-mark-car" and "http" in str(i.get("src"))), None)
        item = build_listing(
            source="ocasionplus",
            external_id=slug.rsplit("-", 1)[-1],
            url=f"{BASE_URL}{link['href']}",
            make=make,
            model=model,
            version=version,
            year=parse_year((re.search(r"-(20\d{2})-[a-z0-9]+$", slug) or [None, None])[1]),
            km=parse_km(km_m.group(1)) if km_m else None,
            cash=max(prices) if prices else None,
            financed=min(prices) if len(prices) > 1 else None,
            fuel=parts[auto_i - 1] if auto_i else "",
            hp=parse_hp(version),
            description=" · ".join(p for p in tail if p != center)[:300],
            finance_offer={"monthly": to_int(monthly.group(1)) if monthly else None},
            city=center.split(" - ")[0],
            province=normalize_province(province=center) if center else "Nacional",
            seller_type="compraventa",
            seller_name="OcasionPlus",
            image_url=str(img["src"]) if img else "",
        )
        if item:
            out.append(item)
    return out


def fetch_ocasionplus(settings: Settings, max_pages: int = 14) -> list[RawListing]:
    # La web devuelve 404 si se pide explicitamente page=1
    base = f"{BASE_URL}/coches-segunda-mano/automaticos?v2&priceTo={settings.exception_max_price_eur}"
    urls = [base] + [f"{base}&page={n}" for n in range(2, max_pages + 1)]
    return crawl(urls, _parse_ocasionplus_html, settings.exception_max_price_eur, stop_when_empty=True)
