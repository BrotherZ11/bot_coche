"""Seguimiento, analisis y valoracion de anuncios subidos manualmente por el usuario (data/watchlist.json)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable
import httpx
from bs4 import BeautifulSoup

from ..config import BASE_DIR, Settings
from ..models import RawListing
from ..scoring import (
    NON_PENINSULA_SUBSTRINGS,
    _is_damaged,
    _is_microcar_or_hook,
    check_mechanical_reliability,
    score_listing,
)
from .base import (
    DEFAULT_HEADERS,
    detect_equipment,
    extract_cash_and_financed_prices,
    has_salvage_or_damage_text,
    infer_dgt_label,
    infer_seller_type,
    is_fewer_than_5_seats,
    is_long_range_ev,
    is_manual_car,
    normalize_fuel,
    normalize_province,
    parse_hp,
    parse_km,
    parse_price,
    parse_price_strict_eur,
    parse_year,
    strip_accents,
)

if TYPE_CHECKING:
    from ..database import Database

DEFAULT_WATCHLIST_PATH = BASE_DIR / "data" / "watchlist.json"


def _clean_overrides(overrides: dict[str, Any] | None) -> dict[str, Any]:
    if not overrides or not isinstance(overrides, dict):
        return {}
    out: dict[str, Any] = {}
    for k in ("title", "make", "model", "province", "fuel"):
        v = str(overrides.get(k) or "").strip()
        if v:
            out[k] = v
    for k in ("price_cash", "price_financed", "price_listed", "km", "year", "power_hp"):
        raw_v = overrides.get(k)
        if raw_v is not None and str(raw_v).strip() != "":
            try:
                num = int(re.sub(r"[^\d]", "", str(raw_v)))
                if num > 0 or (k == "km" and num >= 0):
                    out[k] = num
            except ValueError:
                pass
    for k in ("has_camera", "has_screen"):
        if overrides.get(k) in (True, "true", "1", 1, "si", "sí"):
            out[k] = True
    return out


def load_watchlist_entries(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or DEFAULT_WATCHLIST_PATH
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        entries: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in data:
            if isinstance(item, str):
                u = item.strip()
                ov: dict[str, Any] = {}
            elif isinstance(item, dict):
                u = str(item.get("url") or "").strip()
                ov = _clean_overrides(item.get("overrides"))
            else:
                continue
            if u.startswith("http") and u not in seen:
                seen.add(u)
                entries.append({"url": u, "overrides": ov})
        return entries
    except Exception:
        return []


def load_watchlist_urls(path: Path | None = None) -> list[str]:
    return [e["url"] for e in load_watchlist_entries(path)]


def add_watchlist_url(
    url: str,
    path: Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> list[str]:
    target = path or DEFAULT_WATCHLIST_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    entries = load_watchlist_entries(target)
    clean = url.strip()
    clean_ov = _clean_overrides(overrides)
    if clean:
        updated = False
        for e in entries:
            if e["url"] == clean:
                if clean_ov:
                    e["overrides"] = {**e.get("overrides", {}), **clean_ov}
                updated = True
                break
        if not updated:
            entries.append({"url": clean, "overrides": clean_ov})
        serializable: list[Any] = [
            {"url": e["url"], "overrides": e["overrides"]} if e.get("overrides") else e["url"]
            for e in entries
        ]
        target.write_text(json.dumps(serializable, indent=2, ensure_ascii=False), encoding="utf-8")
    return [e["url"] for e in entries]


def _extract_autoscout_detail(url: str, soup: BeautifulSoup, page_text: str) -> RawListing | None:
    nd_tag = soup.find("script", id="__NEXT_DATA__")
    if not nd_tag or not nd_tag.string:
        return None
    try:
        nd = json.loads(nd_tag.string)
    except Exception:
        return None

    pp = nd.get("props", {}).get("pageProps", {})
    ld = pp.get("listingDetails") or pp.get("classified") or {}
    if not isinstance(ld, dict) or not ld:
        return None

    veh = ld.get("vehicle") or {}
    make = str(veh.get("make") or ld.get("make") or "").strip()
    model = str(veh.get("model") or ld.get("model") or "").strip()
    version = str(veh.get("modelVersionInput") or veh.get("variant") or "").strip()
    title = f"{make} {model} {version}".strip()
    if not title:
        return None

    trans = str(veh.get("transmissionType") or veh.get("gearbox") or "Automático")
    km = parse_km(veh.get("mileageInKm"))
    year = parse_year(veh.get("firstRegistrationDate") or veh.get("firstRegistrationYear"))
    hp = parse_hp(veh.get("rawPowerInHp") or veh.get("powerInHp"))
    if not hp and veh.get("rawPowerInKw"):
        hp = int(round(float(veh["rawPowerInKw"]) * 1.3596))
    fuel_raw = str(veh.get("fuelCategory") or veh.get("fuelType") or "")

    prices = ld.get("prices") or {}
    public_p = prices.get("public") or {}
    listed_price = parse_price(public_p.get("priceRaw") or public_p.get("price") or ld.get("price"))
    cash, fin, eff, fin_only = extract_cash_and_financed_prices(page_text, listed_price)
    if cash and listed_price and cash > listed_price + 150 and not fin:
        fin = listed_price

    loc = ld.get("location") or {}
    city = str(loc.get("city") or "").strip().title()
    zip_code = str(loc.get("zip") or "").strip()
    province = normalize_province(city=city, province=str(loc.get("region") or ""), zip_code=zip_code)

    seller = ld.get("seller") or {}
    seller_name = str(seller.get("companyName") or seller.get("contactName") or "").strip()
    seller_type = infer_seller_type(str(seller.get("type") or ""), seller_name, page_text[:1000])

    imgs = ld.get("images") or []
    img_url = str(imgs[0].get("url") if isinstance(imgs[0], dict) else imgs[0]) if imgs else ""

    seats = veh.get("numberOfSeats")
    desc_prefix = ""
    try:
        if seats is not None and int(seats) < 5:
            desc_prefix = "[4 PLAZAS] "
    except (TypeError, ValueError):
        pass

    fuel = normalize_fuel(fuel_raw, f"{title} {page_text[:1500]}")
    dgt_m = re.search(r"etiqueta\s+(?:medioambiental\s+|dgt\s+)?[:\-]?\s*(0|cero|eco|c|b)\b", page_text[:6000], re.I)
    dgt = infer_dgt_label(fuel, year, explicit_label=dgt_m.group(1) if dgt_m else "")
    has_cam, has_scr, has_sen, tags = detect_equipment(f"{title} {page_text}")
    ext_id = str(ld.get("id") or hashlib.sha1(url.encode("utf-8")).hexdigest()[:16])

    return RawListing(
        source="watchlist",
        external_id=ext_id,
        url=url,
        title=title[:150],
        make=make,
        model=model,
        version=version,
        year=year,
        km=km,
        price_listed=listed_price or eff,
        price_cash=cash,
        price_financed=fin,
        effective_price=eff or listed_price,
        price_is_financed_only=fin_only,
        transmission=trans or "Automático",
        fuel=fuel,
        power_hp=hp,
        dgt_label=dgt,
        city=city,
        province=province,
        seller_type=seller_type,
        seller_name=seller_name or "autoscout24.es",
        image_url=img_url,
        description=f"{desc_prefix}{page_text[:1400]}".strip(),
        has_camera=has_cam,
        has_screen=has_scr,
        has_sensors=has_sen,
        equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
        equipment_tags=tags,
        raw_data={"url": url, "from": "autoscout24_detail"},
    )


def parse_single_listing_html(url: str, html: str) -> RawListing | None:
    soup = BeautifulSoup(html, "lxml")

    ld_price = None
    ld_img = ""
    ld_year = None
    ld_km = None
    ld_name = ""
    for s in soup.find_all("script", type="application/ld+json"):
        if not s.string:
            continue
        try:
            obj = json.loads(s.string)
            items = obj if isinstance(obj, list) else [obj]
            for it in items:
                if isinstance(it, dict) and it.get("@type") in ("Car", "Product", "Vehicle"):
                    ld_name = ld_name or str(it.get("name") or "").strip()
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
    title_tag = soup.find("title")
    raw_doc_title = title_tag.get_text(" ", strip=True) if title_tag else ""
    title = (
        h1.get_text(" ", strip=True)
        if h1 and h1.get_text(strip=True)
        else (str(og_title["content"]).strip() if og_title and og_title.get("content") else "")
    )
    if ld_name and (not title or (len(ld_name) > len(title) and len(ld_name) <= 130)):
        title = ld_name
    if not title:
        title = raw_doc_title or url

    og_img = soup.find("meta", property="og:image")
    img_url = ld_img or (str(og_img["content"]).strip() if og_img and og_img.get("content") else "")

    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))

    if "autoscout24." in url.lower():
        # Re-parse __NEXT_DATA__ sobre el HTML original si existe
        as24 = _extract_autoscout_detail(url, BeautifulSoup(html, "lxml"), text)
        if as24 is not None:
            return as24

    listed_price = ld_price or parse_price_strict_eur(text) or parse_price(text)
    cash, fin, eff, fin_only = extract_cash_and_financed_prices(text, listed_price)
    if not eff:
        return None
    if cash and listed_price and cash > listed_price + 150 and not fin:
        fin = listed_price

    km_m = re.search(r"(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*kms?", text, re.I)
    km = ld_km if ld_km is not None else (parse_km(km_m.group(1)) if km_m else None)
    year = ld_year or parse_year(text)
    hp = parse_hp(title) or parse_hp(text[:3000])
    fuel = normalize_fuel("", f"{title} {text[:1500]}")
    dgt_m = re.search(r"etiqueta\s+(?:medioambiental\s+|dgt\s+)?[:\-]?\s*(0|cero|eco|c|b)\b", text[:6000], re.I)
    dgt = infer_dgt_label(fuel, year, explicit_label=dgt_m.group(1) if dgt_m else "")
    has_cam, has_scr, has_sen, tags = detect_equipment(text)

    trans = "Automático"
    if re.search(
        r"(?:transmisi[oó]n|cambio|caja(?:\s+de\s+cambios)?)\s*[:\-|]?\s*manual\b|\bmanual\s+(?:gasolina|di[eé]sel|h[ií]brido|glp)\b",
        text[:5000],
        re.I,
    ) and not re.search(r"(?:transmisi[oó]n|cambio)\s*[:\-|]?\s*autom[aá]tic", text[:5000], re.I):
        trans = "Manual"

    prefixes: list[str] = []
    if has_salvage_or_damage_text(text[:7000]):
        prefixes.append("[AVERIADO/SINIESTRO]")
    if re.search(r"(?:plazas\s*[:\-]?\s*[234]\b|\b[234]\s*plazas\b)", text[:6000], re.I) and not re.search(
        r"(?:plazas\s*[:\-]?\s*5\b|\b5\s*plazas\b)", text[:6000], re.I
    ):
        prefixes.append("[4 PLAZAS]")

    domain = re.sub(r"^https?://(?:www\.)?([^/]+).*$", r"\1", url)
    loc_hint = raw_doc_title or text[:2000]
    m_en = re.search(r"\ben\s+([A-ZÁÉÍÓÚÜÑ][a-záéíóúüñA-ZÁÉÍÓÚÜÑ\s]{2,25}?)(?:\s*[|\-]|$)", raw_doc_title)
    if m_en:
        loc_hint = m_en.group(1).strip()
    province = normalize_province(city=loc_hint, province=loc_hint)
    if not province and loc_hint != text[:2000]:
        province = normalize_province(city=text[:2000], province=text[:2000])
    if not province and "clicars." in url.lower():
        province = "Nacional"
    ext_id = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    parts = title.split()
    desc_body = (" ".join(prefixes) + " " + text[:1400]).strip() if prefixes else text[:1500]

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
        seller_type=infer_seller_type("dealer", domain, text[:1200]),
        seller_name=domain,
        image_url=img_url,
        description=desc_body,
        has_camera=has_cam,
        has_screen=has_scr,
        has_sensors=has_sen,
        equipment_status="confirmado" if (has_cam or has_scr or has_sen) else "sin_confirmar",
        equipment_tags=tags,
        raw_data={"url": url},
    )


def apply_manual_overrides(
    raw: RawListing | None,
    url: str,
    overrides: dict[str, Any] | None,
) -> RawListing | None:
    ov = _clean_overrides(overrides)
    if not ov:
        return raw

    if raw is None:
        title = ov.get("title") or ""
        price_cash = ov.get("price_cash") or ov.get("price_listed")
        if not title or not price_cash:
            return None
        parts = title.split()
        domain = re.sub(r"^https?://(?:www\.)?([^/]+).*$", r"\1", url)
        raw = RawListing(
            source="watchlist",
            external_id=hashlib.sha1(url.encode("utf-8")).hexdigest()[:16],
            url=url,
            title=title[:150],
            make=ov.get("make") or (parts[0] if parts else ""),
            model=ov.get("model") or (parts[1] if len(parts) > 1 else ""),
            price_listed=price_cash,
            price_cash=price_cash,
            effective_price=price_cash,
            seller_name=domain,
        )

    if ov.get("title"):
        raw.title = ov["title"][:150]
        parts = raw.title.split()
        raw.make = ov.get("make") or raw.make or (parts[0] if parts else "")
        raw.model = ov.get("model") or raw.model or (parts[1] if len(parts) > 1 else "")
    if ov.get("make"):
        raw.make = ov["make"]
    if ov.get("model"):
        raw.model = ov["model"]
    if ov.get("price_cash"):
        raw.price_cash = ov["price_cash"]
        raw.effective_price = ov["price_cash"]
        raw.price_listed = raw.price_listed or ov["price_cash"]
        raw.price_is_financed_only = False
    if ov.get("price_financed"):
        raw.price_financed = ov["price_financed"]
    if ov.get("km") is not None:
        raw.km = ov["km"]
    if ov.get("year"):
        raw.year = ov["year"]
    if ov.get("power_hp"):
        raw.power_hp = ov["power_hp"]
    if ov.get("province"):
        raw.province = normalize_province(province=ov["province"], city=ov["province"])
    if ov.get("fuel"):
        raw.fuel = normalize_fuel(ov["fuel"], raw.title)
    if not raw.dgt_label or ov.get("fuel") or ov.get("year"):
        raw.dgt_label = infer_dgt_label(raw.fuel, raw.year, raw.dgt_label)
    if ov.get("has_camera"):
        raw.has_camera = True
        if "Cámara" not in raw.equipment_tags:
            raw.equipment_tags.append("Cámara")
    if ov.get("has_screen"):
        raw.has_screen = True
        if "Pantalla" not in raw.equipment_tags:
            raw.equipment_tags.append("Pantalla")
    if raw.has_camera or raw.has_screen or raw.has_sensors:
        raw.equipment_status = "confirmado"
    return raw


def diagnose_rejection_reason(raw: RawListing, settings: Settings) -> str:
    eff = raw.effective_price or raw.price_cash or raw.price_listed or raw.price_financed
    if eff is None:
        return "No se encontró el precio del anuncio (añade el precio al contado en 'Datos manuales')."
    if eff > settings.exception_max_price_eur:
        return (
            f"El precio al contado ({eff:,} €) supera el límite máximo permitido ({settings.exception_max_price_eur:,} €)."
        ).replace(",", ".")
    if raw.price_is_financed_only:
        est = int(round(eff * 1.12))
        if est > settings.max_price_eur:
            return (
                f"Solo indica precio financiado ({eff:,} €): el contado estimado (~{est:,} €) supera los {settings.max_price_eur:,} €."
            ).replace(",", ".")
    if is_manual_car(raw.title, raw.version, raw.transmission, raw.description):
        return "El anuncio parece tener cambio manual (el ranking solo admite automáticos)."
    if _is_damaged(raw):
        return "El anuncio menciona avería, siniestro o venta exclusiva para profesionales."
    rel_reject = check_mechanical_reliability(raw)
    if rel_reject:
        return rel_reject
    if is_fewer_than_5_seats(raw.title, raw.make, raw.model, raw.description):
        return "Vehículo de menos de 5 plazas (el ranking solo admite coches de 5 plazas)."
    if strip_accents(raw.fuel or "").lower() == "electrico" and not is_long_range_ev(
        raw.title, raw.make, raw.model, raw.description
    ):
        return "100% eléctrico de autonomía corta/media (descartado por no disponer de garaje en Málaga)."
    if raw.km is not None and raw.km > settings.exception_max_km:
        return (
            f"El kilometraje ({raw.km:,} km) supera el máximo de {settings.exception_max_km:,} km."
        ).replace(",", ".")
    if raw.year is not None and raw.year < settings.min_year:
        return f"El año del vehículo ({raw.year}) es anterior al mínimo configurado ({settings.min_year})."
    loc_norm = strip_accents(f"{raw.province} {raw.city}").lower()
    if any(sub in loc_norm for sub in NON_PENINSULA_SUBSTRINGS):
        return "Ubicación fuera de la Península (Canarias, Ceuta o Melilla: coste extra de IVA/DUA/transporte)."
    if _is_microcar_or_hook(raw, eff):
        return "Descartado como precio gancho/cuota irreal o microcoche."
    return "No cumple alguno de los filtros obligatorios del buscador."


def mark_reviewed(raw: RawListing) -> None:
    """La ficha de un enlace pegado por el usuario ya se ha leido entera."""
    from ..detail_enricher import _snapshot
    from ..finance import extract_finance_offer

    raw.finance_offer = {**extract_finance_offer(raw.description), **raw.finance_offer}
    raw.review = _snapshot(raw, raw.price_listed or raw.effective_price, f"{raw.title} {raw.description}", "ficha")


def fetch_single_url(url: str) -> RawListing | None:
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=14.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return parse_single_listing_html(str(resp.url), resp.text)


def analyze_and_save_url(
    url: str,
    settings: Settings,
    db: "Database",
    overrides: dict[str, Any] | None = None,
    save_to_watchlist: bool = True,
    fetcher: Callable[[str], RawListing | None] | None = None,
) -> dict[str, Any]:
    clean_url = (url or "").strip()
    if not clean_url.startswith("http"):
        return {
            "saved": False,
            "analyzed": False,
            "accepted": False,
            "error": "URL inválida (debe empezar por http:// o https://).",
            "rejection_reason": "URL inválida.",
        }

    if save_to_watchlist:
        add_watchlist_url(clean_url, overrides=overrides)

    fetch_err = ""
    raw: RawListing | None = None
    fn = fetcher or fetch_single_url
    try:
        raw = fn(clean_url)
    except Exception as exc:
        fetch_err = f"{type(exc).__name__}: {exc}"

    raw = apply_manual_overrides(raw, clean_url, overrides)
    if raw is None:
        reason = (
            f"No se pudo leer la web automáticamente ({fetch_err}). Pulsa 'Datos manuales' e indica al menos Título y Precio contado."
            if fetch_err
            else "No se pudo extraer título o precio al contado de esa web. Pulsa 'Datos manuales' para completarlos."
        )
        return {
            "saved": save_to_watchlist,
            "analyzed": False,
            "accepted": False,
            "error": reason,
            "rejection_reason": reason,
        }

    scored = score_listing(raw, settings)
    if scored is None:
        reason = diagnose_rejection_reason(raw, settings)
        return {
            "saved": save_to_watchlist,
            "analyzed": True,
            "accepted": False,
            "rejection_reason": reason,
            "error": reason,
            "extracted": {
                "title": raw.title,
                "effective_price": raw.effective_price or raw.price_cash or raw.price_listed,
                "km": raw.km,
                "year": raw.year,
                "fuel": raw.fuel,
                "province": raw.province,
                "url": raw.url,
            },
        }

    mark_reviewed(raw)
    lid, is_new, _ = db.upsert_listing(scored)
    db.save_reviews([raw])
    if raw.finance_offer:
        db.set_finance_offers({lid: raw.finance_offer})
    db.analyze_all()
    row = db.get_listing_by_id(lid)
    ranking_rows = db.get_best(limit=2000, verified_only=False)
    rank_pos = next((idx for idx, r in enumerate(ranking_rows, 1) if int(r["id"]) == lid), None)
    return {
        "saved": save_to_watchlist,
        "analyzed": True,
        "accepted": True,
        "is_new": is_new,
        "rank_pos": rank_pos,
        "total_ranking": len(ranking_rows),
        "item": row,
    }


def fetch_watchlist(_: Settings, path: Path | None = None) -> list[RawListing]:
    entries = load_watchlist_entries(path)
    results: list[RawListing] = []
    if not entries:
        return results
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=14.0, follow_redirects=True) as client:
        for entry in entries:
            url = entry["url"]
            ov = entry.get("overrides") or {}
            raw: RawListing | None = None
            try:
                resp = client.get(url)
                if resp.status_code == 200:
                    raw = parse_single_listing_html(str(resp.url), resp.text)
            except Exception:
                raw = None
            merged = apply_manual_overrides(raw, url, ov)
            if merged:
                if raw is not None or ov.get("price_cash"):
                    mark_reviewed(merged)
                results.append(merged)
    return results
