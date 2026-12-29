"""Calculos de compra: contado, financiacion del vendedor y prestamo personal.

Solo aritmetica con supuestos explicitos y editables; no es asesoramiento financiero.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .scrapers.base import strip_accents

# Media de nuevos creditos al consumo en Espana: 7,16 % (Banco de Espana, agosto 2026). Se redondea al alza.
PERSONAL_LOAN_TIN = 7.5
# Cuando el vendedor no publica su TIN: valor prudente visto en compraventas (9-10 % mas apertura)
DEALER_TIN_DEFAULT = 9.99
DEALER_OPENING_FEE = 0.03
COMPARE_MONTHS = 60

# Gastos de compra estimados
ITP_ANDALUCIA = 0.04
DGT_FEE = 56
DEALER_PAPERWORK = 250
PRIVATE_INSPECTION = 120

_TRIP_COST = {
    "malaga": 0, "cadiz": 0, "sevilla": 40, "cordoba": 60, "granada": 60, "jaen": 90, "huelva": 90, "almeria": 100,
    "nacional": 200, "madrid": 150, "badajoz": 130, "caceres": 150, "ciudad real": 130, "toledo": 150, "murcia": 150,
    "albacete": 160, "alicante": 200, "valencia": 220, "baleares": 750,
}


def monthly_payment(principal: float, tin: float, months: int) -> float:
    if principal <= 0 or months <= 0:
        return 0.0
    r = tin / 1200
    return principal / months if r == 0 else principal * r / (1 - (1 + r) ** -months)


def principal_for_payment(payment: float, tin: float, months: int) -> float:
    if payment <= 0:
        return 0.0
    r = tin / 1200
    return payment * months if r == 0 else payment * (1 - (1 + r) ** -months) / r


def implied_tin(principal: float, payment: float, months: int) -> float | None:
    """Interes que esconde una cuota anunciada (biseccion). None si los datos no cuadran."""
    if not principal or not payment or not months or payment * months <= principal:
        return None
    low, high = 0.0, 60.0
    if monthly_payment(principal, high, months) < payment:
        return None
    for _ in range(50):
        mid = (low + high) / 2
        if monthly_payment(principal, mid, months) < payment:
            low = mid
        else:
            high = mid
    return round((low + high) / 2, 2)


def assumptions() -> dict[str, float]:
    """Supuestos que usa tambien la calculadora de la pagina."""
    return {
        "loan_tin": PERSONAL_LOAN_TIN,
        "dealer_tin": DEALER_TIN_DEFAULT,
        "dealer_fee": DEALER_OPENING_FEE,
        "months": COMPARE_MONTHS,
    }


def purchase_extras(price: int, seller_type: str, province: str) -> dict[str, int]:
    """Gastos que no salen en el anuncio."""
    key = strip_accents(province or "").lower().strip()
    out = {"viaje": _TRIP_COST.get(key, 300)}
    if seller_type == "particular":
        out["impuesto"] = round(price * ITP_ANDALUCIA)
        out["trafico"] = DGT_FEE
        out["revision"] = PRIVATE_INSPECTION
    else:
        out["gestion"] = DEALER_PAPERWORK
    return out


def compare_payment(
    cash: int | None, financed: int | None, offer: dict[str, Any] | None = None, months: int = COMPARE_MONTHS
) -> dict[str, Any]:
    """Compara el coste TOTAL de pagar al contado, con el credito del vendedor o con un prestamo propio.

    Todo sin entrada y al mismo plazo para que las cifras sean comparables.
    """
    offer = offer or {}
    out: dict[str, Any] = {"months": months}
    if cash:
        loan = monthly_payment(cash, PERSONAL_LOAN_TIN, months)
        out["cash_total"] = cash
        out["loan_monthly"] = round(loan)
        out["loan_total"] = round(loan * months)
    dealer_price = financed or cash
    if dealer_price:
        tin, known, fee = offer.get("tin"), False, DEALER_OPENING_FEE
        if tin:
            known = True
        elif offer.get("monthly") and offer.get("months") and not offer.get("entry"):
            # La cuota publicada ya incluye la apertura
            tin = implied_tin(dealer_price, float(offer["monthly"]), int(offer["months"]))
            known, fee = tin is not None, 0.0
        tin = float(tin or DEALER_TIN_DEFAULT)
        if not known:
            fee = DEALER_OPENING_FEE
        quota = monthly_payment(dealer_price * (1 + fee), tin, months)
        out.update(
            dealer_price=dealer_price,
            dealer_tin=tin,
            dealer_tin_known=known,
            dealer_monthly=round(quota),
            dealer_total=round(quota * months),
        )
    if cash and dealer_price:
        out["dealer_discount"] = max(0, cash - dealer_price)
        out["best"] = "prestamo" if out["loan_total"] <= out["dealer_total"] else "vendedor"
    return out


_OFFER_PATTERNS = {
    "tin": r"\bt\.?i\.?n\.?\b[^\d%]{0,25}(\d{1,2}(?:[.,]\d{1,4})?)\s*%",
    "tae": r"\bt\.?a\.?e\.?\b[^\d%]{0,25}(\d{1,2}(?:[.,]\d{1,4})?)\s*%",
    "months": r"\b(\d{2,3})\s*(?:meses|cuotas|mensualidades)\b",
    "total": r"(?:importe\s+total\s+adeudado|precio\s+total\s+a\s+plazos)[^\d]{0,15}(\d{1,3}(?:\.\d{3})+)",
}


def extract_finance_offer(text: str) -> dict[str, Any]:
    """Lee TIN, TAE, plazo y total adeudado de la letra pequena de la ficha."""
    out: dict[str, Any] = {}
    low = (text or "").lower()
    for key, pattern in _OFFER_PATTERNS.items():
        m = re.search(pattern, low)
        if not m:
            continue
        raw = m.group(1)
        value = int(raw.replace(".", "")) if key == "total" else float(raw.replace(",", "."))
        if key in ("tin", "tae") and not 1 <= value <= 30:
            continue
        if key == "months":
            value = int(value)
            if not 24 <= value <= 120:
                continue
        out[key] = value
    # "24 meses" suelto suele ser la garantia: solo vale junto a un interes o un total
    if not {"tin", "tae", "total"} & out.keys():
        out.pop("months", None)
    return out


# ------------------------------------------------------------- Perfil privado
@dataclass
class Profile:
    """Situacion economica del usuario. Nunca se guarda en el repositorio ni en docs/."""

    income: float = 0
    family_help: float = 0
    expenses: float = 0
    rent: float = 0
    investing: float = 0
    savings: float = 0
    cushion_months: float = 4
    running_costs: float = 190

    @property
    def is_set(self) -> bool:
        return self.income > 0

    @property
    def max_entry(self) -> int:
        """Ahorro disponible sin tocar el colchon de emergencia."""
        return max(0, round(self.savings - self.cushion_months * (self.expenses + self.rent)))

    @property
    def monthly_margin(self) -> int:
        """Lo que queda al mes tras gastos, inversion y mantener el coche."""
        return round(self.income + self.family_help - self.expenses - self.rent - self.investing - self.running_costs)


def load_profile(path: Path | None = None) -> Profile:
    """Lee data/perfil.json (ignorado por git) o la variable secreta PERFIL_JSON."""
    raw = os.getenv("PERFIL_JSON", "")
    if not raw and path and path.exists():
        raw = path.read_text(encoding="utf-8")
    if not raw:
        return Profile()
    try:
        data = json.loads(raw)
        known = {k: float(v) for k, v in data.items() if k in Profile.__dataclass_fields__ and v not in (None, "")}
        return Profile(**known)
    except (ValueError, TypeError, AttributeError):
        return Profile()


def personal_quota(price: int, extras: int, profile: Profile, months: int = 48) -> dict[str, int] | None:
    if not profile.is_set:
        return None
    entry = max(0, min(profile.max_entry - extras, price))
    quota = monthly_payment(price - entry, PERSONAL_LOAN_TIN, months)
    return {"entry": round(entry), "monthly": round(quota), "months": months, "left": round(profile.monthly_margin - quota)}
