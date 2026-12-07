"""Seguimiento de anuncios concretos guardados por el usuario (data/watchlist.json)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
import httpx
from bs4 import BeautifulSoup

from ..config import BASE_DIR, Settings
from ..models import RawListing
from .base import (
    DEFAULT_HEADERS,
    detect_equipment,
    extract_cash_and_financed_prices,
    infer_dgt_label,
    normalize_fuel,
    normalize_province,
    parse_hp,
    parse_km,
    parse_price,
    parse_year,
)

DEFAULT_WATCHLIST_PATH = BASE_DIR / "data" / "watchlist.json"


def load_watchlist_urls(path: Path | None = None) -> list[str]:
    target = path or DEFAULT_WATCHLIST_PATH
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(u).strip() for u in data if str(u).strip().startswith("http")]
    except Exception:
        pass
    return []


def add_watchlist_url(url: str, path: Path | None = None) -> list[str]:
    target = path or DEFAULT_WATCHLIST_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    urls = load_watchlist_urls(target)
    clean = url.strip()
    if clean and clean not in urls:
        urls.append(clean)
        target.write_text(json.dumps(urls, indent=2, ensure_ascii=False), encoding="utf-8")
    return urls


def parse_single_listing_html(url: str, html: str) -> RawListing | None:
    soup = BeautifulSoup(html, "lxml")

    # Intentar extraer metadatos JSON-LD si existen
    ld_price = None
    ld_img = ""
    ld_year = None
    ld_km = None
    for s in soup.find_all("script", type="application/ld+json"):
        if not s.string:
            continue
        try:
            obj = json.loads(s.string)
            items = obj if isinstance(obj, list) else [obj]
            for it in items:
                if isinstance(it, dict) and it.get("@type") in ("Car", "Product", "Vehicle"):
                    ld_img = ld_img or str(it.get("image") or "")
                    ld_year = ld_year or parse_year(it.get("vehicleModelDate"))
                    mo = it.get("mileageFromOdometer") or {}
                    ld_km = ld_km or parse_km(mo.get("value") if isinstance(mo, dict) else mo)
                    off = it.get("offers") or {}
                    if isinstance(off, list):
                        off = off[0] if off else {}
                    ld_price = ld_price or parse_price(off.get("price") if isinstance(off, dict) else None)
        except Exception:
            continue

    h1 = soup.find("h1")
    og_title = soup.find("meta", property="og:title")
    title = (
        h1.get_text(" ", strip=True)
        if h1 and h1.get_text(strip=True)
        else (str(og_title["content"]).strip() if og_title and og_title.get("content") else "")
    )
    if not title:
        title_tag = soup.find("title")
        title = title_tag.get_text(" ", strip=True) if title_tag else url

    og_img = soup.find("meta", property="og:image")
    img_url = ld_img or (str(og_img["content"]).strip() if og_img and og_img.get("content") else "")

    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))

    listed_price = ld_price or parse_price(text)
    cash, fin, eff, fin_only = extract_cash_and_financed_prices(text, listed_price)
    if not eff:
        return None

    km_m = re.search(r"(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*kms?", text, re.I)
    km = ld_km if ld_km is not None else (parse_km(km_m.group(1)) if km_m else None)
    year = ld_year or parse_year(text)
    hp = parse_hp(title) or parse_hp(text[:3000])
    fuel = normalize_fuel("", f"{title} {text[:1500]}")
    dgt = infer_dgt_label(fuel, year)
    has_cam, has_scr, has_sen, tags = detect_equipment(text)

    trans = "Automático"
    if "cambio manual" in text.lower() and "autom" not in text.lower():
        trans = "Manual"

    domain = re.sub(r"^https?://(?:www\.)?([^/]+).*$", r"\1", url)
    province = normalize_province(city=text[:2000], province=text[:2000])
    ext_id = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    parts = title.split()

    return RawListing(
        source="watchlist",
        external_id=ext_id,
        url=url,
        title=title[:150],
        make=parts[0] if parts else "",
        model=parts[1] if len(parts) > 1 else "",
        year=year,
        km=km,
        price_listed=listed_price,
        price_cash=cash,
        price_financed=fin,
        effective_price=eff,
        price_is_financed_only=fin_only,
        transmission=trans,
        fuel=fuel,
        power_hp=hp,
        dgt_label=dgt,
        province=province,
        seller_type="concesionario",
        seller_name=domain,
        image_url=img_url,
        description=text[:1500],
        has_camera=has_cam,
        has_screen=has_scr,
        has_sensors=has_sen,
        equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
        equipment_tags=tags,
        raw_data={"url": url},
    )


def fetch_single_url(url: str) -> RawListing | None:
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=12.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return parse_single_listing_html(str(resp.url), resp.text)


def fetch_watchlist(_: Settings, path: Path | None = None) -> list[RawListing]:
    urls = load_watchlist_urls(path)
    results: list[RawListing] = []
    if not urls:
        return results
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=12.0, follow_redirects=True) as client:
        for url in urls:
            try:
                resp = client.get(url)
                if resp.status_code != 200:
                    continue
                item = parse_single_listing_html(str(resp.url), resp.text)
                if item:
                    results.append(item)
            except Exception:
                continue
    return results
