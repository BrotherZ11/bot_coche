"""Utilidades compartidas de parsing, normalizacion y deteccion de equipamiento."""

from __future__ import annotations

from datetime import date
import re
import unicodedata
from typing import Iterable

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
}

ANDALUSIA_PROVINCES = {
    "malaga",
    "cadiz",
    "sevilla",
    "cordoba",
    "granada",
    "huelva",
    "jaen",
    "almeria",
}

ZIP_PREFIX_TO_PROVINCE = {
    "04": "Almería",
    "11": "Cádiz",
    "14": "Córdoba",
    "18": "Granada",
    "21": "Huelva",
    "23": "Jaén",
    "29": "Málaga",
    "41": "Sevilla",
    "28": "Madrid",
    "08": "Barcelona",
    "46": "Valencia",
    "03": "Alicante",
    "30": "Murcia",
    "50": "Zaragoza",
    "48": "Vizcaya",
    "06": "Badajoz",
    "10": "Cáceres",
    "13": "Ciudad Real",
    "45": "Toledo",
    "15": "A Coruña",
    "36": "Pontevedra",
    "33": "Asturias",
    "39": "Cantabria",
    "47": "Valladolid",
    "37": "Salamanca",
    "24": "León",
    "09": "Burgos",
    "20": "Guipúzcoa",
    "01": "Álava",
    "31": "Navarra",
    "26": "La Rioja",
    "12": "Castellón",
    "43": "Tarragona",
    "17": "Girona",
    "25": "Lleida",
    "07": "Baleares",
    "35": "Las Palmas",
    "38": "Santa Cruz de Tenerife",
}

CITY_TO_PROVINCE = {
    "setenil": "Cádiz",
    "ronda": "Málaga",
    "marbella": "Málaga",
    "estepona": "Málaga",
    "fuengirola": "Málaga",
    "mijas": "Málaga",
    "torremolinos": "Málaga",
    "benalmadena": "Málaga",
    "antequera": "Málaga",
    "velez-malaga": "Málaga",
    "malaga": "Málaga",
    "jerez": "Cádiz",
    "algeciras": "Cádiz",
    "chiclana": "Cádiz",
    "san fernando": "Cádiz",
    "cadiz": "Cádiz",
    "dos hermanas": "Sevilla",
    "alcala de guadaira": "Sevilla",
    "utrera": "Sevilla",
    "sevilla": "Sevilla",
    "cordoba": "Córdoba",
    "granada": "Granada",
    "madrid": "Madrid",
    "barcelona": "Barcelona",
    "valencia": "Valencia",
    "alicante": "Alicante",
    "murcia": "Murcia",
    "zaragoza": "Zaragoza",
}

CAMERA_PATTERNS = [
    r"\bc[aá]mara\s*(?:de\s*)?(?:visi[oó]n\s*)?(?:trasera|marcha\s*atr[aá]s|aparcamiento|360|perimetral|parking)?\b",
    r"\bpark\s*assist\b",
    r"\bvisi[oó]n\s*360\b",
    r"\brear\s*(?:view\s*)?camera\b",
]

SCREEN_PATTERNS = [
    r"\bpantalla\s*(?:t[aá]ctil|multimedia|central|grande|navegador)?\b",
    r"\bapple\s*carplay\b",
    r"\bcar\s*play\b",
    r"\bandroid\s*auto\b",
    r"\bapp-?connect\b",
    r"\bfull\s*link\b",
    r"\bmirror\s*link\b",
    r"\bsmartlink\b",
    r"\bvirtual\s*cockpit\b",
    r"\bnavegador\b",
    r"\bgps\b",
    r"\bbluetooth\b.*\bpantalla\b",
]

SENSOR_PATTERNS = [
    r"\bsensores?\s*(?:de\s*)?(?:aparcamiento|parking|traseros?|delanteros?)\b",
    r"\bparktronic\b",
    r"\bpdc\b",
    r"\bayuda\s*(?:al\s*)?aparcamiento\b",
]


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_province(city: str = "", province: str = "", zip_code: str = "") -> str:
    all_provs = {strip_accents(v).lower(): v for v in ZIP_PREFIX_TO_PROVINCE.values()}
    for candidate in (province, city):
        low = strip_accents(candidate).lower().strip()
        if not low:
            continue
        for key, canonical in CITY_TO_PROVINCE.items():
            if re.search(rf"\b{re.escape(key)}\b", low):
                return canonical
        for prov in ANDALUSIA_PROVINCES:
            if re.search(rf"\b{re.escape(prov)}\b", low):
                return CITY_TO_PROVINCE.get(prov, candidate.strip().title())
        for prov_key, canonical in sorted(all_provs.items(), key=lambda x: len(x[0]), reverse=True):
            if prov_key == "leon" and "seat" in low:
                continue
            if re.search(rf"\b{re.escape(prov_key)}\b", low):
                return canonical

    zip_clean = re.sub(r"\D", "", zip_code or "")
    if len(zip_clean) >= 2:
        pref = zip_clean[:2]
        if pref in ZIP_PREFIX_TO_PROVINCE:
            return ZIP_PREFIX_TO_PROVINCE[pref]

    raw_fallback = (province or city or "").strip()
    if len(raw_fallback) > 45:
        return ""
    return raw_fallback.title()


def is_andalusia(province: str = "", city: str = "") -> bool:
    norm = strip_accents(normalize_province(city=city, province=province)).lower()
    return norm in ANDALUSIA_PROVINCES


def parse_price_strict_eur(value: object) -> int | None:
    """Extrae solo precios acompañados explicitamente de simbolo € o EUR."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        val = int(round(value))
        return val if val > 0 else None
    text = re.sub(r"[,\.]00\b", "", str(value))
    eur_patterns = (
        r"(\d{1,3}(?:[.\s]\d{3})+|\d{3,6})\s*(?:€|eur\b)",
        r"(?<!\d)(?:€|eur)\s*(\d{1,3}(?:[.\s]\d{3})+|\d{3,6})",
    )
    for pat in eur_patterns:
        m_eur = re.search(pat, text, re.I)
        if m_eur:
            digits = re.sub(r"[^\d]", "", m_eur.group(1))
            try:
                val = int(digits)
                if val > 0:
                    return val
            except ValueError:
                pass
    return None


def parse_price(value: object) -> int | None:
    strict = parse_price_strict_eur(value)
    if strict is not None:
        return strict
    if value is None or isinstance(value, (int, float)):
        return None
    text = re.sub(r"[,\.]00\b", "", str(value))
    m = re.search(r"(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})", text)
    if not m:
        return None
    digits = re.sub(r"[^\d]", "", m.group(1))
    try:
        val = int(digits)
        return val if val > 0 else None
    except ValueError:
        return None


def parse_km(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        val = int(round(value))
        return val if val >= 0 else None
    text = str(value)
    m = re.search(r"(\d{1,3}(?:[.\s]\d{3})+|\d{1,6})\s*(?:km|kms|kil[oó]metros)?", text, re.I)
    if not m:
        return None
    digits = re.sub(r"[^\d]", "", m.group(1))
    try:
        return int(digits)
    except ValueError:
        return None


def parse_year(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value if 1995 <= value <= date.today().year + 1 else None

    cleaned = strip_accents(str(value)).lower()
    cleaned = re.sub(r"\b(?:peugeot\s+|e-)2008\b", " ", cleaned)
    cleaned = re.sub(
        r"\b2008\s+(?:puretech|bluehdi|blue-hdi|allure|active|gt|style|hybrid|electric|eat[68]|s&s|suv|de\s+segunda\s+mano)\b",
        " ",
        cleaned,
    )
    cleaned = re.sub(r"\bhasta\s+(?:[a-z]+\s+de\s+)?20[2-3]\d\b", " ", cleaned)
    cleaned = re.sub(r"\b2000\s*(?:cc|cm3|c\.c\.)\b", " ", cleaned)

    for pat in (
        r"\b(?:0?[1-9]|1[0-2])/(199\d|20[0-2]\d)\b",
        r"\b(?:ano|matriculacion)\s*[:\-]?\s*(?:[01]?\d/)?(199\d|20[0-2]\d)\b",
        r"\b(199\d|20[0-2]\d)\s+\d{1,3}(?:[.\s]\d{3})+\s*kms?\b",
        r"\b(199\d|20[0-2]\d)\b",
    ):
        for m in re.finditer(pat, cleaned):
            yr = int(m.group(1))
            if 1995 <= yr <= date.today().year + 1:
                return yr
    return None


def parse_hp(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        val = int(round(value))
        return val if 30 <= val <= 900 else None
    text = str(value)
    m = re.search(r"\b(\d{2,3})\s*(?:cv|hp|ch)\b", text, re.I)
    if m:
        val = int(m.group(1))
        return val if 30 <= val <= 900 else None
    m_kw = re.search(r"\b(\d{2,3})\s*kw\b", text, re.I)
    if m_kw:
        return int(round(int(m_kw.group(1)) * 1.3596))
    return None


KNOWN_FINANCING_DEALERS = (
    "ocasionplus",
    "flexicar",
    "clicars",
    "hrmotor",
    "hr motor",
    "driveris",
    "spoticar",
    "canalcar",
    "yamovil",
)

NO_FINANCING_OBLIGATION_MARKERS = (
    "no esta vinculado a ninguna obligacion de financiacion",
    "sin obligacion de financiar",
    "sin necesidad de financiar",
    "mismo precio al contado",
    "precio unico al contado",
    "no sujeto a financiacion",
)


def has_no_financing_obligation(text: str) -> bool:
    low = strip_accents(text or "").lower()
    return any(m in low for m in NO_FINANCING_OBLIGATION_MARKERS)


def has_explicit_cash_mention(text: str) -> bool:
    low = strip_accents(text or "").lower()
    if has_no_financing_obligation(low):
        return True
    return bool(re.search(r"\b(?:al\s*)?contado\b|\bsin\s*financiar\b", low))


def is_manual_car(
    title: str,
    version: str = "",
    transmission: str = "",
    description: str = "",
) -> bool:
    """Detecta de forma estricta si un anuncio corresponde a un coche manual."""
    t_norm = strip_accents(transmission or "").lower().strip()
    if t_norm and ("manual" in t_norm and "auto" not in t_norm):
        return True

    # Limpiar menciones inocuas en descripciones de coches automaticos
    innocuous = (
        r"\bmodo\s+manual\b",
        r"\bsecuencial\s+manual\b",
        r"\bcambio\s+manual\s+con\s+levas\b",
        r"\bmanual\s+de\s+(?:usuario|instrucciones|propietario|servicio)\b",
        r"\blibro\s+manual\b",
        r"\bfreno\s+(?:de\s+mano\s+)?manual\b",
        r"\baire\s+acondicionado\s+manual\b",
        r"\bclimatizador\s+manual\b",
        r"\basientos?\s+manual(?:es)?\b",
        r"\bregulaci[oó]n\s+manual\b",
        r"\bport[oó]n\s+manual\b",
    )
    tv_norm = strip_accents(f"{title} {version}").lower()
    if re.search(r"\bmg\s+zs\b.*\b1\.5\s*vti", tv_norm):
        return True
    desc_clean = strip_accents(description or "").lower()
    for pat in innocuous:
        desc_clean = re.sub(pat, " ", desc_clean)

    auto_markers = (
        r"\b(?:cambio\s+automatico|transmision\s+automatica|automatic[oa]|dsg\d?|dct|cvt|e-cvt|"
        r"eat[68]|tiptronic|s-?tronic|7g-?dct|steptronic|edcs\d?|powershift|multitronic|"
        r"e-tech|hybrid\+?|hibrido|100%\s*electrico|vehiculo\s+electrico)\b"
    )
    if re.search(r"\b(?:[56]\s*)?mt\b", tv_norm) and not re.search(auto_markers, tv_norm):
        return True
    if (
        re.search(r"\bmg\s*3\b", tv_norm)
        and re.search(r"\b1\.5\b", tv_norm)
        and not re.search(r"\b(?:hybrid|hibrid|hev|auto|automatic|cvt)\b", f"{tv_norm} {desc_clean}")
    ):
        return True
    if re.search(r"\bmanual\b", tv_norm) and not re.search(auto_markers, tv_norm):
        return True

    combined = f"{tv_norm} {desc_clean}"
    explicit_manual_pats = (
        r"\bcambio\s+manual\b",
        r"\btransmision\s+manual\b",
        r"\bcaja\s+(?:de\s+cambios\s+)?manual\b",
        r"\bmanual\s+de\s+[56]\s*(?:vel(?:ocidades)?|marchas)\b",
        r"\b[56]\s*(?:velocidades|marchas)\s+manual\b",
        r"\bversion\s+manual\b",
    )
    if any(re.search(p, combined) for p in explicit_manual_pats):
        # Si en titulo/version no confirma caja automatica real, rechazar
        if not re.search(
            r"\b(?:dsg\d?|dct|cvt|e-cvt|eat[68]|tiptronic|s-?tronic|7g-?dct|steptronic|edcs\d?|cambio\s+automatico|transmision\s+automatica)\b",
            tv_norm,
        ):
            return True

    # Si dice "6 velocidades" / "5 velocidades" en titulo/descripcion sin ningun marcador de automatico real
    if re.search(r"\b[56]\s*(?:velocidades|marchas)\b", combined) and not re.search(auto_markers, combined):
        return True

    return False


def is_explicitly_automatic_text(text: str) -> bool:
    """Detecta transmision automatica real ignorando extras como luces/clima/freno automatico."""
    low = strip_accents(text or "").lower()
    noise_phrases = (
        r"encendido\s+automatic[oa]",
        r"luces\s+automatic[oa]s?",
        r"cambio\s+de\s+luces\s+automatico",
        r"climatizador\s+automatic[oa]",
        r"clima\s+automatic[oa]",
        r"freno\s+(?:de\s+)?(?:mano|estacionamiento)\s+automatic[oa]",
        r"limpiaparabrisas\s+automatic[oa]",
        r"sensor\s+de\s+lluvia\s+automatic[oa]",
        r"start\s*/?\s*stop\s+automatic[oa]",
        r"porton\s+automatic[oa]",
    )
    cleaned = low
    for npat in noise_phrases:
        cleaned = re.sub(npat, " ", cleaned)

    if re.search(r"\bcambio\s+manual\b|\btransmision\s+manual\b|\b[56]\s*velocidades\b|\bmanual\b", cleaned):
        if not re.search(
            r"\b(?:cambio\s+automatico|transmision\s+automatica|automatic[oa]|dsg|dct|cvt|e-cvt|eat[68]|tiptronic|s-?tronic|7g-?dct|steptronic)\b",
            cleaned,
        ):
            return False

    return bool(
        re.search(
            r"\b(?:cambio\s+automatico|transmision\s+automatica|automatic[oa]|dsg\d?|dct|cvt|e-cvt|eat[68]|tiptronic|s-?tronic|7g-?dct|steptronic|e-tech|hybrid\+?|hibrido\s+enchufable|100%\s*electrico)\b",
            cleaned,
        )
    )


def looks_like_financed_price(
    listed_price: int | None, seller_name: str = "", description: str = ""
) -> bool:
    """Detecta precios sospechosos de ser solo oferta financiada sin contado confirmado."""
    if not listed_price:
        return False
    low_seller = strip_accents(seller_name or "").lower()
    low_desc = strip_accents(description or "").lower()
    if has_no_financing_obligation(low_desc):
        return False
    if any(d in low_seller for d in KNOWN_FINANCING_DEALERS):
        return True
    # OcasionPlus/similares suelen publicar descuentos exactos del 10% con precios acabados en digitos atipicos (ej. 14.864, 13.773, 15.364)
    if listed_price > 8000 and (listed_price % 10) not in (0, 5, 9):
        return True
    return False


_DAMAGED_KEYWORDS = (
    "averiado", "averiada", "averia grave", "con averia", "tiene averia", "siniestro", "siniestrado",
    "para piezas", "despiece", "no arranca", "golpe frontal", "golpe trasero", "caja rota",
    "cambio roto", "motor roto", "culata", "inundado", "inundacion", "se inundo",
    "dana", "accidentado", "para reparar", "a reparar", "no da contacto",
    "siniestradosyaveriados", "peritacion", "autoventa a profesionales",
    "venta a profesionales", "solo profesionales", "airbag saltado",
    "airbags saltados", "chasis doblado", "desguace", "[averiado/siniestro]",
    "[anuncio_retirado]", "recuperado de robo", "solo exportacion", "para exportacion",
    "fallo motor", "fallo caja", "fallo cambio", "fallo bateria", "bateria degradada",
)

_DAMAGED_PATTERNS = (
    r"\brob(?:ad[oa]|aron)\b",
    r"\b(?:con|tiene|por|carga\s+de)\s+embargo\b",
    r"\bembargad[oa]\b",
    r"\breserva\s+de\s+dominio\b",
    r"\b(?:da|con|pega)\s+tirones\b|\btirones\s+en\b",
)

_BENIGN_DAMAGE_PATTERNS = (
    r"\bseguro\s+(?:de\s+)?(?:credito\s+y\s+)?siniestro\b",
    r"\b(?:cobertura|garantia|poliza|proteccion|asistencia)\s+(?:ante|por|de|en\s+caso\s+de)\s+(?:averia|siniestro|dano)s?\b",
    r"\b(?:sin|libre\s+de|cero|0|ningun)\s+(?:[a-z]+\s+){0,2}(?:golpes?|siniestros?|averias?|danos?|accidentes?|tirones?|fallos?)(?:\s+(?:estructurales?|ni\s+(?:siniestros?|averias?|golpes?|danos?|accidentes?)))*\b",
    r"\b(?:sin|libre\s+de|cancelacion\s+de)\s+(?:cargas?\s+(?:ni|o)\s+)?(?:embargos?|reserva\s+de\s+dominio)\b",
    r"\bno\s+(?:ha\s+sufrido|tiene)\s+(?:ningun\s+)?(?:siniestro|golpe|accidente|averia)\b",
)


def has_salvage_or_damage_text(text: str) -> bool:
    """Detecta averia grave/siniestro real ignorando seguros de financiacion y frases negadas."""
    cleaned = strip_accents(text or "").lower()
    for pat in _BENIGN_DAMAGE_PATTERNS:
        cleaned = re.sub(pat, " ", cleaned)
    if any(kw in cleaned for kw in _DAMAGED_KEYWORDS):
        return True
    return any(re.search(pat, cleaned) for pat in _DAMAGED_PATTERNS)


def extract_cash_and_financed_prices(
    text: str, listed_price: int | None = None
) -> tuple[int | None, int | None, int | None, bool]:
    """Separa precio al contado vs financiado en textos espanoles.

    Retorna: (price_cash, price_financed, effective_price, price_is_financed_only)
    """
    low = (text or "").lower()
    cash: int | None = None
    financed: int | None = None

    cash_patterns = [
        r"(?:precio\s*(?:pago\s*)?|p\.?v\.?p\.?\s*)(?:al\s*)?contado(?:\s+(?:actual|hoy|oferta|final|desde))?\s*[:\-|\s]*(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?",
        r"(?:al\s*)?contado(?:\s+(?:actual|hoy|oferta|final|desde))?\s*[:\-|\s]*(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?",
        r"sin\s*financiar\s*[:\-|\s]*(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?",
        r"(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?\s*[:\-|\s]*(?:precio\s*)?(?:al\s*)?contado(?!\s*(?:actual|hoy|oferta|final|desde|[:\-]?\s*\d))",
    ]
    fin_patterns = [
        r"(?:precio\s*)?(?:alternativo\s*)?(?:oferta\s*)?(?:de\s*)?financiaci[oó]n(?:\s*100%)?(?:\s+desde)?\s*[:\-|\s]*(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?",
        r"(?:precio\s*)?(?:oferta\s*)?financiado(?:\s*100%)?(?:\s+desde)?\s*[:\-|\s]*(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?",
        r"sujet[oa]\s*a\s*financiaci[oó]n(?:\s*100%)?(?:\s+desde)?\s*[:\-|\s]*(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?",
        r"financiando(?:\s*el\s*100%)?\s*[:\-|\s]*(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?",
        r"precio\s*con\s*financiaci[oó]n\s*[:\-|\s]*(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?",
        r"(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?\s*[:\-|\s]*(?:precio\s*)?financiado(?!\s*(?:desde|100%|[:\-]?\s*\d))",
    ]

    for pat in cash_patterns:
        m = re.search(pat, low, re.I)
        if m:
            p = parse_price(m.group(1))
            if p and p >= 2000:
                cash = p
                break

    for pat in fin_patterns:
        m = re.search(pat, low, re.I)
        if m:
            p = parse_price(m.group(1))
            if p and p >= 2000:
                financed = p
                break

    if cash is not None and financed is None:
        m_of = re.search(r"\ben\s+oferta\s*[:\-|\s]*(\d{1,3}(?:[.\s]\d{3})+|\d{4,6})\s*(?:€|euros?\b|eur\b)?", low, re.I)
        if m_of:
            p_of = parse_price(m_of.group(1))
            if p_of and 2000 <= p_of < cash:
                financed = p_of

    financed_only_markers = any(
        k in low
        for k in (
            "sujeto a financiaci",
            "sujeta a financiaci",
            "precio financiado",
            "financiando con nosotros",
            "financiando el 100%",
            "oferta financiado",
            "oferta de financiacion",
            "obligatorio financiar",
        )
    )

    if cash is not None:
        return cash, financed, cash, False

    if has_no_financing_obligation(low) and listed_price:
        return listed_price, None, listed_price, False

    if financed is not None and listed_price and listed_price > financed:
        return listed_price, financed, listed_price, False

    if financed is not None and (listed_price is None or abs(listed_price - financed) < 100):
        return None, financed, financed, True

    if listed_price and financed_only_markers and financed is None:
        return None, listed_price, listed_price, True

    return listed_price, financed, listed_price, False


def detect_equipment(text: str) -> tuple[bool, bool, bool, list[str]]:
    """Detecta camara trasera/360, pantalla/CarPlay/Android Auto y sensores."""
    low = (text or "").lower()
    has_camera = any(re.search(p, low, re.I) for p in CAMERA_PATTERNS)
    has_screen = any(re.search(p, low, re.I) for p in SCREEN_PATTERNS)
    has_sensors = any(re.search(p, low, re.I) for p in SENSOR_PATTERNS)

    tags: list[str] = []
    if has_camera:
        tags.append("Cámara")
    if has_screen:
        if "carplay" in low or "car play" in low:
            tags.append("CarPlay")
        if "android auto" in low:
            tags.append("Android Auto")
        if not any(t in tags for t in ("CarPlay", "Android Auto")):
            tags.append("Pantalla")
        elif "pantalla" in low:
            tags.append("Pantalla")
    if has_sensors:
        tags.append("Sensores")

    return has_camera, has_screen, has_sensors, tags


def infer_dgt_label(fuel: str, year: int | None, explicit_label: str = "") -> str:
    if explicit_label:
        lbl = strip_accents(explicit_label).upper().strip()
        for code, pat in (
            ("0", r"\b(?:0|CERO)\b"),
            ("ECO", r"\bECO\b"),
            ("C", r"\bC\b"),
            ("B", r"\bB\b"),
        ):
            if re.search(pat, lbl):
                return code

    f = strip_accents(fuel or "").lower()
    if any(k in f for k in ("enchufable", "phev", "plug-in", "plug in")):
        return "0"
    if any(k in f for k in ("hibrid", "hybrid", "mhev", "hev")):
        return "ECO"
    if "electric" in f or re.search(r"\b(?:ev|bev)\b", f):
        return "0"
    if re.search(r"\b(?:glp|gnc|gnl|autogas|bifuel|gas\s+natural)\b", f):
        return "ECO"
    if "gasolina" in f or "petrol" in f or "benzin" in f:
        if year is None or year >= 2006:
            return "C"
        return "B"
    if "diesel" in f:
        if year is None or year >= 2015:
            return "C"
        if year >= 2006:
            return "B"
    return ""


_ELECTRIC_EQUIP_NOISE = (
    r"(?:elevalunas|espejos?|retrovisores?|freno(?:\s+de\s+(?:mano|estacionamiento))?|"
    r"asientos?|techo|porton|maletero|direccion|cierre|ajuste|regulacion|volante|"
    r"cortinillas?|cristales?|ventanillas?|lunas?|calefaccion|toma|enchufe|bloqueo|"
    r"plegado|abatimiento)\s+electric[oa]s?",
    r"electric[oa]s?\s+(?:plegables?|calefactables?|abatibles?|delanteros?|traseros?)",
)


def is_fewer_than_5_seats(title: str, make: str = "", model: str = "", description: str = "") -> bool:
    """Detecta coches de 2, 3 o 4 plazas (strictly <5 plazas)."""
    tm = strip_accents(f"{make} {model} {title}").lower()
    desc = strip_accents(description or "").lower()
    combined = f"{tm} {desc}"

    if re.search(
        r"(?:\b[234]\s*plazas\b|\bplazas\s*[:\-]?\s*[234]\b|\b[234]\s*(?:seats?|ocupantes)\b|\bbiplaza\b|\b(?:dos|cuatro)\s+plazas\b)",
        combined,
    ) and not re.search(r"\b5\s*plazas\b|\bplazas\s*[:\-]?\s*5\b", combined):
        return True

    fewer_models = (
        r"\bsmart\s+(?:fortwo|forfour|eq\s*for|cabrio|coupe)\b",
        r"\bfortwo\b|\bforfour\b",
        r"\bfiat\s+500(?:e|c)?\b(?!\s*[xl]\b)",
        r"\babarth\s+(?:500|595|695)\b",
        r"\b(?:renault\s+)?twingo\b",
        r"\b(?:toyota\s+)?aygo\b",
        r"\btoyota\s+iq\b",
        r"\b(?:dacia\s+)?spring\b",
        r"\bleapmotor\s+t03\b",
        r"\b(?:peugeot\s+10[78]|citroen\s+c1|citroen\s+c-?zero|peugeot\s+ion|i-?miev)\b",
        r"\b(?:vw|volkswagen)\s+(?:e-?)?up!?\b|\bseat\s+mii\b|\bskoda\s+citigo\b",
        r"\bbmw\s+i3\b|\bhonda\s+e\b|\bopel\s+adam\b|\bhyundai\s+inster\b|\bbyd\s+dolphin\s+surf\b",
        r"\b(?:mazda\s+mx-?5|fiat\s+124|bmw\s+z4|audi\s+tt|porsche\s+(?:boxster|cayman))\b",
        r"\bmini\b.*(?:\b3\s*p(?:uertas)?\b|\bcabrio\b|\bcooper\s+se\b)",
    )
    return any(re.search(pat, tm) for pat in fewer_models)


def is_long_range_ev(title: str, make: str = "", model: str = "", description: str = "") -> bool:
    """True solo para electricos puros de gran autonomia (>= ~58-64 kWh / >= 380-450 km WLTP)."""
    combined = strip_accents(f"{make} {model} {title} {description}").lower()
    if any(k in combined for k in ("tesla model 3", "model 3", "model y", "ioniq 5", "ioniq 6", "kia ev6", "ev3", "byd atto 3", "scenic e-tech")):
        return True
    if re.search(r"\b(?:vw\s+)?id\.?[34]\b|\bcupra\s+born\b", combined):
        return not bool(re.search(r"\b45\s*kwh\b", combined))
    if re.search(r"\bmg\s*4\b|\bmg4\b", combined):
        return not bool(re.search(r"\b51\s*kwh\b", combined))
    if any(k in combined for k in ("kona", "niro")) and re.search(r"\b(?:64|65)\s*kwh\b|\b204\s*cv\b|\b150\s*kw\b|\blong\s*range\b", combined):
        return True
    if "megane" in combined and re.search(r"\b(?:60\s*kwh|ev60|220\s*cv)\b", combined):
        return True
    if "byd dolphin" in combined and "surf" not in combined and re.search(r"\b(?:60|60\.4)\s*kwh\b|\b204\s*cv\b", combined):
        return True
    if "volvo ex30" in combined and re.search(r"\b69\s*kwh\b|\bextended\b", combined):
        return True
    return False


def normalize_fuel(raw_fuel: str, text: str = "") -> str:
    raw_f = strip_accents(raw_fuel or "").lower().strip()
    cleaned_text = strip_accents(text or "").lower()
    for pat in _ELECTRIC_EQUIP_NOISE:
        cleaned_text = re.sub(pat, " ", cleaned_text)

    combined = f"{raw_f} {cleaned_text}"

    # "E-Tech full hybrid" de Renault NO se enchufa aunque algunos anuncios lo marquen asi
    if re.search(r"\bfull\s+hyb|\bfull\s+hib", combined):
        return "Híbrido"

    # 1. Hibrido enchufable (PHEV)
    if any(k in combined for k in ("enchufable", "phev", "plug-in", "plug in")):
        return "Híbrido Enchufable"

    # 2. Hibrido / Mild-Hybrid (HEV / MHEV)
    is_pure_megane_ev = (
        "megane" in combined
        and "e-tech" in combined
        and any(k in combined for k in ("electric", "ev60", "ev40", "60 kwh"))
        and "gasolina" not in combined
        and "hibrid" not in combined
    )
    if (
        any(k in combined for k in ("hibrid", "hybrid", "mhev", "mild hybrid", "electro-gasolina", "electro/gasolina", "gasolina/electric", "edcs6", "48v"))
        or re.search(r"\bhev\b", combined)
        or ("e-tech" in combined and not is_pure_megane_ev)
    ):
        return "Híbrido"

    # 3. Fuente estructurada fiable (Wallapop attrs.engine, AutoScout24 veh.fuel, Coches.com fuel)
    if raw_f and raw_f not in ("other", "others", "otro", "otros", "-"):
        if any(k in raw_f for k in ("diesel", "gasoil", "gasoleo")):
            return "Diésel"
        if any(k in raw_f for k in ("glp", "gnc", "bifuel", "autogas")):
            return "GLP"
        if any(k in raw_f for k in ("gasolina", "gasoline", "petrol", "benzin")):
            return "Gasolina"
        if "electric" in raw_f or re.search(r"\b(?:ev|bev)\b", raw_f):
            return "Eléctrico"

    # 4. Respaldo sobre texto limpio: combustion primero antes que electrico
    if re.search(r"\b(?:diesel|gasoil|gasoleo|tdi|hdi|bluehdi|blue-hdi|dci|cdti|crdi|jtd|multijet|ecoblue)\b", cleaned_text):
        return "Diésel"
    if re.search(r"\b(?:gasolina|gasoline|petrol|tsi|tfsi|puretech|ecoboost|tce|tgdi|t-gdi|vti|vtec|skyactiv|firefly)\b", cleaned_text):
        return "Gasolina"
    if re.search(r"\b(?:glp|gnc|gnl|bifuel|autogas|gas\s+natural)\b", cleaned_text):
        return "GLP"
    if re.search(
        r"\b(?:100%\s*electric[oa]?|coche\s+electric[oa]|vehiculo\s+electric[oa]|motor\s+electric[oa]|"
        r"electric\s+drive|bev|e-208|e-2008|corsa-e|mokka-e|500e|zoe|id\.?3|id\.?4|mg4|leaf|mx-30|eq\s+for)\b",
        cleaned_text,
    ):
        return "Eléctrico"

    return (raw_fuel or "").strip().title()


def infer_seller_type(seller_type_raw: str, seller_name: str, description: str) -> str:
    low_name = (seller_name or "").lower()
    low_desc = (description or "").lower()
    low_type = (seller_type_raw or "").lower()

    official_brands = (
        "toyota", "hyundai", "kia", "seat", "cupra", "volkswagen", "skoda",
        "peugeot", "citroen", "opel", "renault", "dacia", "ford", "mazda",
        "suzuki", "honda", "nissan", "bmw", "mercedes", "audi", "volvo",
        "spoticar", "das weltauto", "toyota ocasion", "motor", "automoviles",
    )
    big_dealers = ("ocasionplus", "flexicar", "clicars", "autohero", "hr motor", "hrmotor", "driveris")

    if any(b in low_name or b in low_desc for b in big_dealers):
        return "compraventa"
    if low_type in ("private", "particular") and not any(
        k in low_desc for k in ("financiacion", "financiación", "garantia de 12 meses", "concesionario", "iva deducible", "ref.")
    ):
        return "particular"
    if any(b in low_name for b in official_brands):
        return "concesionario_oficial"
    if low_type in ("dealer", "profesional", "professional") or seller_name:
        return "concesionario"
    return "particular"


def iter_unique(seq: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(x for x in seq if x))
