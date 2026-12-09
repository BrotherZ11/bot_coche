"""Tests para helpers de parsing, precios financiados, equipamiento y provincias."""

from bot_coche.scrapers.base import (
    detect_equipment,
    extract_cash_and_financed_prices,
    has_no_financing_obligation,
    infer_dgt_label,
    is_explicitly_automatic_text,
    looks_like_financed_price,
    normalize_province,
    parse_hp,
    parse_km,
    parse_price,
    parse_price_strict_eur,
    parse_year,
)


def test_parse_price_km_year_hp():
    assert parse_price("14.537 €") == 14537
    assert parse_price("14.990,00 €") == 14990
    assert parse_price("Teléfono: 93 501 93 45 €14.990,00") == 14990
    assert parse_km("83.331 km") == 83331
    assert parse_year("03/2021") == 2021
    assert parse_hp("96 kW (130 CV)") == 130
    assert parse_hp("82 kW") == 111


def test_extract_cash_and_financed_prices():
    desc = "Precio oferta financiado: 13.500€ Precio al contado: 15.200€"
    cash, fin, eff, fin_only = extract_cash_and_financed_prices(desc, 13500)
    assert cash == 15200
    assert fin == 13500
    assert eff == 15200
    assert fin_only is False

    desc_fin_only = "Oferta sujeta a financiación 100%: 14.400 €"
    cash2, fin2, eff2, fin_only2 = extract_cash_and_financed_prices(desc_fin_only, 14400)
    assert cash2 is None
    assert fin2 == 14400
    assert eff2 == 14400
    assert fin_only2 is True

    # Texto real de Flexicar con "Precio alternativo oferta de financiación"
    desc_flex = "Precio al contado: 15.990€ Precio alternativo oferta de financiación: 12.990€ financiando el 100%"
    cash3, fin3, eff3, fin_only3 = extract_cash_and_financed_prices(desc_flex, 12990)
    assert cash3 == 15990
    assert fin3 == 12990
    assert eff3 == 15990
    assert fin_only3 is False

    # Texto real de MP Automocion sin obligacion de financiar
    desc_mp = "€14.990,00 EL PRECIO ANUNCIADO NO ESTÁ VINCULADO A NINGUNA OBLIGACIÓN DE FINANCIACIÓN!!!"
    assert has_no_financing_obligation(desc_mp) is True
    cash4, fin4, eff4, fin_only4 = extract_cash_and_financed_prices(desc_mp, 14990)
    assert cash4 == 14990
    assert fin4 is None
    assert eff4 == 14990
    assert fin_only4 is False

    assert looks_like_financed_price(14864, "OCASIONPLUS MALAGA", "") is True
    assert looks_like_financed_price(14990, "MP Automoción", desc_mp) is False

    # Separador pipe | en Autocasion y MalagaOcasion + strict EUR
    ac_text = "AUTOS MOLIERE | VOLKSWAGEN T-Roc DSG7 110KW | Al contado | 24.890 € | Financiado | 22.627 € | 86.946 km"
    c_ac, f_ac, eff_ac, fo_ac = extract_cash_and_financed_prices(ac_text, None)
    assert c_ac == 24890
    assert f_ac == 22627
    assert eff_ac == 24890
    assert fo_ac is False

    mo_text = "Skoda Fabia 1.0 TSI | 8.900 km | 95 CV | Manual | 2025 | Precio al contado | 17.900 € | 17.900 € | Precio financiado"
    c_mo, f_mo, eff_mo, fo_mo = extract_cash_and_financed_prices(mo_text, None)
    assert c_mo == 17900
    assert f_mo == 17900
    assert eff_mo == 17900
    assert parse_price_strict_eur("8.900 km DSG7 110KW") is None
    assert parse_price_strict_eur("Al contado 24.890 €") == 24890

    # Evitar falsos positivos de "automatico" en coches manuales
    assert is_explicitly_automatic_text("Renault Kadjar 1.5DCI 6 velocidades Encendido automático de faros Climatizador automático") is False
    assert is_explicitly_automatic_text("Toyota Auris 1.8Hybrid Automático e-CVT Encendido automático") is True

    from bot_coche.scrapers.base import is_manual_car

    assert is_manual_car("Renault Captur II+Navegacion", "", "Automático", "Coche con cambio manual de 6 velocidades") is True
    assert is_manual_car("Ford Kuga 2017", "", "Automático", "Transmisión manual, muy cuidado") is True
    assert is_manual_car("Toyota Yaris 120H", "", "Automático", "Incluye modo manual con levas y manual de usuario") is False

    # AutoScout24 con precio sospechoso financiado sin texto al contado
    from bot_coche.scrapers.autoscout24 import _parse_as24_listing

    as_item = {
        "id": "as-fin-1",
        "url": "/anuncios/arona-test",
        "vehicle": {"make": "SEAT", "model": "Arona", "modelVersionInput": "1.0 TSI DSG", "transmission": "Automático", "fuel": "Gasolina"},
        "price": {"priceRaw": 14864, "isConditionalPrice": False},
        "vehicleDetails": [{"iconName": "mileage_odometer", "data": "55.614 km"}, {"iconName": "calendar", "data": "2025"}],
        "location": {"city": "Valencia", "zip": "46001"},
        "seller": {"type": "Dealer", "companyName": "OCASIONPLUS VALENCIA"},
    }
    parsed_as = _parse_as24_listing(as_item)
    assert parsed_as is not None
    assert parsed_as.price_is_financed_only is True
    assert parsed_as.price_cash is None


def test_detect_equipment():
    cam, scr, sen, tags = detect_equipment(
        "Toyota Yaris con cámara de visión trasera, pantalla táctil CarPlay y sensores de aparcamiento"
    )
    assert cam is True
    assert scr is True
    assert sen is True
    assert "Cámara" in tags
    assert "CarPlay" in tags
    assert "Sensores" in tags


def test_normalize_province_and_dgt():
    assert normalize_province(city="Setenil de las Bodegas") == "Cádiz"
    assert normalize_province(city="Ronda") == "Málaga"
    assert normalize_province(zip_code="29004") == "Málaga"
    assert infer_dgt_label("Híbrido", 2020) == "ECO"
    assert infer_dgt_label("HEV", 2022) == "ECO"
    assert infer_dgt_label("MHEV", 2023) == "ECO"
    assert infer_dgt_label("GLP", 2022) == "ECO"
    assert infer_dgt_label("Gas natural", 2022) == "ECO"
    assert infer_dgt_label("Híbrido Enchufable", 2022) == "0"
    assert infer_dgt_label("Eléctrico", 2021) == "0"
    assert infer_dgt_label("Gasolina", 2022) == "C"
    assert infer_dgt_label("Gasolina", 2004) == "B"
    assert infer_dgt_label("Gasolina", 2022, explicit_label="Etiqueta C") == "C"
    assert infer_dgt_label("Diésel", 2018) == "C"


def test_autocasion_rejects_manual_mg_zs():
    from bot_coche.scrapers.autocasion import _parse_autocasion_page
    from bot_coche.scrapers.base import is_manual_car

    assert is_manual_car("MG ZS SUV 1.5 VTi-Tech Comfort 78kW", "", "Automático", "") is True

    fake_html = """
    <html><body>
      <article>
        <a href="/coches-segunda-mano/mg-zs-suv-ocasion/zs-1-5-vti-tech-comfort-78kw-ref22090702">
          <h2>MG ZS SUV 1.5 VTi-Tech Comfort 78kW</h2>
          <span>Al contado 13.990 € Financiado 12.690 € 2022 Gasolina 32.700 km Córdoba</span>
        </a>
      </article>
    </body></html>
    """
    assert _parse_autocasion_page(fake_html) == []


def test_normalize_fuel_seats_and_autoscout_comments_cash():
    from bot_coche.scrapers.base import (
        extract_cash_and_financed_prices,
        is_fewer_than_5_seats,
        normalize_fuel,
    )

    assert normalize_fuel("gasoline", "Opel Mokka 1.2 Turbo elevalunas eléctricos espejos eléctricos") == "Gasolina"
    assert normalize_fuel("", "Peugeot 3008 1.5 Blue-HDi GT Line retrovisores eléctricos") == "Diésel"
    assert normalize_fuel("", "Renault Twingo electric drive 60 kW") == "Eléctrico"

    cash, fin, eff, fin_only = extract_cash_and_financed_prices(
        "Comentarios Precio al contado: 15450 euros Condiciones de la financiación", 13700
    )
    assert cash == 15450
    assert fin is None
    assert eff == 15450
    assert fin_only is False

    assert is_fewer_than_5_seats("Renault Twingo electric drive 60 kW", "Renault", "Twingo") is True
    assert is_fewer_than_5_seats("Toyota Aygo X Cross 1.0 Play", "Toyota", "Aygo X") is True
    assert is_fewer_than_5_seats("Fiat 500e electric drive 70 kW", "Fiat", "500e") is True
    assert is_fewer_than_5_seats("Smart Forfour EQ", "Smart", "Forfour") is True
    assert is_fewer_than_5_seats("Dacia Spring Electric", "Dacia", "Spring") is True
    assert is_fewer_than_5_seats("Leapmotor T03", "Leapmotor", "T03") is True
    assert is_fewer_than_5_seats("Peugeot 208 1.2", "Peugeot", "208", "4 plazas") is True

    assert is_fewer_than_5_seats("Fiat 500X 1.0 Firefly", "Fiat", "500X") is False
    assert is_fewer_than_5_seats("Toyota Yaris 1.5 Hybrid", "Toyota", "Yaris") is False
    assert is_fewer_than_5_seats("Peugeot 208 1.2 Style", "Peugeot", "208", "plazas 5 puertas 5") is False

    from bot_coche.scrapers.base import is_manual_car

    assert is_manual_car("MG MG3 1.5 115CV Comfort MT", "", "Automático", "") is True
    assert is_manual_car("MG MG3 1.5 Comfort", "", "Automático", "Gasolina 115cv") is True
    assert is_manual_car("MG 3 1.5Hybrid+ 195cv", "", "Automático", "") is False


def test_custom_watchlist_autoscout_overrides_and_diagnose():
    import json
    from bot_coche.config import Settings
    from bot_coche.scrapers.custom_watchlist import (
        apply_manual_overrides,
        diagnose_rejection_reason,
        parse_single_listing_html,
    )

    nd = {
        "props": {
            "pageProps": {
                "listingDetails": {
                    "id": "as-custom-1",
                    "vehicle": {
                        "make": "Toyota",
                        "model": "Yaris",
                        "modelVersionInput": "1.5 Hybrid Active",
                        "transmissionType": "Automático",
                        "mileageInKm": 41000,
                        "firstRegistrationYear": 2022,
                        "rawPowerInHp": 116,
                        "fuelCategory": "Híbrido",
                        "numberOfSeats": 5,
                    },
                    "prices": {"public": {"priceRaw": 12900}},
                    "location": {"city": "Málaga", "zip": "29004"},
                    "seller": {"type": "Dealer", "companyName": "Toyota Málaga"},
                    "images": ["https://example.com/img.jpg"],
                }
            }
        }
    }
    html = f"""
    <html><head>
    <script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script>
    </head><body>
    <h1>Toyota Yaris 1.5 Hybrid Active</h1>
    <div>Comentarios Precio al contado: 14.500 euros Cámara trasera y pantalla táctil</div>
    </body></html>
    """
    raw = parse_single_listing_html("https://www.autoscout24.es/anuncios/test-yaris", html)
    assert raw is not None
    assert raw.price_cash == 14500
    assert raw.price_financed == 12900
    assert raw.effective_price == 14500
    assert raw.has_camera is True and raw.has_screen is True
    assert raw.province == "Málaga"

    # Simulacion web bloqueada (raw=None) completada con datos manuales
    manual_raw = apply_manual_overrides(
        None,
        "https://www.coches.net/test-coche",
        {"title": "Hyundai Kona 1.6 HEV", "price_cash": 14800, "km": 52000, "year": 2021, "province": "Cádiz", "fuel": "Híbrido", "has_camera": True},
    )
    assert manual_raw is not None
    assert manual_raw.effective_price == 14800
    assert manual_raw.dgt_label == "ECO"
    assert manual_raw.has_camera is True

    s = Settings()
    assert "manual" in diagnose_rejection_reason(
        apply_manual_overrides(manual_raw, manual_raw.url, {"title": "Seat Ibiza manual"}), s
    ).lower()
    assert "5 plazas" in diagnose_rejection_reason(
        apply_manual_overrides(manual_raw, manual_raw.url, {"title": "Toyota Aygo X Cross"}), s
    ).lower()
    ev_short = apply_manual_overrides(manual_raw, manual_raw.url, {"title": "Renault Zoe R110", "fuel": "Eléctrico"})
    assert "garaje" in diagnose_rejection_reason(ev_short, s).lower()
    over_budget = apply_manual_overrides(manual_raw, manual_raw.url, {"title": "Toyota Yaris Hybrid", "price_cash": 17900, "fuel": "Híbrido"})
    assert "supera" in diagnose_rejection_reason(over_budget, s).lower()


def test_ocasionplus_slider_price_jsonld_title_and_province():
    import json
    from bot_coche.scrapers.custom_watchlist import parse_single_listing_html

    snippet = (
        "15.950 € EN OFERTA 14.046€ Entrada Inicial 0€ 0€ 3.512€ "
        "Periodo 120 Meses Precio al contado actual: 15.450€"
    )
    assert parse_price_strict_eur(snippet) == 15950
    cash, fin, eff, fin_only = extract_cash_and_financed_prices(snippet, 15950)
    assert (cash, fin, eff, fin_only) == (15450, 14046, 15450, False)
    assert normalize_province(province="MG ZS de segunda mano 14046€ en Cáceres | OcasionPlus") == "Cáceres"

    ld = {"@context": "https://schema.org", "@type": "Product", "name": "MG ZS 1.0T Luxury Auto (111 CV)"}
    html = f"""
    <html><head>
      <title>MG ZS de segunda mano 14046€ en Cáceres | OcasionPlus</title>
      <script type="application/ld+json">{json.dumps(ld)}</script>
    </head><body>
      <h1>MG ZS</h1>
      <div>2025 61.006 Km Gasolina Automático {snippet}</div>
    </body></html>
    """
    parsed = parse_single_listing_html("https://www.ocasionplus.com/coches-segunda-mano/mg-zs-test", html)
    assert parsed is not None
    assert parsed.title == "MG ZS 1.0T Luxury Auto (111 CV)"
    assert parsed.price_cash == 15450
    assert parsed.price_financed == 14046
    assert parsed.effective_price == 15450
    assert parsed.power_hp == 111
    assert parsed.province == "Cáceres"


def test_parse_year_ignores_peugeot_2008_and_warranty_years():
    assert parse_year("Peugeot 2008 PureTech 130 S&S Allure EAT8 (130 CV) 2024 34.404 Km Garantía hasta mayo de 2027") == 2024
    assert parse_year("Peugeot e-2008 GT 2023") == 2023
    assert parse_year("2008") == 2008


def test_clicars_insurance_siniestro_and_desde_prices():
    from bot_coche.scrapers.base import has_salvage_or_damage_text

    assert has_salvage_or_damage_text("Comisión de apertura, seguro de crédito y siniestro incluido.") is False
    assert has_salvage_or_damage_text("Certificado sin golpes estructurales ni siniestros ni averías.") is False
    assert has_salvage_or_damage_text("VEHICULO ACCIDENTADO para reparar") is True
    assert has_salvage_or_damage_text("SE INUNDÓ CASI COMPLETO, NO DA CONTACTO") is True

    cash, fin, eff, fin_only = extract_cash_and_financed_prices(
        "Al contado desde 14.990€ Financiado desde 13.590€ Elige tu cuota desde 212€ / mes",
        13590,
    )
    assert (cash, fin, eff, fin_only) == (14990, 13590, 14990, False)
