"""Tests para el motor de puntuacion y reglas de excepcion."""

from bot_coche.config import Settings
from bot_coche.models import RawListing
from bot_coche.scoring import score_listing


def test_ideal_car_scores_high_and_no_exception():
    s = Settings()
    raw = RawListing(
        source="wallapop",
        external_id="yaris-1",
        url="https://es.wallapop.com/item/yaris-1",
        title="Toyota Yaris 1.5 Hybrid Active Tech e-CVT",
        make="Toyota",
        model="Yaris",
        year=2021,
        km=42000,
        price_listed=14200,
        price_cash=14200,
        effective_price=14200,
        transmission="Automático",
        fuel="Híbrido",
        power_hp=116,
        city="Ronda",
        province="Málaga",
        has_camera=True,
        has_screen=True,
        has_sensors=True,
        equipment_status="confirmado",
        equipment_tags=["Cámara", "Pantalla", "Sensores"],
    )
    scored = score_listing(raw, s)
    assert scored is not None
    assert scored.score >= 85
    assert scored.is_exception is False
    assert scored.exception_worthy is False


def test_manual_and_hook_price_are_rejected():
    s = Settings()
    manual = RawListing(
        source="wallapop",
        external_id="m1",
        url="https://example.com/m1",
        title="Seat Ibiza manual",
        year=2020,
        km=50000,
        effective_price=12000,
        transmission="Manual",
    )
    assert score_listing(manual, s) is None

    hook = RawListing(
        source="wallapop",
        external_id="h1",
        url="https://example.com/h1",
        title="Cuota mensual Golf DSG",
        year=2021,
        km=30000,
        effective_price=250,
        transmission="Automático",
    )
    assert score_listing(hook, s) is None


def test_puretech_warning_and_exception_rule():
    s = Settings()
    # Un coche que pasa de 15.000€ pero con PureTech NO debe ser exception_worthy
    puretech = RawListing(
        source="coches_com",
        external_id="p1",
        url="https://example.com/p1",
        title="Peugeot 2008 1.2 PureTech 130 EAT8",
        make="Peugeot",
        model="2008",
        year=2022,
        km=40000,
        effective_price=15600,
        transmission="Automático",
        fuel="Gasolina",
        power_hp=130,
        province="Málaga",
        has_camera=True,
        has_screen=True,
    )
    scored = score_listing(puretech, s)
    assert scored is not None
    assert scored.is_exception is True
    assert scored.exception_worthy is False
    assert any("PureTech" in w for w in scored.warnings)

    # Un Toyota Corolla hibrido muy bien equipado a 15.400€ y 30.000 km en Malaga SI merece excepcion
    corolla = RawListing(
        source="autoscout24",
        external_id="c1",
        url="https://example.com/c1",
        title="Toyota Corolla 125H Active Tech e-CVT",
        make="Toyota",
        model="Corolla",
        year=2022,
        km=28000,
        effective_price=15400,
        price_cash=15400,
        transmission="Automático",
        fuel="Híbrido",
        power_hp=122,
        province="Málaga",
        has_camera=True,
        has_screen=True,
        has_sensors=True,
        is_super_deal=True,
    )
    scored_c = score_listing(corolla, s)
    assert scored_c is not None
    assert scored_c.is_exception is True
    assert scored_c.score >= s.exception_min_score
    assert scored_c.exception_worthy is True


def test_financed_only_rules_and_fake_km_trap():
    s = Settings()

    # Solo financiado a 14.500 EUR (contado estimado ~16.240 EUR > 15.000 EUR) -> rechazado
    fin_high = RawListing(
        source="autoscout24",
        external_id="fh-1",
        url="https://example.com/fh-1",
        title="Seat Arona DSG",
        make="SEAT",
        model="Arona",
        year=2022,
        km=45000,
        price_listed=14500,
        price_cash=None,
        price_financed=14500,
        effective_price=14500,
        price_is_financed_only=True,
        transmission="Automático",
        fuel="Gasolina",
        power_hp=110,
    )
    assert score_listing(fin_high, s) is None

    # Solo financiado a 12.900 EUR (contado estimado ~14.448 EUR <= 15.000 EUR) -> entra con advertencia
    fin_low = RawListing(
        source="autoscout24",
        external_id="fl-1",
        url="https://example.com/fl-1",
        title="Toyota Yaris Hybrid",
        make="Toyota",
        model="Yaris",
        year=2021,
        km=45000,
        price_listed=12900,
        price_cash=None,
        price_financed=12900,
        effective_price=12900,
        price_is_financed_only=True,
        transmission="Automático",
        fuel="Híbrido",
        power_hp=116,
    )
    scored_low = score_listing(fin_low, s)
    assert scored_low is not None
    assert any("Solo precio financiado" in w for w in scored_low.warnings)

    # Anuncio trampa 2018 · 1 km · 4.600 EUR -> rechazado
    trap = RawListing(
        source="autoscout24",
        external_id="trap-1",
        url="https://example.com/trap-1",
        title="Mercedes A 220 7G-DCT",
        make="Mercedes",
        model="A 220",
        year=2018,
        km=1,
        effective_price=4600,
        price_cash=4600,
        transmission="Automático",
    )
    assert score_listing(trap, s) is None


def test_mg3_hybrid_penalties_and_yaris_comparison():
    s = Settings()
    mg3 = RawListing(
        source="mp_automocion",
        external_id="mg3-1",
        url="https://www.mpautomocion.com/autos/mg-3-1-5hybrid-195cv-acabado-luxury/",
        title="MG 3 1.5Hybrid+ 195cv *Acabado LUXURY*",
        make="MG",
        model="3",
        year=2025,
        km=19000,
        price_listed=14990,
        price_cash=14990,
        effective_price=14990,
        transmission="Automático",
        fuel="Híbrido",
        power_hp=195,
        province="Barcelona",
        has_camera=True,
        has_screen=True,
        description="EL PRECIO ANUNCIADO NO ESTÁ VINCULADO A NINGUNA OBLIGACIÓN DE FINANCIACIÓN",
    )
    sc_mg3 = score_listing(mg3, s)
    assert sc_mg3 is not None
    assert any("3 marchas" in w for w in sc_mg3.warnings)
    assert any("Euro NCAP" in w for w in sc_mg3.warnings)
    assert any("Lejos de Setenil" in w for w in sc_mg3.warnings)

    yaris_malaga = RawListing(
        source="coches_com",
        external_id="yaris-mlg",
        url="https://example.com/yaris-mlg",
        title="Toyota Yaris 120H 1.5 Active Plus",
        make="Toyota",
        model="Yaris",
        year=2023,
        km=42000,
        price_listed=13490,
        price_cash=13490,
        effective_price=13490,
        transmission="Automático",
        fuel="Híbrido",
        power_hp=116,
        province="Málaga",
        has_camera=True,
        has_screen=True,
    )
    sc_yaris = score_listing(yaris_malaga, s)
    assert sc_yaris is not None
    assert sc_yaris.score > sc_mg3.score


def test_canary_exclusion_baleares_penalty_and_stellantis_edcs6():
    s = Settings()

    # Canarias debe rechazarse por trampa fiscal (IVA + DUA + barco)
    canarias = RawListing(
        source="autoscout24",
        external_id="can-1",
        url="https://example.com/can-1",
        title="Skoda Scala Ambition DSG",
        make="Skoda",
        model="Scala",
        year=2023,
        km=40000,
        effective_price=14490,
        price_cash=14490,
        province="Santa Cruz de Tenerife",
    )
    assert score_listing(canarias, s) is None

    # Baleares debe penalizarse y mostrar advertencia de transporte maritimo
    baleares = RawListing(
        source="coches_com",
        external_id="bal-1",
        url="https://example.com/bal-1",
        title="Toyota Yaris 120H 1.5 Active Plus",
        make="Toyota",
        model="Yaris",
        year=2023,
        km=63000,
        effective_price=13490,
        price_cash=13490,
        fuel="Híbrido",
        power_hp=116,
        province="Baleares",
    )
    sc_bal = score_listing(baleares, s)
    assert sc_bal is not None
    assert sc_bal.score_breakdown["ubicacion"] == 0
    assert any("Baleares" in w for w in sc_bal.warnings)

    # Stellantis 1.2 Hybrid eDCS6 2025 lleva cadena (sin alerta de correa humeda PureTech)
    peugeot_edcs = RawListing(
        source="autoscout24",
        external_id="p-edcs",
        url="https://example.com/p-edcs",
        title="Peugeot 208 1.2 100CV Style Hybrid eDCS6",
        make="Peugeot",
        model="208",
        year=2025,
        km=32000,
        effective_price=13700,
        price_cash=13700,
        fuel="Híbrido",
        power_hp=100,
        province="Málaga",
        has_camera=True,
        has_screen=True,
    )
    sc_edcs = score_listing(peugeot_edcs, s)
    assert sc_edcs is not None
    assert not any("PureTech" in w for w in sc_edcs.warnings)
    assert any("Cadena de distribución" in p for p in sc_edcs.pros)

    # Ford 2.0 EcoBlue debe incluir aviso de correa humeda
    ecoblue = RawListing(
        source="autoscout24",
        external_id="f-eco",
        url="https://example.com/f-eco",
        title="Ford Focus 2.0 EcoBlue Titanium Aut. 150",
        make="Ford",
        model="Focus",
        year=2020,
        km=35000,
        effective_price=12500,
        price_cash=12500,
        fuel="Diésel",
        power_hp=150,
        province="Madrid",
    )
    sc_eco = score_listing(ecoblue, s)
    assert sc_eco is not None
    assert any("EcoBlue" in w for w in sc_eco.warnings)
