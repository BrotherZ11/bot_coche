"""Motor de puntuacion explicable (0-100) adaptado a Setenil/Ronda/Malaga/viajes."""

from __future__ import annotations

import re

from .config import Settings
from .models import RawListing, ScoredListing
from .scrapers.base import (
    has_no_financing_obligation,
    has_salvage_or_damage_text,
    infer_dgt_label,
    is_andalusia,
    is_fewer_than_5_seats,
    is_long_range_ev,
    is_manual_car,
    normalize_province,
    strip_accents,
)

COMPACT_AND_CROSSOVER_MODELS = {
    "yaris", "polo", "ibiza", "clio", "fabia", "golf", "corolla", "auris",
    "leon", "i20", "i30", "kona", "arona", "t-cross", "tcross", "taigo",
    "kamiq", "scala", "captur", "208", "2008", "c3", "c4", "corsa", "astra",
    "swift", "vitara", "ignis", "mazda2", "mazda 2", "mazda3", "mazda 3",
    "cx-3", "cx3", "cx-30", "cx30", "jazz", "civic", "niro", "c-hr", "chr",
    "puma", "fiesta", "focus", "micra", "juke", "sandero", "bayon", "stonic",
    "rio", "ceed", "mg zs", "zs", "mg3", "mg4", "zoe", "corsa-e", "e-208",
    "id.3", "id3", "leaf", "2008", "t-roc", "troc", "a1", "a3", "serie 1",
    "clase a", "mini", "500", "500x", "panda", "tipo", "avenger", "renegade",
    "yaris cross", "aygo", "aygo x", "picanto", "soul", "crossland", "mokka",
    "2008", "c3 aircross", "scenic", "megane", "arkana",
}

MEDIUM_SUV_MODELS = {
    "qashqai", "tucson", "sportage", "3008", "ateca", "karoq", "tiguan",
    "rav4", "kuga", "austral", "compass", "eclipse cross", "x-trail",
    "x1", "q3", "gla", "xc40", "hs", "korando", "formentor",
}

LARGE_VEHICLE_MARKERS = (
    "berlingo", "rifter", "partner", "kangoo", "caddy", "combo", "doblo",
    "proace", "trafic", "transporter", "vito", "multivan", "caravelle",
    "serie 5", "clase e", "a6", "passat", "superb", "mondeo", "insignia",
    "talisman", "508", "sorento", "santa fe", "kodiaq", "tarraco", "5008",
    "touareg", "x5", "gle", "q7",
)

DAMAGED_KEYWORDS = (
    "averiado", "averia grave", "siniestro", "siniestrado", "para piezas",
    "despiece", "no arranca", "golpe frontal", "golpe trasero", "caja rota",
    "cambio roto", "motor roto", "culata", "inundado", "inundacion", "se inundo",
    "dana", "accidentado", "para reparar", "a reparar", "no da contacto",
    "siniestradosyaveriados", "peritacion", "autoventa a profesionales",
    "venta a profesionales", "solo profesionales", "airbag saltado",
    "airbags saltados", "chasis doblado", "desguace", "[averiado/siniestro]",
)

MICROCARS = (
    "twizy", "citroen ami", "topolino", "aixam", "ligier", "microcar",
    "chatenet", "casalini", "quadriciclo", "cuadriciclo", "sin carnet",
    "forza", "xmax", "tmax", "nmax", "pcx", "sh125", "sh300", "adv350",
    "vespa", "piaggio", "kymco", "scooter", "motocicleta", "ciclomotor",
    "buggy", "buguy", "quad", "atv", "utv", "autocaravana", "caravana",
    "remolque", "camion",
)

MANUAL_ONLY_PATTERNS = (
    r"\bcambio\s+manual\b",
    r"\btransmisi[oó]n\s+manual\b",
    r"\bmanual\s+de\s+[56]\s+velocidades\b",
)


NON_PENINSULA_SUBSTRINGS = (
    "palmas",
    "tenerife",
    "gran canaria",
    "lanzarote",
    "fuerteventura",
    "la palma",
    "canarias",
    "ceuta",
    "melilla",
)


def _norm(text: str) -> str:
    return strip_accents(text or "").lower().strip()


def _is_manual_rejected(raw: RawListing) -> bool:
    return is_manual_car(raw.title, raw.version, raw.transmission, raw.description)


def _is_damaged(raw: RawListing) -> bool:
    return has_salvage_or_damage_text(f"{raw.title} {raw.version} {raw.seller_name} {raw.description}")


def _is_microcar_or_hook(raw: RawListing, effective_price: int) -> bool:
    combined = _norm(f"{raw.make} {raw.model} {raw.title} {raw.version} {raw.description}")
    if any(mc in combined for mc in MICROCARS) or re.search(r"\bmoto\b", combined):
        return True
    if raw.power_hp is not None and raw.power_hp < 45:
        return True
    # Precios gancho/entrada irreales para coches modernos
    if effective_price < 3500:
        return True
    if raw.year and raw.year >= 2019 and effective_price < 5500:
        return True
    # Rechazar anuncios gancho/errata con kilometraje casi cero en coches antiguos/baratos
    if raw.km is not None and raw.km <= 50 and raw.year is not None and raw.year <= 2023 and effective_price < 9000:
        return True
    return False


def score_listing(raw: RawListing, settings: Settings) -> ScoredListing | None:
    """Evalua un anuncio. Retorna None si incumple filtros duros."""
    effective_price = raw.effective_price or raw.price_cash or raw.price_listed or raw.price_financed
    if effective_price is None or effective_price > settings.exception_max_price_eur:
        return None
    if raw.km is not None and 50 <= raw.km <= 999 and raw.year is not None and raw.year <= 2024:
        # En Wallapop/AutoScout muchos particulares ponen "140 km" en vez de "140.000 km"
        raw.km = raw.km * 1000
    if raw.km is not None and raw.km < 50 and raw.year is not None and raw.year <= 2023:
        return None
    if raw.km is not None and raw.km > settings.exception_max_km:
        return None
    if raw.year is not None and raw.year < settings.min_year:
        return None
    desc_norm = _norm(raw.description)
    for m_km in re.finditer(r"\b(\d{2,3})[.\s](\d{3})\s*kms?\b", desc_norm):
        real_km = int(f"{m_km.group(1)}{m_km.group(2)}")
        if settings.exception_max_km < real_km < 900000:
            return None
    for m_yr in re.finditer(r"\ba[nñ]o\s+(?:de\s+fabricaci[oó]n\s*[:\-]?\s*)?(199\d|20[0-2]\d)\b", desc_norm):
        if int(m_yr.group(1)) < settings.min_year:
            return None
    if _is_manual_rejected(raw) or _is_damaged(raw) or _is_microcar_or_hook(raw, effective_price):
        return None
    if is_fewer_than_5_seats(raw.title, raw.make, raw.model, raw.description):
        return None

    # Regla economica estricta: si solo conocemos precio financiado, estimar contado (+12%) y descartar si pasa del limite
    estimated_cash_from_financed: int | None = None
    if raw.price_is_financed_only:
        estimated_cash_from_financed = int(round(effective_price * 1.12))
        if estimated_cash_from_financed > settings.max_price_eur:
            return None

    raw.effective_price = effective_price
    prov = normalize_province(city=raw.city, province=raw.province)
    if prov and not raw.province:
        raw.province = prov

    prov_norm_check = _norm(raw.province)
    city_norm_check = _norm(raw.city)
    if any(sub in prov_norm_check or sub in city_norm_check for sub in NON_PENINSULA_SUBSTRINGS):
        return None

    dgt = infer_dgt_label(raw.fuel, raw.year, raw.dgt_label)
    if dgt:
        raw.dgt_label = dgt

    is_ev = _norm(raw.fuel) == "electrico"
    if is_ev and not is_long_range_ev(raw.title, raw.make, raw.model, raw.description):
        return None

    pros: list[str] = []
    warnings: list[str] = []
    combined_text = _norm(f"{raw.make} {raw.model} {raw.version} {raw.title} {raw.description}")

    # 1. VALOR (0 - 25 pts)
    if effective_price <= 11000:
        val_score = 16
    elif effective_price <= 13000:
        val_score = 14
    elif effective_price <= 14500:
        val_score = 12
    elif effective_price <= settings.max_price_eur:
        val_score = 10
    elif effective_price <= 15800:
        val_score = 7
    else:
        val_score = 4

    if raw.year:
        if raw.year >= 2022:
            val_score += 7
            pros.append(f"Muy reciente ({raw.year})")
        elif raw.year >= 2020:
            val_score += 5
        elif raw.year >= 2018:
            val_score += 3
        elif raw.year < 2016:
            val_score -= 1

    if raw.is_super_deal or (raw.price_evaluation is not None and raw.price_evaluation <= 2):
        val_score += 3
        pros.append("Buen precio respecto al mercado")

    if raw.price_is_financed_only:
        val_score -= 6
        est = estimated_cash_from_financed or int(round(effective_price * 1.12))
        warnings.append(
            f"⚠️ Solo precio financiado ({effective_price:,} €): estimado al contado ~{est:,} € — confirmar antes de comprar".replace(",", ".")
        )
    elif raw.source == "autoscout24" and raw.seller_type != "particular" and raw.price_cash is None:
        val_score -= 4
        warnings.append("⚠️ Precio contado pendiente de confirmar en ficha (puede ser oferta financiada)")
    elif has_no_financing_obligation(raw.description):
        val_score += 2
        pros.append("💵 Sin obligación de financiar")
    elif raw.price_cash and raw.price_financed and raw.price_financed < raw.price_cash:
        pros.append("💵 Contado confirmado (mejor con préstamo personal)")

    val_score = max(0, min(25, val_score))

    # 2. KILOMETRAJE (0 - 18 pts)
    if raw.km is None:
        km_score = 6
        warnings.append("Kilometraje no especificado en portada")
    elif raw.km < 35000:
        km_score = 18
        pros.append(f"Muy pocos km ({raw.km:,} km)".replace(",", "."))
    elif raw.km < 60000:
        km_score = 15
    elif raw.km < 80000:
        km_score = 12
    elif raw.km <= settings.max_km:
        km_score = 9
    elif raw.km <= 115000:
        km_score = 5
    else:
        km_score = 3

    # 3. PERFIL DE USO: Setenil + Ronda + Ronda-Malaga + Viajes (0 - 22 pts)
    model_norm = _norm(f"{raw.make} {raw.model} {raw.title}")
    if any(m in model_norm for m in LARGE_VEHICLE_MARKERS):
        size_score = 3
        warnings.append("Coche grande para calles estrechas de Setenil")
    elif any(m in model_norm for m in MEDIUM_SUV_MODELS):
        size_score = 6
    elif any(m in model_norm for m in COMPACT_AND_CROSSOVER_MODELS):
        size_score = 9
        pros.append("Tamaño ágil para Setenil y Ronda")
    else:
        size_score = 7

    hp = raw.power_hp
    is_toyota_hybrid = ("toyota" in model_norm or "lexus" in model_norm) and "hibrid" in _norm(raw.fuel)

    if hp is not None:
        if 100 <= hp <= 165:
            road_score = 8
            pros.append(f"Potencia equilibrada ({hp} CV) para Ronda–Málaga")
        elif hp > 165:
            road_score = 7
        elif 85 <= hp < 100 or is_toyota_hybrid:
            road_score = 6
        else:
            road_score = 2
            warnings.append(f"Potencia justa ({hp} CV) para adelantamientos Ronda–Málaga")
    else:
        road_score = 6 if is_toyota_hybrid else 5

    if is_ev:
        road_score = min(road_score, 5)
        warnings.append("⚡ 100% eléctrico (buena autonomía, pero sin garaje en Málaga dependerás de cargadores públicos)")

    if dgt in ("0", "ECO"):
        dgt_score = 3 if is_ev else 5
        pros.append(f"Etiqueta {dgt} (ZBE Málaga sin restricciones)")
    elif dgt == "C":
        dgt_score = 3
    elif dgt == "B":
        dgt_score = 1
        warnings.append("Etiqueta B (vigilar restricciones ZBE Málaga)")
    else:
        dgt_score = 2

    is_mg3_hybrid = ("mg3" in model_norm or "mg 3" in model_norm) and (
        "hybrid" in combined_text or "hibrid" in _norm(raw.fuel)
    )
    if is_mg3_hybrid:
        road_score -= 3
        warnings.append("⚠️ MG3 Hybrid+ (caja 3 marchas): en puertos largos (Ronda–Málaga) al vaciar batería cae a 102 CV y revoluciona mucho")

    profile_score = max(0, min(22, size_score + road_score + dgt_score))

    # 4. EQUIPAMIENTO: Camara / Pantalla / Sensores (0 - 15 pts)
    if raw.has_camera and raw.has_screen:
        eq_score = 15
        raw.equipment_status = "confirmado"
        pros.append("Cámara y pantalla confirmadas")
    elif raw.has_camera or (raw.has_screen and raw.has_sensors):
        eq_score = 13
        raw.equipment_status = "confirmado"
        pros.append("Cámara / asistencia de aparcamiento confirmada")
    elif raw.has_screen or raw.has_sensors:
        eq_score = 10
        raw.equipment_status = "confirmado"
    elif raw.year and raw.year >= 2020 and any(
        trim in combined_text
        for trim in (
            "allure", "gt line", "gt-line", "feel", "shine", "style", "fr",
            "xcellence", "advance", "active", "active tech", "tech", "n-connecta",
            "tekna", "zen", "techno", "intens", "titanium", "st-line", "luxury",
            "comfort", "emotion", "klass", "drive", "business", "ambition",
        )
    ):
        eq_score = 6
        raw.equipment_status = "probable"
        warnings.append("Acabado con pantalla/cámara probable (confirmar en anuncio)")
    else:
        eq_score = 2
        raw.equipment_status = "sin_confirmar"
        warnings.append("Confirmar cámara o pantalla para aparcar")

    # 5. FIABILIDAD Y CAJA AUTOMATICA (0 - 12 pts)
    rel_score = 7
    has_critical_reliability_warning = False

    if is_toyota_hybrid or any(b in model_norm for b in ("toyota", "lexus", "honda", "suzuki", "mazda")):
        rel_score += 4
        pros.append("Mecánica de alta fiabilidad")
    elif any(b in model_norm for b in ("kia", "hyundai", "dacia", "renault", "volkswagen", "seat", "skoda")):
        if "e-tech" in combined_text or "hibrid" in _norm(raw.fuel) or "dsg" in combined_text:
            rel_score += 2

    is_stellantis_hybrid_48v = (
        any(b in model_norm for b in ("peugeot", "citroen", "opel", "ds ", "jeep", "fiat"))
        and ("hybrid" in combined_text or "hibrid" in _norm(raw.fuel) or "edcs" in combined_text or "mhev" in combined_text)
        and ((raw.year or 2024) >= 2024 or "edcs" in combined_text)
    )

    if is_stellantis_hybrid_48v:
        rel_score += 1
        pros.append("Cadena de distribución (Gen 3 Hybrid eDCS6)")
    elif "puretech" in combined_text or (
        any(b in model_norm for b in ("peugeot", "citroen", "opel", "ds "))
        and re.search(r"\b1\.2\b", combined_text)
        and "gasolina" in _norm(raw.fuel or combined_text)
    ):
        rel_score -= 5
        has_critical_reliability_warning = True
        warnings.append("⚠️ Motor 1.2 PureTech (revisar historial de correa húmeda)")

    if "ecoblue" in combined_text and "ford" in model_norm:
        rel_score -= 3
        warnings.append("⚠️ Motor Ford EcoBlue: revisar correa de distribución húmeda")

    if "powershift" in combined_text or (
        "ford" in model_norm and "ecoboost" in combined_text and (raw.year or 2019) < 2020
    ):
        rel_score -= 4
        has_critical_reliability_warning = True
        warnings.append("⚠️ Revisar caja PowerShift / mantenimiento EcoBoost")

    if any(g in combined_text for g in ("cmp", "etg", "easytronic", "dualogic", "sensodrive", "senso drive")):
        rel_score -= 4
        has_critical_reliability_warning = True
        warnings.append("⚠️ Cambio manual pilotado (menos suave en cuestas)")

    if re.search(r"\b1\.5\s*blue-?hdi\b", combined_text) and (raw.year or 2020) <= 2022:
        rel_score -= 3
        warnings.append("⚠️ Motor 1.5 BlueHDi (2018–2022): confirmar cambio/campaña a cadena de levas reforzada de 8 mm")

    if re.search(r"\b1\.2\s*tce\b", combined_text) and (raw.year or 2016) <= 2018:
        rel_score -= 4
        has_critical_reliability_warning = True
        warnings.append("⚠️ Motor 1.2 TCe (2012–2018): riesgo conocido de consumo de aceite/cadena")

    if "nissan" in model_norm and ("cvt" in combined_text or "xtronic" in combined_text) and (raw.year or 2018) <= 2019:
        rel_score -= 2
        warnings.append("⚠️ Cambio CVT Jatco/Xtronic: exigir mantenimiento de aceite de caja cada 60.000 km")

    if ("opel" in model_norm and re.search(r"\b1\.4\b", combined_text)) or re.search(r"\b1\.3\s*tce\b", combined_text):
        rel_score += 1
        pros.append("Mecánica probada y fiable en este rango de precio")

    if is_mg3_hybrid:
        rel_score -= 2
        if (raw.year or 2025) <= 2025:
            has_critical_reliability_warning = True
            warnings.append("⚠️ Euro NCAP 2025: exigir comprobante de campaña gratuita de refuerzo del asiento (unidades previas a 08/2025)")

    rel_score = max(0, min(12, rel_score))

    # 6. UBICACION (0 - 8 pts)
    far_provinces = {
        "barcelona", "girona", "tarragona", "lleida", "guipuzcoa", "vizcaya", "alava",
        "a coruna", "pontevedra", "asturias", "cantabria", "navarra",
        "lugo", "orense", "ourense", "huesca",
    }
    prov_norm = _norm(raw.province or raw.city)
    if prov_norm == "baleares":
        loc_score = 0
        val_score = max(0, val_score - 4)
        warnings.append("🚢 Baleares: sumar ~600–900 € de transporte marítimo + difícil inspección")
    elif prov_norm in ("malaga", "cadiz"):
        loc_score = 8
        pros.append(f"Muy cerca ({raw.city or raw.province})")
    elif prov_norm in ("sevilla", "cordoba", "granada"):
        loc_score = 6
        pros.append(f"En Andalucía ({raw.province})")
    elif is_andalusia(raw.province, raw.city) or raw.seller_type == "compraventa":
        loc_score = 4
    elif prov_norm in far_provinces:
        loc_score = 1
        warnings.append("📍 Lejos de Setenil (~450–650 € extra en transporte/viaje + gestoría)")
        if effective_price >= 14600:
            warnings.append("💶 Puesto en Setenil superará los 15.000 € reales con transporte/viaje")
    else:
        loc_score = 2

    total_score = max(0, min(100, val_score + km_score + profile_score + eq_score + rel_score + loc_score))
    if is_ev:
        total_score = max(0, total_score - 12)
        has_critical_reliability_warning = True

    # Regla de excepcion (> 15.000 EUR o > 100.000 km)
    over_price = effective_price > settings.max_price_eur
    over_km = raw.km is not None and raw.km > settings.max_km
    is_exception = over_price or over_km
    reasons: list[str] = []
    if over_price:
        reasons.append(f"+{effective_price - settings.max_price_eur:,} € sobre 15.000 €".replace(",", "."))
    if over_km and raw.km is not None:
        reasons.append(f"+{raw.km - settings.max_km:,} km sobre 100.000 km".replace(",", "."))
    exception_reason = " · ".join(reasons)

    exception_worthy = False
    if is_exception:
        exception_worthy = (
            total_score >= settings.exception_min_score
            and not has_critical_reliability_warning
            and not raw.price_is_financed_only
        )

    breakdown = {
        "valor": val_score,
        "kilometraje": km_score,
        "perfil_uso": profile_score,
        "equipamiento": eq_score,
        "fiabilidad": rel_score,
        "ubicacion": loc_score,
    }

    # Puntuacion calibrada para seccion Presupuesto <= 10.000 EUR
    score_10k: int | None = None
    is_exception_10k = False
    exception_reason_10k = ""
    exception_worthy_10k = False
    if effective_price <= settings.budget10_exception_max_price_eur:
        if effective_price <= 7500:
            val10 = 18
        elif effective_price <= 8500:
            val10 = 16
        elif effective_price <= 9300:
            val10 = 14
        elif effective_price <= settings.budget10_max_price_eur:
            val10 = 12
        elif effective_price <= 10600:
            val10 = 8
        else:
            val10 = 5

        if raw.year:
            if raw.year >= 2020:
                val10 += 7
            elif raw.year >= 2018:
                val10 += 5
            elif raw.year >= 2016:
                val10 += 3
            elif raw.year >= 2014:
                val10 += 1

        if raw.is_super_deal or (raw.price_evaluation is not None and raw.price_evaluation <= 2):
            val10 += 3
        if raw.price_is_financed_only:
            val10 -= 6
        elif raw.source == "autoscout24" and raw.seller_type != "particular" and raw.price_cash is None:
            val10 -= 4
        elif has_no_financing_obligation(raw.description):
            val10 += 2
        if prov_norm == "baleares":
            val10 = max(0, val10 - 4)
        val10 = max(0, min(25, val10))

        score_10k = max(0, min(100, val10 + km_score + profile_score + eq_score + rel_score + loc_score))
        if is_ev:
            score_10k = max(0, score_10k - 12)

        fin_over_10k = raw.price_is_financed_only and int(round(effective_price * 1.12)) > settings.budget10_max_price_eur
        over_price_10k = effective_price > settings.budget10_max_price_eur or fin_over_10k
        is_exception_10k = over_price_10k or over_km
        reasons_10k: list[str] = []
        if effective_price > settings.budget10_max_price_eur:
            reasons_10k.append(f"+{effective_price - settings.budget10_max_price_eur:,} € sobre 10.000 €".replace(",", "."))
        elif fin_over_10k:
            reasons_10k.append("Contado estimado > 10.000 €")
        if over_km and raw.km is not None:
            reasons_10k.append(f"+{raw.km - settings.max_km:,} km sobre 100.000 km".replace(",", "."))
        exception_reason_10k = " · ".join(reasons_10k)
        exception_worthy_10k = (
            is_exception_10k
            and score_10k >= settings.budget10_exception_min_score
            and not has_critical_reliability_warning
            and not raw.price_is_financed_only
        )

    return ScoredListing(
        raw=raw,
        score=total_score,
        score_breakdown=breakdown,
        pros=pros[:8],
        warnings=warnings[:6],
        is_exception=is_exception,
        exception_reason=exception_reason,
        exception_worthy=exception_worthy,
        score_10k=score_10k,
        is_exception_10k=is_exception_10k,
        exception_reason_10k=exception_reason_10k,
        exception_worthy_10k=exception_worthy_10k,
    )
