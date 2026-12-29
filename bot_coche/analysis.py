"""Informe completo de cada coche: mercado, pago, revision de la ficha y veredicto."""

from __future__ import annotations

from datetime import date
from typing import Any

from .finance import compare_payment, purchase_extras
from .market import LABELS, Market, deal_label
from .scrapers.base import strip_accents

MIN_SCORE_RECOMMEND = 70


def _check(key: str, label: str, state: str, note: str = "") -> dict[str, str]:
    return {"key": key, "label": label, "state": state, "note": note}


def build_checklist(row: dict[str, Any], review: dict[str, Any]) -> list[dict[str, str]]:
    """ok = comprobado, warn = a confirmar con el vendedor, bad = problema."""
    seen_page = bool(review.get("status") == "ok")
    checks = [
        _check(
            "ficha", "Ficha revisada", "ok" if seen_page else "warn",
            "" if seen_page else "Aún no se ha podido abrir la ficha",
        )
    ]
    if row.get("price_is_financed_only"):
        checks.append(_check("precio", "Precio al contado", "bad", "Solo publica el precio financiando"))
    elif row.get("price_cash"):
        checks.append(_check("precio", "Precio al contado", "ok"))
    else:
        checks.append(_check("precio", "Precio al contado", "warn", "Pregunta si el precio exige financiar"))
    km, year = row.get("km"), row.get("year")
    if km is None or not year:
        checks.append(_check("km", "Kilómetros y año", "warn", "Faltan en el anuncio"))
    else:
        per_year = km / max(1, date.today().year + 1 - int(year))
        odd = per_year > 30000
        checks.append(_check("km", "Kilómetros y año", "warn" if odd else "ok", "Muchos km al año: posible alquiler o flota" if odd else ""))
    robotized = any("robotizado" in w for w in row.get("warnings") or [])
    checks.append(
        _check(
            "motor", "Motor y caja fuera de la lista de averías graves", "warn" if robotized else "ok",
            "Cambio robotizado: pruébalo en cuesta" if robotized else "",
        )
    )
    checks.append(_check("golpes", "Sin averías ni golpes declarados", "ok" if seen_page else "warn"))
    has_eq = row.get("has_camera") or row.get("has_sensors")
    checks.append(_check("aparcar", "Cámara o sensores de aparcamiento", "ok" if has_eq else "warn", "" if has_eq else "No se mencionan"))
    if row.get("seller_type") == "particular":
        checks.append(_check("garantia", "Garantía", "warn", "Particular: sin garantía comercial, solo 6 meses por vicios ocultos"))
    else:
        checks.append(_check("garantia", "Garantía", "ok", "Profesional: mínimo 1 año por ley"))
    return checks


def is_verified(row: dict[str, Any], review: dict[str, Any]) -> bool:
    return (
        review.get("status") == "ok"
        and not row.get("price_is_financed_only")
        and bool(row.get("price_cash"))
        and row.get("km") is not None
        and bool(row.get("year"))
    )


def negotiation_target(price: int, ref: dict[str, Any] | None, label: str) -> int | None:
    """Oferta inicial razonable; en un chollo no compensa regatear fuerte."""
    if label in ("sospechoso", "gancho"):
        return None
    cut = {"chollo": 0.01, "buena": 0.03, "justo": 0.05, "caro": 0.08}.get(label, 0.04)
    target = price * (1 - cut)
    if ref and label == "caro":
        target = min(target, ref["price"])
    return int(round(target / 50) * 50)


def analyze(row: dict[str, Any], review: dict[str, Any], market: Market) -> dict[str, Any]:
    ref = market.reference(row)
    deal = deal_label(row, ref)
    verified = is_verified(row, review)
    price = row.get("price_cash") or row.get("effective_price") or 0
    extras = purchase_extras(price, row.get("seller_type") or "", row.get("province") or "")
    financed = row.get("price_financed")
    if financed and price and financed < price * 0.8:
        financed = None  # Es una entrada o "hasta X EUR financiables", no el precio del coche
    offer = {**(row.get("finance_offer") or {}), **(review.get("finance_offer") or {})}
    payment = compare_payment(
        None if row.get("price_is_financed_only") else price, financed, offer
    )
    score = int(row.get("score") or 0)
    reliability = int((row.get("score_breakdown") or {}).get("fiabilidad") or 0)
    label = deal["label"]
    # Un chollo exige haber abierto la ficha; mientras tanto queda en "buena compra"
    if label == "chollo" and not verified:
        label = "buena"
    recommended = (
        verified and label in ("chollo", "buena", "justo") and score >= MIN_SCORE_RECOMMEND
        and reliability >= 9 and not row.get("is_exception")
    )
    # Orden final: calidad del coche mas lo bien o mal que esta de precio
    bonus = {"chollo": 10, "buena": 6, "justo": 2, "caro": -6, "sospechoso": -12, "gancho": -12}.get(label, 0)
    rank = max(0, min(100, score + bonus - (0 if verified else 8)))
    return {
        "deal": label,
        "deal_text": LABELS[label],
        "pct": deal["pct"],
        "market": ref,
        "verified": verified,
        "recommended": recommended,
        "rank": rank,
        "checks": build_checklist(row, review),
        "extras": extras,
        "payment": payment,
        "offer_target": negotiation_target(price, ref, label) if price else None,
        "reviewed_at": review.get("at", ""),
        "highlights": review.get("highlights") or [],
        "fuel_group": strip_accents(row.get("fuel") or "").lower(),
    }
