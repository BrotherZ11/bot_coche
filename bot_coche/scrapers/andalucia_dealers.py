"""Scraper modular para concesionarios locales de Andalucia (Malaga Ocasion, Carsol Ronda, Autos Moliere)."""

from __future__ import annotations

import hashlib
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
    extract_cash_and_financed_prices,
    infer_dgt_label,
    is_explicitly_automatic_text,
    normalize_fuel,
    normalize_province,
    parse_hp,
    parse_km,
    parse_price,
    parse_price_strict_eur,
    parse_year,
    strip_accents,
)


def _fetch_malaga_ocasion(client: httpx.Client, settings: Settings) -> list[RawListing]:
    results: list[RawListing] = []
    base = "https://malagaocasion.com"
    for page in range(1, 4):
        url = f"{base}/coches-segunda-mano-malaga" if page == 1 else f"{base}/coches-segunda-mano-malaga?page={page}"
        resp = client.get(url)
        if resp.status_code != 200:
            break
        soup = BeautifulSoup(resp.text, "lxml")
        cards_found = 0
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/vehiculo/" not in href:
                continue
            txt = re.sub(r"\s+", " ", a.get_text(" | ", strip=True))
            if "€" not in txt:
                continue
            cards_found += 1
            full_url = href if href.startswith("http") else f"{base}{href}"
            if not is_explicitly_automatic_text(f"{full_url} {txt}"):
                continue
            cash, fin, eff, fin_only = extract_cash_and_financed_prices(txt, None)
            if not eff:
                eff = parse_price_strict_eur(txt)
                cash = eff
            if not eff or eff < 2500 or eff > settings.exception_max_price_eur:
                continue

            km_m = re.search(r"(\d{1,3}(?:\.\d{3})+|\d+)\s*km", txt, re.I)
            km = parse_km(km_m.group(1)) if km_m else None
            year = parse_year(txt)
            hp = parse_hp(txt)
            fuel = normalize_fuel("", txt)
            dgt = infer_dgt_label(fuel, year)
            title = re.sub(r"\s*\|.*$", "", txt).strip()
            parts = [p.strip() for p in txt.split("|") if p.strip() and "€" not in p and "km" not in p.lower()]
            if len(parts) >= 2:
                title = " ".join(parts[:3])

            img_el = a.find("img")
            img_url = str(img_el.get("data-src") or img_el.get("src") or "") if img_el else ""
            has_cam, has_scr, has_sen, tags = detect_equipment(txt)
            ext_id = hashlib.sha1(full_url.encode("utf-8")).hexdigest()[:16]
            tparts = title.split()
            results.append(
                RawListing(
                    source="andalucia_dealers",
                    external_id=f"mo_{ext_id}",
                    url=full_url,
                    title=title[:120],
                    make=tparts[0] if tparts else "",
                    model=tparts[1] if len(tparts) > 1 else "",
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
                    city="Málaga",
                    province="Málaga",
                    region="Andalucía",
                    seller_type="concesionario",
                    seller_name="Málaga Ocasión",
                    image_url=img_url,
                    description=txt[:500],
                    has_camera=has_cam,
                    has_screen=has_scr,
                    has_sensors=has_sen,
                    equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
                    equipment_tags=tags,
                )
            )
        if cards_found == 0:
            break
        time.sleep(0.25)
    return results


def _fetch_carsol_ronda(client: httpx.Client, settings: Settings) -> list[RawListing]:
    results: list[RawListing] = []
    base = "https://www.carsol.com"
    resp = client.get(f"{base}/vehiculos")
    if resp.status_code != 200:
        return results
    soup = BeautifulSoup(resp.text, "lxml")

    candidate_links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/vehiculo/" not in href:
            continue
        full_url = href if href.startswith("http") else f"{base}{href}"
        if full_url not in candidate_links:
            candidate_links.append(full_url)

    for full_url in candidate_links[:18]:
        low_u = strip_accents(full_url).lower()
        if not any(k in low_u for k in ("hybrid", "hibrid", "dct", "dsg", "auto", "electric", "ev", "cvt", "eat")):
            continue
        try:
            r = client.get(full_url)
            if r.status_code != 200:
                continue
            dsoup = BeautifulSoup(r.text, "lxml")
            h1 = dsoup.find("h1")
            title = h1.get_text(" ", strip=True) if h1 else ""
            for tag in dsoup(["script", "style", "noscript", "header", "footer", "nav"]):
                tag.decompose()
            txt = re.sub(r"\s+", " ", dsoup.get_text(" ", strip=True))
            if not is_explicitly_automatic_text(f"{title} {txt}"):
                continue
            cash, fin, eff, fin_only = extract_cash_and_financed_prices(txt, parse_price_strict_eur(txt))
            if not eff or eff < 2500 or eff > settings.exception_max_price_eur:
                continue
            km_m = re.search(r"(\d{1,3}(?:\.\d{3})+|\d+)\s*km", txt, re.I)
            km = parse_km(km_m.group(1)) if km_m else None
            year = parse_year(txt)
            hp = parse_hp(f"{title} {txt[:2000]}")
            fuel = normalize_fuel("", f"{title} {txt[:1200]}")
            og_img = dsoup.find("meta", property="og:image")
            img_url = str(og_img["content"]) if (og_img and og_img.get("content")) else ""
            has_cam, has_scr, has_sen, tags = detect_equipment(txt)
            ext_id = hashlib.sha1(full_url.encode("utf-8")).hexdigest()[:16]
            tparts = title.split()
            results.append(
                RawListing(
                    source="andalucia_dealers",
                    external_id=f"carsol_{ext_id}",
                    url=full_url,
                    title=title or full_url.rsplit("/", 1)[-1].replace("-", " ").title(),
                    make=tparts[0] if tparts else "",
                    model=tparts[1] if len(tparts) > 1 else "",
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
                    dgt_label=infer_dgt_label(fuel, year),
                    city="Ronda / Málaga",
                    province=normalize_province(city="Ronda", province="Málaga"),
                    region="Andalucía",
                    seller_type="concesionario",
                    seller_name="Carsol Ocasión (Ronda / Málaga)",
                    image_url=img_url,
                    description=txt[:800],
                    has_camera=has_cam,
                    has_screen=has_scr,
                    has_sensors=has_sen,
                    equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
                    equipment_tags=tags,
                )
            )
            time.sleep(0.2)
        except Exception:
            continue
    return results


def _fetch_autos_moliere(client: httpx.Client, settings: Settings) -> list[RawListing]:
    results: list[RawListing] = []
    resp = client.get(f"https://www.autosmoliere.es/coches-ocasion/?price-to={settings.exception_max_price_eur}&kms-to=130")
    if resp.status_code != 200:
        return results
    soup = BeautifulSoup(resp.text, "lxml")
    for s in soup.find_all("script", type="application/ld+json"):
        if not s.string:
            continue
        try:
            obj = json.loads(s.string)
            items = obj if isinstance(obj, list) else [obj]
            for it in items:
                if it.get("@type") not in ("Car", "Product", "Vehicle"):
                    continue
                url = str(it.get("url") or "")
                title = str(it.get("name") or "")
                offers = it.get("offers") or {}
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                price = parse_price(offers.get("price"))
                if not url or not title or not price or price > settings.exception_max_price_eur:
                    continue
                if "manual" in title.lower() and "auto" not in title.lower():
                    continue
                ext_id = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
                results.append(
                    RawListing(
                        source="andalucia_dealers",
                        external_id=f"moliere_{ext_id}",
                        url=url,
                        title=title,
                        year=parse_year(it.get("vehicleModelDate") or title),
                        price_listed=price,
                        price_cash=price,
                        effective_price=price,
                        transmission="Automático",
                        fuel=normalize_fuel(str(it.get("fuelType") or ""), title),
                        city="Málaga / Antequera",
                        province="Málaga",
                        region="Andalucía",
                        seller_type="concesionario",
                        seller_name="Autos Molière",
                        image_url=str(it.get("image") or ""),
                    )
                )
        except Exception:
            continue
    return results


def fetch_andalucia_dealers(settings: Settings) -> list[RawListing]:
    all_items: dict[str, RawListing] = {}
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=12.0, follow_redirects=True) as client:
        for fn in (_fetch_malaga_ocasion, _fetch_carsol_ronda, _fetch_autos_moliere):
            try:
                for item in fn(client, settings):
                    all_items[item.external_id] = item
            except Exception:
                continue
    return list(all_items.values())
