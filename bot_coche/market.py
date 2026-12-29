"""Precio de mercado estimado con anuncios comparables y etiqueta de compra."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Iterable

from .scrapers.base import strip_accents

# Umbrales de diferencia frente al precio de mercado estimado
CHOLLO_PCT = -12
BUENA_PCT = -5
CARO_PCT = 6
SOSPECHOSO_PCT = -32
MIN_COMPARABLES = 4
MIN_COMPARABLES_CHOLLO = 6

LABELS = {
    "chollo": "Chollo",
    "buena": "Buena compra",
    "justo": "Precio justo",
    "caro": "Caro",
    "sospechoso": "Demasiado barato",
    "gancho": "Precio gancho",
    "sin_datos": "Sin referencia",
}


def _fuel_group(fuel: str) -> str:
    f = strip_accents(fuel or "").lower()
    if "enchuf" in f:
        return "phev"
    if "hibrid" in f:
        return "hev"
    if "electric" in f:
        return "ev"
    return "diesel" if "diesel" in f else "gas"


def _clean(row: dict[str, Any]) -> dict[str, Any] | None:
    from .database import canonical_make_model

    price = row.get("price_cash") or (None if row.get("price_is_financed_only") else row.get("effective_price"))
    if not price or not row.get("year") or row.get("km") is None or row["km"] < 100:
        return None
    make, model = canonical_make_model(row.get("make") or "", row.get("model") or "", row.get("title") or "")
    if model == "car":
        return None
    return {
        "key": (make, model, _fuel_group(row.get("fuel") or "")),
        "year": int(row["year"]),
        "km": int(row["km"]) / 1000,
        "price": int(price),
        "url": row.get("url"),
    }


class Market:
    """Ajusta cada comparable al ano y km del coche evaluado y toma la mediana ponderada.

    La depreciacion por ano y por km se aprende de los propios anuncios (regresion intra-modelo).
    """

    def __init__(self, rows: Iterable[dict[str, Any]]):
        self.groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
        seen: set[tuple] = set()
        for row in rows:
            s = _clean(row)
            if not s:
                continue
            # El mismo coche en varias webs cuenta una sola vez
            fingerprint = (s["key"], s["year"], round(s["km"]), s["price"] // 300)
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            self.groups[s["key"]].append(s)
        self.per_year, self.per_km = self._fit()
        self.by_model: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
        for (make, model, fuel), items in self.groups.items():
            if fuel not in ("ev", "phev"):
                self.by_model[(make, model)].extend(items)

    def _fit(self) -> tuple[float, float]:
        syy = sxx = szz = sxy = szy = sxz = 0.0
        n = 0
        for items in self.groups.values():
            if len(items) < 5:
                continue
            my = sum(i["year"] for i in items) / len(items)
            mk = sum(i["km"] for i in items) / len(items)
            mp = sum(math.log(i["price"]) for i in items) / len(items)
            for i in items:
                y, k, p = i["year"] - my, i["km"] - mk, math.log(i["price"]) - mp
                sxx += y * y
                szz += k * k
                sxz += y * k
                sxy += y * p
                szy += k * p
                n += 1
        det = sxx * szz - sxz * sxz
        if n < 80 or det <= 0:
            return 0.07, -0.002
        by = (sxy * szz - szy * sxz) / det
        bk = (szy * sxx - sxy * sxz) / det
        # Limites razonables por si la muestra es rara
        return min(0.14, max(0.03, by)), max(-0.006, min(-0.0015, bk))

    def reference(self, row: dict[str, Any]) -> dict[str, Any] | None:
        me = _clean({**row, "price_cash": row.get("price_cash") or row.get("effective_price")})
        if not me:
            return None
        exact = self.groups.get(me["key"], [])
        found = self._estimate(me, exact, 3, 60, MIN_COMPARABLES)
        if found:
            return found
        # Modelos poco frecuentes: referencia orientativa con anos, km o combustible menos parecidos
        make, model, fuel = me["key"]
        wide = self._estimate(me, exact, 6, 110, MIN_COMPARABLES)
        if not wide and fuel not in ("ev", "phev"):
            wide = self._estimate(me, self.by_model[(make, model)], 4, 80, MIN_COMPARABLES)
        # Precios muy dispares: la mediana no dice nada
        return {**wide, "confidence": "orientativa"} if wide and wide["spread"] < 0.35 else None

    def _estimate(
        self, me: dict[str, Any], pool: list[dict[str, Any]], max_years: int, max_km: int, minimum: int
    ) -> dict[str, Any] | None:
        weighted: list[tuple[float, float]] = []
        for c in pool:
            dy, dk = me["year"] - c["year"], me["km"] - c["km"]
            if c["url"] == me["url"] or abs(dy) > max_years or abs(dk) > max_km:
                continue
            if dy == 0 and abs(dk) < 1 and abs(c["price"] - me["price"]) < 400:
                continue
            adjusted = c["price"] * math.exp(self.per_year * dy + self.per_km * dk)
            weighted.append((adjusted, 1 / (1 + abs(dy) + abs(dk) / 20)))
        if len(weighted) < minimum:
            return None
        weighted.sort()
        half = sum(w for _, w in weighted) / 2
        acc = 0.0
        median = weighted[-1][0]
        for value, weight in weighted:
            acc += weight
            if acc >= half:
                median = value
                break
        n = len(weighted)
        spread = (weighted[int(n * 0.75)][0] - weighted[int(n * 0.25)][0]) / median
        confidence = "alta" if n >= 10 and spread < 0.2 else "media" if n >= MIN_COMPARABLES_CHOLLO and spread < 0.3 else "baja"
        return {"price": int(round(median / 50) * 50), "n": n, "confidence": confidence, "spread": round(spread, 2)}


def deal_label(row: dict[str, Any], ref: dict[str, Any] | None) -> dict[str, Any]:
    """Etiqueta SIEMPRE sobre el precio al contado: un precio financiado nunca puede ser chollo."""
    if row.get("price_is_financed_only") or not (row.get("price_cash") or row.get("seller_type") == "particular"):
        return {"label": "gancho" if row.get("price_is_financed_only") else "sin_datos", "pct": None}
    if not ref:
        return {"label": "sin_datos", "pct": None}
    price = row.get("price_cash") or row.get("effective_price")
    pct = round((price / ref["price"] - 1) * 100)
    if ref["confidence"] == "orientativa":
        # Con pocos parecidos solo se opina si la diferencia es clara
        label = "sospechoso" if pct <= SOSPECHOSO_PCT else "buena" if pct <= 2 * BUENA_PCT else "justo" if pct <= 2 * CARO_PCT else "caro"
    elif pct <= SOSPECHOSO_PCT:
        label = "sospechoso"
    elif pct <= CHOLLO_PCT and ref["confidence"] != "baja":
        label = "chollo"
    elif pct <= BUENA_PCT:
        label = "buena"
    elif pct <= CARO_PCT:
        label = "justo"
    else:
        label = "caro"
    return {"label": label, "pct": pct}
