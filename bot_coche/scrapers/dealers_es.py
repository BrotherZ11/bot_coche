"""Cadenas de compraventa que publican precio al contado: HR Motor, Crestanevada, Autos Moliere y Canalcar."""

from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup

from ..config import Settings
from ..models import RawListing
from .base import normalize_province, parse_hp, parse_km, parse_year
from .common import build_listing, crawl, to_int


def _is_auto(text: str) -> bool:
    return "autom" in (text or "").lower()


# ---------------------------------------------------------------- HR Motor
HR_BASE = "https://www.hrmotor.com"
HR_PATHS = (
    "malaga", "malaga-centro", "malaga-santa-barbara", "sevilla-centro", "alcala-de-guadaira",
    "utilitario", "compacto", "suv", "murcia", "alcobendas", "rivas-vaciamadrid",
)


def parse_hrmotor(html: str) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")
    out: list[RawListing] = []
    for card in soup.select("div.itemCar"):
        link = card.find("a", href=re.compile(r"^/coche-segunda-mano/"))
        if not link:
            continue
        parts = [p.strip() for p in card.get_text("|", strip=True).split("|") if p.strip()]
        text = "|".join(parts)
        if "Manual" in parts or not any(_is_auto(p) for p in parts):
            continue
        cash_m = re.search(r"Precio contado\|(\d[\d.]*)\s*€", text)
        fin_m = re.search(r"(?:Precio )?[Ff]inanciado\|(\d[\d.]*)\s*€", text)
        km_i = next((i for i, p in enumerate(parts) if re.fullmatch(r"[\d.]+ km", p)), None)
        if km_i is None or km_i < 2:
            continue
        name, version = parts[km_i - 2], parts[km_i - 1]
        make, _, model = name.partition(" ")
        img = card.find("source", attrs={"data-srcset": True})
        prov = parts[parts.index("IVA Deducible") + 1] if "IVA Deducible" in parts[:-1] else ""
        prov = prov or next((p for p in parts[km_i:] if normalize_province(province=p) in _PROVINCE_NAMES), "")
        item = build_listing(
            source="hrmotor",
            external_id=link["href"].rstrip("/").rsplit("/", 1)[-1],
            url=f"{HR_BASE}{link['href']}",
            make=make,
            model=model,
            version=version,
            year=parse_year(parts[km_i + 1]) if km_i + 1 < len(parts) else None,
            km=parse_km(parts[km_i]),
            cash=to_int(cash_m.group(1)) if cash_m else None,
            financed=to_int(fin_m.group(1)) if fin_m else None,
            fuel=parts[km_i + 2] if km_i + 2 < len(parts) else "",
            hp=parse_hp(version),
            province=normalize_province(province=prov),
            seller_type="compraventa",
            seller_name="HR Motor",
            image_url=img["data-srcset"].split(" ")[0] if img else "",
        )
        if item:
            out.append(item)
    return out


_PROVINCE_NAMES = {
    "Málaga", "Cádiz", "Sevilla", "Córdoba", "Granada", "Huelva", "Jaén", "Almería", "Madrid", "Barcelona",
    "Valencia", "Alicante", "Murcia", "Zaragoza", "Vizcaya", "Navarra", "Asturias", "A Coruña", "Castellón",
    "Girona", "Lleida", "Guipúzcoa", "Valladolid", "Baleares", "Toledo",
}


def fetch_hrmotor(settings: Settings) -> list[RawListing]:
    return crawl(
        [f"{HR_BASE}/coches-segunda-mano/{p}/" for p in HR_PATHS], parse_hrmotor, settings.exception_max_price_eur
    )


# ------------------------------------------------------------ Crestanevada
CRESTA_BASE = "https://www.crestanevada.es/coches-segunda-mano"


def parse_crestanevada(html: str) -> list[RawListing]:
    m = re.search(r'id="jsonld-itemlist"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return []
    out: list[RawListing] = []
    for el in json.loads(m.group(1)).get("itemListElement") or []:
        car = el.get("item") or {}
        if not _is_auto(str(car.get("vehicleTransmission"))):
            continue
        offer = car.get("offers") or {}
        region = (((offer.get("availableAtOrFrom") or {}).get("address")) or {}).get("addressRegion") or ""
        make = str((car.get("brand") or {}).get("name") or "")
        model = str(car.get("model") or "")
        name = str(car.get("name") or "")
        url = str(car.get("url") or "")
        item = build_listing(
            source="crestanevada",
            external_id=url.rstrip("/").rsplit("/", 1)[-1],
            url=url,
            make=make,
            model=model,
            version=re.sub(rf"^{re.escape(make)}\s+{re.escape(model)}\s*", "", name, flags=re.I),
            year=parse_year(str(car.get("vehicleModelDate") or "")),
            km=parse_km((car.get("mileageFromOdometer") or {}).get("value")),
            cash=to_int(offer.get("price")),
            fuel=str(car.get("fuelType") or ""),
            hp=parse_hp((re.search(r"-(\d{2,3})-cv-", url) or [None, ""])[1] + " cv"),
            province=normalize_province(province=region),
            seller_type="compraventa",
            seller_name="Crestanevada",
            image_url=str(car.get("image") or ""),
        )
        if item:
            out.append(item)
    return out


def fetch_crestanevada(settings: Settings) -> list[RawListing]:
    urls = [f"{CRESTA_BASE}/{p}" for p in ("malaga", "sevilla", "cadiz", "granada", "cordoba")]
    urls += [f"{CRESTA_BASE}?pagina={n}" for n in range(1, 11)]
    return crawl(urls, parse_crestanevada, settings.exception_max_price_eur)


# ---------------------------------------------------------- Autos Moliere
MOLIERE_BASE = "https://www.autosmoliere.es/coches-ocasion/automatico/"


def parse_moliere(html: str) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")
    out: list[RawListing] = []
    for card in soup.select("a.c-vehicle-widget"):
        parts = [p.strip() for p in card.get_text("|", strip=True).split("|") if p.strip()]
        if "Disponible" not in parts or not any(_is_auto(p) for p in parts):
            continue
        info = parts[parts.index("Disponible") + 1:]
        km_i = next((i for i, p in enumerate(info) if re.fullmatch(r"[\d.]+\s*km", p)), None)
        if km_i is None or km_i < 2:
            continue
        # Tras la cuota "/mes" aparecen: precio al contado y precio financiado
        tail = "|".join(info[info.index("/mes") + 1:] if "/mes" in info else info[km_i + 1:])
        prices = [to_int(p) for p in re.findall(r"(\d{1,3}(?:\.\d{3})+)\|?\s*€", tail)]
        monthly = re.search(r"Desde\|([\d.,]+)\|?€", "|".join(info))
        img = card.find("img")
        item = build_listing(
            source="autosmoliere",
            external_id=str(card.get("data-id") or card["href"]),
            url=card["href"],
            make=info[0],
            model=info[1] if km_i > 1 else "",
            version=info[2] if km_i > 2 else "",
            year=parse_year(info[km_i + 1]) if km_i + 1 < len(info) else None,
            km=parse_km(info[km_i]),
            cash=max(prices) if prices else None,
            financed=min(prices) if len(prices) > 1 else None,
            fuel=info[km_i + 2] if km_i + 2 < len(info) else "",
            finance_offer={"monthly": to_int(monthly.group(1)) if monthly else None},
            city="Málaga",
            province="Málaga",
            seller_type="compraventa",
            seller_name="Autos Molière",
            image_url=str(img.get("src") or "") if img else "",
        )
        if item:
            out.append(item)
    return out


def fetch_moliere(settings: Settings) -> list[RawListing]:
    cap = settings.exception_max_price_eur
    urls = [f"{MOLIERE_BASE}?price-to={cap}"] + [f"{MOLIERE_BASE}?price-to={cap}&q={n}" for n in range(2, 9)]
    return crawl(urls, parse_moliere, cap, delay=0.8, stop_when_empty=True)


# --------------------------------------------------------------- Canalcar
CANALCAR_BASE = "https://www.canalcar.es"


def parse_canalcar(html: str) -> list[RawListing]:
    soup = BeautifulSoup(html, "lxml")
    out: list[RawListing] = []
    for card in soup.select("[data-car-uid]"):
        link = card.select_one("h3 a[href]")
        price = card.select_one("[data-precio]")
        specs = [li.get_text(" ", strip=True) for li in card.select("ul.vehicle__specs li")]
        if not link or not price or not any(_is_auto(s) for s in specs):
            continue
        badge = card.select_one(".reservable")
        if badge:
            badge.extract()
        name = card.select_one(".vehicle__model").get_text(" ", strip=True)
        version = card.select_one(".vehicle__version")
        make, _, model = name.partition(" ")
        quota = card.select_one(".vehicle__quota")
        img = card.select_one("img.vehicle-photo")
        item = build_listing(
            source="canalcar",
            external_id=str(card["data-car-uid"]),
            url=f"{CANALCAR_BASE}{link['href']}",
            make=make,
            model=model,
            version=version.get_text(" ", strip=True) if version else "",
            year=parse_year(specs[0]) if specs else None,
            km=parse_km(specs[1]) if len(specs) > 1 else None,
            cash=to_int(price["data-precio"]),
            fuel=specs[2] if len(specs) > 2 else "",
            finance_offer={"monthly": to_int((quota.get_text(" ", strip=True).split("€")[0])) if quota else None},
            city="Madrid",
            province="Madrid",
            seller_type="compraventa",
            seller_name="Canalcar",
            image_url=str(img.get("src") or "") if img else "",
        )
        if item:
            # El listado no aclara si es al contado: la ficha lo confirma en la revision
            item.price_cash = None
            out.append(item)
    return out


def fetch_canalcar(settings: Settings) -> list[RawListing]:
    base = f"{CANALCAR_BASE}/coches-ocasion/automaticos-segunda-mano-madrid"
    return crawl([base] + [f"{base}?page={n}" for n in range(2, 6)], parse_canalcar, settings.exception_max_price_eur)
