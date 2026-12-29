"""Clicars: lee precio al contado y financiado de los atributos de cada tarjeta."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from ..config import Settings
from ..models import RawListing
from .base import parse_km, parse_year
from .common import build_listing, crawl, to_int

BASE_URL = "https://www.clicars.com/coches-segunda-mano-ocasion/automatico"


def _parse_clicars_html(html: str) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")
    out: list[RawListing] = []
    for art in soup.select("article[data-vehicle-web-id]"):
        link = art.find("a", href=re.compile(r"/comprar-"))
        tag = art.select_one("[data-price-web]")
        info = art.select_one("h2 .info")
        if not (link and tag and info):
            continue
        meta = info.get_text(" ", strip=True)
        if "autom" not in meta.lower():
            continue
        name = art.select_one("h2 strong").get_text(" ", strip=True)
        version = art.select_one("h2 .version")
        fuel = art.select_one(".fuelName")
        make, _, model = name.partition(" ")
        img = next((i for i in art.find_all("img") if "clicars-storage" in str(i.get("data-src") or i.get("src"))), None)
        # "price-web-offer" es el contado con rebaja; "price-financing" exige financiar
        item = build_listing(
            source="clicars",
            external_id=str(art["data-vehicle-web-id"]),
            url=link["href"],
            make=make,
            model=model,
            version=version.get_text(" ", strip=True) if version else "",
            year=parse_year(meta),
            km=parse_km((re.search(r"([\d.]+)\s*km", meta) or [None, None])[1]),
            cash=to_int(tag.get("data-price-web-offer")) or to_int(tag.get("data-price-web")),
            financed=to_int(tag.get("data-price-financing")),
            fuel=fuel.get_text(" ", strip=True) if fuel else "",
            hp=to_int((re.search(r"(\d{2,3})\s*CV", meta) or [None, None])[1]),
            finance_offer={"monthly": to_int(tag.get("data-price-quota"))},
            city="Entrega nacional",
            province="Nacional",
            seller_type="compraventa",
            seller_name="Clicars",
            image_url=str(img.get("data-src") or img.get("src")) if img else "",
        )
        if item:
            out.append(item)
    return out


def fetch_clicars(settings: Settings, max_pages: int = 12) -> list[RawListing]:
    urls = [f"{BASE_URL}?order=price.asc&page={n}" for n in range(1, max_pages + 1)]
    return crawl(urls, _parse_clicars_html, settings.exception_max_price_eur, stop_when_empty=True)
