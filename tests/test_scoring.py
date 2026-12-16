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
    assert scored is None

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

    # Ford 2.0 EcoBlue lleva correa humeda -> rechazado por auditoria mecanica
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
    assert sc_eco is None


def test_five_seats_only_and_no_garage_ev_policy():
    s = Settings()

    for title, make, model, fuel in (
        ("Toyota Aygo X Cross 1.0 Play", "Toyota", "Aygo X", "Gasolina"),
        ("Renault Twingo electric drive 60 kW", "Renault", "Twingo", "Eléctrico"),
        ("Fiat 500e electric drive 70 kW", "Fiat", "500e", "Eléctrico"),
    ):
        assert (
            score_listing(
                RawListing(
                    source="wallapop",
                    external_id=f"4s-{model}",
                    url="https://example.com/4s",
                    title=title,
                    make=make,
                    model=model,
                    year=2022,
                    km=20000,
                    effective_price=12500,
                    price_cash=12500,
                    fuel=fuel,
                    province="Málaga",
                ),
                s,
            )
            is None
        )

    # Electricos cortos/medios deben rechazarse por no tener garaje en Malaga
    for title, make, model in (
        ("Renault Zoe R110", "Renault", "Zoe"),
        ("Peugeot e-208 Allure", "Peugeot", "e-208"),
    ):
        assert (
            score_listing(
                RawListing(
                    source="autoscout24",
                    external_id=f"ev-{model}",
                    url="https://example.com/ev",
                    title=title,
                    make=make,
                    model=model,
                    year=2022,
                    km=35000,
                    effective_price=13500,
                    price_cash=13500,
                    fuel="Eléctrico",
                    power_hp=136,
                    province="Málaga",
                ),
                s,
            )
            is None
        )

    # Electrico de gran autonomia (64 kWh) si puede entrar, pero penalizado por falta de garaje frente a Yaris Hybrid
    kona_ev = RawListing(
        source="autoscout24",
        external_id="ev-kona64",
        url="https://example.com/kona64",
        title="Hyundai Kona Eléctrico 64 kWh 204 CV Style",
        make="Hyundai",
        model="Kona",
        year=2022,
        km=42000,
        effective_price=13500,
        price_cash=13500,
        fuel="Eléctrico",
        power_hp=204,
        province="Málaga",
        has_camera=True,
        has_screen=True,
    )
    sc_kona = score_listing(kona_ev, s)
    assert sc_kona is not None
    assert any("sin garaje" in w for w in sc_kona.warnings)

    yaris_hev = RawListing(
        source="coches_com",
        external_id="yaris-cmp",
        url="https://example.com/yaris-cmp",
        title="Toyota Yaris 1.5 Hybrid Active Tech",
        make="Toyota",
        model="Yaris",
        year=2022,
        km=42000,
        effective_price=13500,
        price_cash=13500,
        fuel="Híbrido",
        power_hp=116,
        province="Málaga",
        has_camera=True,
        has_screen=True,
    )
    sc_yaris = score_listing(yaris_hev, s)
    assert sc_yaris is not None
    assert sc_yaris.score > sc_kona.score


def test_salvage_flooded_fake_km_and_reused_ad_rejected():
    s = Settings()

    salvage_dealer = RawListing(
        source="autoscout24",
        external_id="sal-1",
        url="https://example.com/sal-1",
        title="SEAT Ateca 1.5 EcoTSI S&S Style DSG",
        make="SEAT",
        model="Ateca",
        year=2021,
        km=45000,
        effective_price=5900,
        price_cash=5900,
        seller_name="PERITACIONES AUTOVENTA A PROFESIONALES,S.L",
    )
    assert score_listing(salvage_dealer, s) is None

    flooded = RawListing(
        source="autoscout24",
        external_id="fld-1",
        url="https://example.com/fld-1",
        title="Lexus LBX Emotion",
        make="Lexus",
        model="LBX",
        year=2026,
        km=10,
        effective_price=9999,
        fuel="Híbrido",
        description="SE INUNDÓ CASI COMPLETO, NO DA CONTACTO!",
    )
    assert score_listing(flooded, s) is None

    missing_zeros_km = RawListing(
        source="wallapop",
        external_id="km-140",
        url="https://example.com/km-140",
        title="Toyota Yaris 2018",
        make="Toyota",
        model="Yaris",
        year=2018,
        km=140,
        effective_price=9999,
        price_cash=9999,
        fuel="Híbrido",
        description="Año 2018 con 140.000 kms",
    )
    assert score_listing(missing_zeros_km, s) is None

    reused_ad = RawListing(
        source="wallapop",
        external_id="reuse-1",
        url="https://example.com/reuse-1",
        title="Alpine A390 2025",
        make="Alpine",
        model="A390",
        year=2025,
        km=25000,
        effective_price=5500,
        price_cash=5500,
        description="Mercedes-Benz clase B automático año 2010, 250.000km",
    )
    assert score_listing(reused_ad, s) is None


def test_motos_buggies_rejected_and_10k_mechanical_rules():
    s = Settings()

    forza = RawListing(
        source="coches_com",
        external_id="forza-1",
        url="https://example.com/forza",
        title="Honda Forza Edicion Especial 2024",
        make="Honda",
        model="Forza",
        year=2024,
        km=3500,
        effective_price=5800,
        price_cash=5800,
    )
    buguy = RawListing(
        source="wallapop",
        external_id="buguy-1",
        url="https://example.com/buguy",
        title="buguy 700 2017 automático",
        make="Otro",
        model="buguy 700",
        year=2017,
        km=12000,
        effective_price=4900,
        price_cash=4900,
    )
    assert score_listing(forza, s) is None
    assert score_listing(buguy, s) is None

    # Motores y cajas de alto riesgo rechazados de raiz antes de entrar en el ranking
    high_risk_samples = [
        RawListing(source="autocasion", external_id="hdi-1", url="https://example.com/hdi", title="Peugeot 2008 1.5 BlueHDi Allure EAT8", make="Peugeot", model="2008", year=2019, km=78000, effective_price=9800, price_cash=9800, fuel="Diésel"),
        RawListing(source="autoscout24", external_id="tce12-1", url="https://example.com/tce12", title="Renault Captur 1.2 TCe Zen EDC Automático", make="Renault", model="Captur", year=2016, km=74000, effective_price=9500, price_cash=9500, fuel="Gasolina"),
        RawListing(source="autoscout24", external_id="tce120", url="https://example.com/tce120", title="Renault Captur TCe Energy Zen 120 EDC", make="Renault", model="Captur", year=2015, km=60000, effective_price=10500, price_cash=10500, fuel="Gasolina"),
        RawListing(source="wallapop", external_id="juke-cvt", url="https://example.com/juke", title="Nissan Juke 1.6 Xtronic CVT Tekna Automático", make="Nissan", model="Juke", year=2017, km=71000, effective_price=9600, price_cash=9600, fuel="Gasolina"),
        RawListing(source="wallapop", external_id="p208-imp", url="https://example.com/p208", title="Peugeot 208 2017", make="Peugeot", model="208", year=2017, km=35000, effective_price=7900, price_cash=7900, fuel="Gasolina"),
        RawListing(source="wallapop", external_id="corsa-12t", url="https://example.com/corsa12t", title="Opel Corsa 1.2T 74 kW", make="Opel", model="Corsa", year=2022, km=25000, effective_price=10900, price_cash=10900, fuel="Gasolina"),
        RawListing(source="autoscout24", external_id="cross-12t", url="https://example.com/cross12t", title="Opel Crossland X 1.2T S&S Innovation Aut. 110", make="Opel", model="Crossland X", year=2019, km=68000, effective_price=10500, price_cash=10500, fuel="Gasolina"),
        RawListing(source="autoscout24", external_id="ford-eb", url="https://example.com/eb", title="Ford Focus 2.0 Ecoblue Titanium Aut. 150", make="Ford", model="Focus", year=2020, km=26000, effective_price=12740, price_cash=12740, fuel="Diésel"),
        RawListing(source="autoscout24", external_id="ford-ebo", url="https://example.com/ebo", title="Ford Fiesta 1.0 EcoBoost Titanium Auto", make="Ford", model="Fiesta", year=2018, km=55000, effective_price=9900, price_cash=9900, fuel="Gasolina"),
        RawListing(source="autoscout24", external_id="ford-ps", url="https://example.com/ps", title="Ford Focus 1.5 TDCi PowerShift", make="Ford", model="Focus", year=2017, km=70000, effective_price=9200, price_cash=9200, fuel="Diésel"),
        RawListing(source="autoscout24", external_id="dacia-er", url="https://example.com/er", title="Dacia Sandero 0.9 TCE Laureate Easy-R", make="Dacia", model="Sandero", year=2019, km=62000, effective_price=9500, price_cash=9500, fuel="Gasolina"),
        RawListing(source="autoscout24", external_id="c4-etg", url="https://example.com/etg", title="Citroën C4 1.6 e-HDi ETG6", make="Citroen", model="C4", year=2015, km=85000, effective_price=8200, price_cash=8200, fuel="Diésel"),
        RawListing(source="autoscout24", external_id="thp-1", url="https://example.com/thp", title="Peugeot 308 1.6 THP Allure Automático", make="Peugeot", model="308", year=2015, km=72000, effective_price=8900, price_cash=8900, fuel="Gasolina"),
        RawListing(source="autoscout24", external_id="dsg-14", url="https://example.com/dsg14", title="Volkswagen Polo 1.2 TSI DSG", make="Volkswagen", model="Polo", year=2014, km=78000, effective_price=8900, price_cash=8900, fuel="Gasolina"),
        RawListing(source="wallapop", external_id="rob-1", url="https://example.com/rob1", title="Mitsubishi Outlander 2016", make="Mitsubishi", model="Outlander", year=2016, km=74000, effective_price=5800, price_cash=5800, description="Coche robado recuperado con embargo"),
        RawListing(source="wallapop", external_id="omoda-scam", url="https://example.com/omoda", title="Omoda 5 2026", make="Omoda", model="5", year=2026, km=2000, effective_price=8800, price_cash=8800, fuel="Gasolina"),
    ]
    for bad in high_risk_samples:
        assert score_listing(bad, s) is None, f"Debió rechazarse: {bad.title}"

    # Modelos fiables aceptados con insignia de fiabilidad verificada
    reliable_samples = [
        RawListing(source="coches_com", external_id="ok-yaris", url="https://example.com/ok1", title="Toyota Yaris 1.5 Hybrid Style", make="Toyota", model="Yaris", year=2018, km=62000, effective_price=9400, price_cash=9400, fuel="Híbrido"),
        RawListing(source="clicars", external_id="ok-208h", url="https://example.com/ok2", title="Peugeot 208 1.2 Hybrid Style e-DCS6 110", make="Peugeot", model="208", year=2025, km=31000, effective_price=14990, price_cash=14990, fuel="Híbrido"),
        RawListing(source="autoscout24", external_id="ok-corsa14", url="https://example.com/ok3", title="Opel Corsa 1.4 Selective Automático", make="Opel", model="Corsa", year=2017, km=58000, effective_price=8900, price_cash=8900, fuel="Gasolina"),
        RawListing(source="autoscout24", external_id="ok-clio13", url="https://example.com/ok4", title="Renault Clio 1.3 TCe Zen EDC 130", make="Renault", model="Clio", year=2020, km=54000, effective_price=12500, price_cash=12500, fuel="Gasolina"),
        RawListing(source="autoscout24", external_id="ok-ibiza", url="https://example.com/ok5", title="Seat Ibiza 1.0 TSI DSG Style", make="Seat", model="Ibiza", year=2018, km=64000, effective_price=10800, price_cash=10800, fuel="Gasolina"),
        RawListing(source="wallapop", external_id="ok-i20", url="https://example.com/ok6", title="Hyundai i20 1.0 TGDI DCT Tecno", make="Hyundai", model="i20", year=2020, km=59000, effective_price=10900, price_cash=10900, fuel="Gasolina"),
        RawListing(source="coches_com", external_id="ok-ceed", url="https://example.com/ok7", title="Kia Ceed 1.4 T-GDi DCT Drive", make="Kia", model="Ceed", year=2019, km=69000, effective_price=11900, price_cash=11900, fuel="Gasolina"),
        RawListing(source="autohero", external_id="ok-swift", url="https://example.com/ok8", title="Suzuki Swift 1.2 Dualjet GLX Auto", make="Suzuki", model="Swift", year=2020, km=41000, effective_price=10900, price_cash=10900, fuel="Híbrido"),
    ]
    for good in reliable_samples:
        sc = score_listing(good, s)
        assert sc is not None, f"Debió aceptarse: {good.title}"
        assert any("Fiabilidad verificada" in p for p in sc.pros)


def test_dual_budget_score_10k_calibration():
    s = Settings()

    yaris_8k9 = score_listing(
        RawListing(
            source="coches_net",
            external_id="y8k9",
            url="https://example.com/y8k9",
            title="Toyota Yaris 1.5 Hybrid Style Automático",
            make="Toyota",
            model="Yaris",
            year=2018,
            km=64000,
            effective_price=8900,
            price_cash=8900,
            fuel="Híbrido",
            province="Málaga",
            has_camera=True,
            has_screen=True,
        ),
        s,
    )
    yaris_10k5 = score_listing(
        RawListing(
            source="coches_net",
            external_id="y10k5",
            url="https://example.com/y10k5",
            title="Toyota Yaris 1.5 Hybrid Feel! Automático",
            make="Toyota",
            model="Yaris",
            year=2020,
            km=42000,
            effective_price=10500,
            price_cash=10500,
            fuel="Híbrido",
            province="Málaga",
            has_camera=True,
            has_screen=True,
        ),
        s,
    )
    car_13k9 = score_listing(
        RawListing(
            source="coches_net",
            external_id="c13k9",
            url="https://example.com/c13k9",
            title="Toyota Corolla 125H Active Tech Automático",
            make="Toyota",
            model="Corolla",
            year=2021,
            km=52000,
            effective_price=13900,
            price_cash=13900,
            fuel="Híbrido",
            province="Málaga",
            has_camera=True,
            has_screen=True,
        ),
        s,
    )

    assert yaris_8k9 is not None and yaris_8k9.score_10k is not None
    assert yaris_8k9.is_exception_10k is False

    assert yaris_10k5 is not None and yaris_10k5.score_10k is not None
    assert yaris_10k5.is_exception_10k is True

    assert car_13k9 is not None and car_13k9.score_10k is None

