"""Modelos de datos tipados para anuncios normalizados y puntuados."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RawListing:
    """Anuncio normalizado extraido de una plataforma."""

    source: str
    external_id: str
    url: str
    title: str
    make: str = ""
    model: str = ""
    version: str = ""
    year: int | None = None
    km: int | None = None
    price_listed: int | None = None
    price_cash: int | None = None
    price_financed: int | None = None
    effective_price: int | None = None
    price_is_financed_only: bool = False
    transmission: str = "Automático"
    fuel: str = ""
    power_hp: int | None = None
    dgt_label: str = ""
    city: str = ""
    province: str = ""
    region: str = ""
    seller_type: str = "concesionario"  # particular | concesionario | concesionario_oficial | compraventa | descubrimiento_web
    seller_name: str = ""
    image_url: str = ""
    description: str = ""
    has_camera: bool = False
    has_screen: bool = False
    has_sensors: bool = False
    equipment_status: str = "sin_confirmar"  # confirmado | probable | sin_confirmar
    equipment_tags: list[str] = field(default_factory=list)
    is_super_deal: bool = False
    price_evaluation: int | None = None
    raw_data: dict[str, Any] = field(default_factory=dict)
    # Oferta de financiacion publicada: tin, tae, months, monthly, entry, total
    finance_offer: dict[str, Any] = field(default_factory=dict)
    # Resultado de la revision de la ficha (vacio = pendiente de revisar)
    review: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScoredListing:
    """Anuncio evaluado con puntuacion explicable 0-100 y reglas de excepcion."""

    raw: RawListing
    score: int
    score_breakdown: dict[str, int]
    pros: list[str]
    warnings: list[str]
    is_exception: bool = False
    exception_reason: str = ""
    exception_worthy: bool = False
    score_10k: int | None = None
    is_exception_10k: bool = False
    exception_reason_10k: str = ""
    exception_worthy_10k: bool = False
    price_drop_eur: int = 0
