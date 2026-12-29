"""Renew (ocasion oficial Renault/Dacia): precio al contado, garantia, equipamiento y financiacion."""

from __future__ import annotations

import json
import re

from ..config import Settings
from ..models import RawListing
from .base import normalize_province, parse_year
from .common import build_listing, crawl, to_int

BASE_URL = "https://es.renew.auto"
MIN_PRICE = 6000


def _vehicle_lists(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from _vehicle_lists(value)
    elif isinstance(node, list) and node and isinstance(node[0], dict):
        if "transmission" in node[0] and "prices" in node[0]:
            yield node


def _best_offer(offers: list[dict]) -> dict:
    """Oferta sin entrada mas cercana a 60 meses, para poder comparar entre coches."""
    options = [o for o in offers if o.get("monthlyPayment") and o.get("duration") and not o.get("downPayment")]
    if not options:
        return {}
    best = min(options, key=lambda o: abs(int(o["duration"]) - 60))
    return {"monthly": best["monthlyPayment"], "months": best["duration"], "entry": 0}


def parse_renew(html: str) -> list[RawListing]:
    m = re.search(r'window\.APP_STATE=JSON\.parse\((".*?")\);?\s*(?:window|</script>)', html, re.S)
    if not m:
        return []
    state = json.loads(json.loads(m.group(1)))
    out: dict[str, RawListing] = {}
    for vehicles in _vehicle_lists(state):
        for car in vehicles:
            if car.get("reserved") or car.get("hasCollision"):
                continue
            if "autom" not in str((car.get("transmission") or {}).get("label")).lower():
                continue
            prices = car.get("prices") or [{}]
            address = (car.get("vehicleExhibitionSite") or {}).get("address") or {}
            extras = [str(e.get("label") or "").strip() for e in (car.get("equipments") or []) + (car.get("options") or [])]
            photo = next(
                (r["url"] for a in car.get("assets") or [] for r in a.get("renditions") or [] if r.get("resolutionType") == "medium"),
                "",
            )
            warranty = car.get("warrantyInfo") or {}
            make = str((car.get("brand") or {}).get("label") or "").title()
            model = str((car.get("model") or {}).get("label") or "").title()
            version = str((car.get("version") or {}).get("label") or "")
            pid = str(car.get("productId") or "")
            item = build_listing(
                source="renew",
                external_id=pid,
                url=f"{BASE_URL}/vehiculos/detalle.html?productId={pid}",
                make=make,
                model=model,
                version=re.sub(rf"^{re.escape(model)}\s*", "", version, flags=re.I),
                year=parse_year(str(car.get("firstRegistrationDate") or car.get("modelYear") or "")[:4]),
                km=to_int(car.get("mileage")),
                cash=to_int(prices[0].get("customerDisplayPrice")),
                fuel=str((car.get("energy") or {}).get("label") or ""),
                hp=to_int((car.get("engine") or {}).get("powerOutputHp")),
                description=(
                    f"Garantía oficial de {warranty.get('duration') or 12} meses. Equipamiento: " + ", ".join(e for e in extras if e)
                )[:2500],
                finance_offer=_best_offer((car.get("financingInfo") or {}).get("financingOffers") or []),
                city=str(address.get("locality") or "").title(),
                province=normalize_province(zip_code=str(address.get("postalCode") or "")),
                seller_type="concesionario_oficial",
                seller_name=str((car.get("vehicleExhibitionSite") or {}).get("name") or "Concesionario Renault/Dacia").title(),
                image_url=photo,
            )
            if item:
                out[item.external_id] = item
    return list(out.values())


def fetch_renew(settings: Settings) -> list[RawListing]:
    cap = settings.exception_max_price_eur
    base = f"{BASE_URL}/vehiculos.html?transmission.label.raw=Autom%C3%A1tico&prices.customerDisplayPrice={MIN_PRICE}-{cap}"
    return crawl([base] + [f"{base}&page={n}" for n in range(2, 10)], parse_renew, cap, delay=0.8, stop_when_empty=True)
