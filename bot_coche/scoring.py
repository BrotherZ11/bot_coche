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
    "[anuncio_retirado]",
)

MICROCARS = (
    "twizy", "citroen ami", "topolino", "aixam", "ligier", "microcar",
    "chatenet", "casalini", "quadriciclo", "cuadriciclo", "sin carnet",
    "forza", "xmax", "tmax", "nmax", "pcx", "sh125", "sh300", "adv350",
    "nc750", "nc 750", "x-adv", "xadv", "africa twin", "v-strom", "cbr",
    "manillar", "punos calefactables", "punos calefactados", "top case", "maletas laterales",
    "vespa", "piaggio", "kymco", "scooter", "motocicleta", "ciclomotor",
    "buggy", "buguy", "quad", "atv", "utv", "autocaravana", "caravana",
    "remolque", "camion", "mirai", "hidrogeno", "pila de combustible",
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
    if raw.year and raw.year >= 2017 and effective_price < 5500:
        return True
    if raw.year and raw.year >= 2024 and effective_price < 9500:
        return True
    # Rechazar anuncios gancho/errata con kilometraje casi cero en coches antiguos/baratos
    if raw.km is not None and raw.km <= 50 and raw.year is not None and raw.year <= 2023 and effective_price < 9000:
        return True
    return False


def _is_stellantis_hybrid_48v(model_norm: str, fuel_norm: str, combined_text: str, year: int | None) -> bool:
    """True para la nueva familia Hybrid 48V Gen 3 con cadena y caja e-DCS6/e-DCT (2024+)."""
    is_stellantis = any(
        b in model_norm for b in ("peugeot", "citroen", "opel", "ds ", "ds3", "ds4", "ds7", "jeep", "fiat")
    )
    if not is_stellantis:
        return False
    has_hybrid_marker = (
        "hybrid" in combined_text
        or "hibrid" in fuel_norm
        or "mhev" in combined_text
        or "48v" in combined_text
        or bool(re.search(r"\be-?dc[st]6?\b", combined_text))
    )
    if not has_hybrid_marker:
        return False
    has_edcs = bool(re.search(r"\be-?dc[st]6?\b", combined_text))
    is_old_puretech_at = "puretech" in combined_text and bool(re.search(r"\beat[68]\b", combined_text))
    if is_old_puretech_at:
        return False
    return (year or 2024) >= 2024 or has_edcs


def check_mechanical_reliability(raw: RawListing) -> str | None:
    """Auditoria mecanica previa: rechaza de raiz motores/cajas con fallos cronicos graves."""
    model_norm = _norm(f"{raw.make} {raw.model} {raw.title}")
    fuel_norm = _norm(raw.fuel)
    combined_text = _norm(f"{raw.make} {raw.model} {raw.version} {raw.title} {raw.description}")
    yr = raw.year

    # 1. Stellantis / PSA 1.2 PureTech (correa de distribucion banada en aceite)
    is_gen3_chain = _is_stellantis_hybrid_48v(model_norm, fuel_norm, combined_text, yr)
    if not is_gen3_chain:
        if "puretech" in combined_text or "pure tech" in combined_text:
            return "Descartado por fiabilidad: familia motor 1.2 PureTech (correa de distribución bañada en aceite con desgaste prematuro)."

        is_psa_brand = any(b in model_norm for b in ("peugeot", "citroen")) or bool(
            re.search(r"\bds\s*[347]\b|\bds\s+", model_norm)
        )
        non_petrol_marker = any(
            k in combined_text for k in ("diesel", "hdi", "hybrid", "hibrid", "electric", "phev", "enchufable")
        )
        is_petrol_or_unknown = fuel_norm == "gasolina" or (not fuel_norm and not non_petrol_marker)
        if is_psa_brand and is_petrol_or_unknown:
            has_12 = bool(re.search(r"\b1\.2\b|\b1199\b", combined_text))
            has_psa_12_model = bool(
                re.search(
                    r"\b(?:208|2008|308|3008|5008|508|c3|c4|cactus|aircross|ds\s*3|ds\s*4|ds\s*7|rifter|berlingo)\b",
                    model_norm,
                )
            )
            explicit_other_disp = bool(re.search(r"\b(?:1\.4|1\.6|2\.0)\b", combined_text)) or (raw.power_hp or 0) >= 160
            if has_12 or (has_psa_12_model and (yr or 2018) >= 2014 and not explicit_other_disp):
                return "Descartado por fiabilidad: familia motor PSA 1.2 PureTech (correa de distribución bañada en aceite)."

        is_opel_petrol = "opel" in model_norm and (
            fuel_norm == "gasolina"
            or (
                not fuel_norm
                and not any(k in combined_text for k in ("diesel", "cdti", "hybrid", "hibrid", "electric", "e-dct", "edct", "glp"))
            )
        )
        if is_opel_petrol:
            has_opel_12 = bool(re.search(r"\b1\.2\s*t?\b|\b74\s*kw\b|\b96\s*kw\b", combined_text))
            has_psa_opel_suv = bool(
                re.search(r"\b(?:crossland|mokka|grandland)\b", model_norm)
                and (yr or 2020) >= 2018
                and not re.search(r"\b(?:1\.4|1\.5|1\.6)\b", combined_text)
            )
            has_corsa_f = "corsa" in model_norm and (yr or 2020) >= 2020 and not re.search(r"\b1\.4\b", combined_text)
            if has_opel_12 or has_psa_opel_suv or has_corsa_f:
                return "Descartado por fiabilidad: motor Opel/PSA 1.2T PureTech (correa de distribución bañada en aceite)."

    # 2. Ford PowerShift, EcoBlue y EcoBoost <2020
    if re.search(r"\b(?:powershift|dps6)\b", combined_text):
        return "Descartado por fiabilidad: caja automática Ford PowerShift (alto índice de averías de embrague y módulo TCM)."
    if "ford" in model_norm and "ecoblue" in combined_text:
        return "Descartado por fiabilidad: motor Ford EcoBlue (correa de distribución bañada en aceite)."
    if "ford" in model_norm and "ecoboost" in combined_text and (yr or 2019) < 2020:
        return "Descartado por fiabilidad: motor Ford EcoBoost anterior a 2020 (correa de distribución bañada en aceite)."

    # 3. Stellantis 1.5 BlueHDi (2018-2022)
    if re.search(r"\b(?:1\.5\s*(?:blue-?hdi|hdi)|blue-?hdi\s*130)\b", combined_text) and (yr or 2020) <= 2022:
        return "Descartado por fiabilidad: motor 1.5 BlueHDi (2018–2022, riesgo de rotura de cadena de levas de 7 mm y depósito AdBlue)."

    # 4. Renault / Nissan / Dacia 1.2 TCe (2012-2018)
    is_12_tce_explicit = bool(re.search(r"\b1\.2\s*tce\b", combined_text)) and (yr or 2016) <= 2018
    is_renault_tce_old_hp = (
        any(b in model_norm for b in ("renault", "dacia", "nissan"))
        and "tce" in combined_text
        and bool(re.search(r"\b(?:115|120|130)\b", combined_text))
        and (yr or 2016) <= 2018
        and not bool(re.search(r"\b1\.3\b", combined_text))
    )
    if is_12_tce_explicit or is_renault_tce_old_hp:
        return "Descartado por fiabilidad: motor 1.2 TCe (2012–2018, consumo excesivo de aceite y fallos de cadena)."

    # 5. Cajas manuales pilotadas / robotizadas monomembrana
    if re.search(
        r"\b(?:cmp|etg5?|etg6|easytronic|mta|easy[\-\s]?r|dualogic|sensodrive|senso\s+drive|mmt|asg|selespeed|quickshift|2-tronic|bmp6)\b",
        combined_text,
    ):
        return "Descartado por fiabilidad/confort: cambio manual pilotado robotizado (brusco en cuestas de Setenil/Ronda y averías de actuador)."
    if ("cactus" in model_norm and fuel_norm == "diesel" and (yr or 2016) <= 2018) or (
        "dacia" in model_norm and re.search(r"\b(?:0\.9|tce\s*90)\b", combined_text) and (yr or 2018) <= 2020
    ):
        return "Descartado por fiabilidad/confort: versión comercializada únicamente con cambio robotizado (ETG6 / Easy-R)."

    # Fiat 500/500L/Panda/Punto automaticos = Dualogic; PSA pequenos 1.6 HDi hasta 2014 = ETG6/EGC
    if re.search(r"\bfiat\s+(?:500l?|panda|punto)\b", model_norm) and "electric" not in fuel_norm:
        return "Descartado por fiabilidad/confort: automático Fiat Dualogic (cambio manual robotizado)."
    if (
        re.search(r"\b(?:peugeot\s+(?:208|2008)|citroen\s+(?:c3|c4)|ds\s*3)\b", model_norm)
        and fuel_norm == "diesel"
        and (yr or 2016) <= 2014
    ):
        return "Descartado por fiabilidad/confort: PSA diésel pequeño hasta 2014, solo con cambio pilotado (ETG6/EGC)."

    # 6. Nissan CVT Jatco / Xtronic (<=2019)
    is_nissan_petrol_cvt = "nissan" in model_norm and (yr or 2018) <= 2019 and (
        bool(re.search(r"\b(?:cvt|xtronic)\b", combined_text))
        or (bool(re.search(r"\b(?:juke|micra|qashqai|pulsar|note)\b", model_norm)) and fuel_norm == "gasolina")
    )
    if is_nissan_petrol_cvt:
        return "Descartado por fiabilidad: cambio CVT Jatco/Xtronic anterior a 2020 (alta tasa de averías costosas)."

    # 7. Prince 1.6 THP / 1.6 VTi (EP6 <=2016) y DSG seco temprano (<=2015)
    if re.search(r"\b1\.6\s*(?:thp|vti)\b", combined_text) and (yr or 2015) <= 2016:
        return "Descartado por fiabilidad: motor 1.6 THP/VTi (EP6 ≤2016, fallos de cadena de distribución y consumo de aceite)."
    if any(b in model_norm for b in ("volkswagen", "vw ", "seat", "skoda", "audi")) and re.search(
        r"\b(?:dsg|s-?tronic)\b", combined_text
    ) and (yr or 2015) <= 2015:
        return "Descartado por fiabilidad: caja DSG seca de primera generación (≤2015, fallos de mecatrónica)."

    return None


def is_robotized_gearbox(raw: RawListing) -> bool:
    """Cambio pilotado de un embrague: es automatico, pero da tirones al arrancar en cuesta."""
    model_norm = _norm(f"{raw.make} {raw.model} {raw.title}")
    text = _norm(f"{raw.model} {raw.version} {raw.title}")
    year = raw.year or 2020
    if re.search(r"\b(?:amt|ags|x-?shift|robotizado|pilotado)\b", text):
        return True
    if re.search(r"\bopel\s+karl\b", model_norm):
        return True
    if re.search(r"\b(?:picanto|i10)\b", model_norm) and year >= 2020:
        return True
    if "aygo" in model_norm and not re.search(r"aygo\s*x", model_norm):
        return True
    return bool(re.search(r"\b(?:vw|volkswagen)\s+up\b|\bcitigo\b|\bseat\s+mii\b", model_norm)) and "electric" not in _norm(raw.fuel)


def score_listing(raw: RawListing, settings: Settings) -> ScoredListing | None:
    """Evalua un anuncio. Retorna None si incumple filtros duros."""
    effective_price = raw.effective_price or raw.price_cash or raw.price_listed or raw.price_financed
    if effective_price is None or effective_price > settings.exception_max_price_eur:
        return None
    desc_norm = _norm(raw.description)
    if raw.year and raw.km == raw.year:
        m_real_km = re.search(r"\b(\d{1,3}(?:[.\s]\d{3})+|\d{5,6})\s*kms?\b", desc_norm)
        if m_real_km:
            parsed_real_km = int(re.sub(r"[^\d]", "", m_real_km.group(1)))
            if parsed_real_km >= 1000:
                raw.km = parsed_real_km
    if raw.km is not None and 50 <= raw.km <= 999 and raw.year is not None and raw.year <= 2024:
        # En Wallapop/AutoScout muchos particulares ponen "140 km" en vez de "140.000 km"
        raw.km = raw.km * 1000
    if raw.km is not None and raw.km < 50 and raw.year is not None and raw.year <= 2023:
        return None
    if raw.km is not None and raw.km > settings.exception_max_km:
        return None
    if raw.year is not None and raw.year < settings.min_year:
        return None
    for m_km in re.finditer(r"\b(\d{2,3})[.\s](\d{3})\s*kms?\b", desc_norm):
        real_km = int(f"{m_km.group(1)}{m_km.group(2)}")
        if settings.exception_max_km < real_km < 900000:
            return None
    for m_yr in re.finditer(r"\ba[nñ]o\s+(?:de\s+fabricaci[oó]n\s*[:\-]?\s*)?(199\d|20[0-2]\d)\b", desc_norm):
        if int(m_yr.group(1)) < settings.min_year:
            return None
    if _is_manual_rejected(raw) or _is_damaged(raw) or _is_microcar_or_hook(raw, effective_price):
        return None
    if check_mechanical_reliability(raw) is not None:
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
        pros.append("💵 Precio al contado confirmado")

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

    if re.search(r"\b(?:gnc|tgi|g-tec|gas\s+natural)\b", combined_text):
        dgt_score -= 3
        warnings.append("⛽ Va con gas natural (GNC): mira si tienes gasinera cerca; los depósitos pasan inspección")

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
    is_stellantis_hybrid_48v = _is_stellantis_hybrid_48v(model_norm, _norm(raw.fuel), combined_text, raw.year)

    if is_toyota_hybrid or any(b in model_norm for b in ("toyota", "lexus")):
        rel_score += 5
        pros.append("🛡️ Fiabilidad verificada: Híbrido / mecánica Toyota-Lexus")
    elif any(b in model_norm for b in ("honda", "suzuki", "mazda")):
        rel_score += 4
        pros.append("🛡️ Fiabilidad verificada: Mecánica japonesa")
    elif any(b in model_norm for b in ("kia", "hyundai")):
        rel_score += 3 if ("hibrid" in _norm(raw.fuel) or "hybrid" in combined_text or "dct" in combined_text) else 2
        pros.append("🛡️ Fiabilidad verificada: Hyundai / Kia")
    elif is_stellantis_hybrid_48v:
        rel_score += 2
        pros.append("🛡️ Fiabilidad verificada: Cadena de distribución Gen 3 (eDCS6 / eDCT)")
    elif ("opel" in model_norm and re.search(r"\b1\.4\b", combined_text)) or re.search(
        r"\b(?:1\.3\s*tce|1\.5\s*dci)\b", combined_text
    ):
        rel_score += 2
        pros.append("🛡️ Fiabilidad verificada: Mecánica probada (Opel 1.4 / 1.3 TCe / 1.5 dCi)")
    elif any(b in model_norm for b in ("volkswagen", "seat", "skoda", "audi")) and (raw.year or 2016) >= 2016:
        rel_score += 2
        pros.append("🛡️ Fiabilidad verificada: Grupo VAG (2016+)")
    elif any(b in model_norm for b in ("dacia", "renault")) and ("e-tech" in combined_text or "hibrid" in _norm(raw.fuel)):
        rel_score += 2
        pros.append("🛡️ Fiabilidad verificada: Renault / Dacia E-Tech")
    else:
        pros.append("🛡️ Auditoría mecánica superada")

    if is_mg3_hybrid:
        rel_score -= 2
        if (raw.year or 2025) <= 2025:
            has_critical_reliability_warning = True
            warnings.append("⚠️ Euro NCAP 2025: exigir comprobante de campaña gratuita de refuerzo del asiento (unidades previas a 08/2025)")

    if is_robotized_gearbox(raw):
        rel_score = min(rel_score, 9) - 6
        warnings.insert(0, "⚙️ Cambio robotizado (AMT): da tirones en cuesta; pruébalo antes de decidir")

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
