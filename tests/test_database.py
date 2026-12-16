"""Tests de persistencia SQLite, deduplicacion multiplataforma e historial de precios."""

from bot_coche.config import Settings
from bot_coche.database import Database
from bot_coche.models import RawListing
from bot_coche.scoring import score_listing


def test_dedup_and_price_drop(tmp_path):
    s = Settings()
    db = Database(tmp_path / "test.db")

    r1 = RawListing(
        source="wallapop",
        external_id="wp-1",
        url="https://es.wallapop.com/item/1",
        title="Hyundai Kona 1.6 GDi HEV",
        make="Hyundai",
        model="Kona",
        year=2021,
        km=48500,
        effective_price=14900,
        price_cash=14900,
        fuel="Híbrido",
        power_hp=141,
        province="Málaga",
        has_camera=True,
        has_screen=True,
    )
    sc1 = score_listing(r1, s)
    lid1, is_new1, drop1 = db.upsert_listing(sc1)
    assert is_new1 is True
    assert drop1 == 0

    # Mismo coche publicado en coches.com con precio rebajado 600 EUR
    r2 = RawListing(
        source="coches_com",
        external_id="cc-99",
        url="https://www.coches.com/item/99",
        title="Hyundai Kona 1.6 GDi HEV DCT",
        make="Hyundai",
        model="Kona",
        year=2021,
        km=48600,
        effective_price=14300,
        price_cash=14300,
        fuel="Híbrido",
        power_hp=141,
        province="Málaga",
        has_camera=True,
        has_screen=True,
    )
    sc2 = score_listing(r2, s)
    lid2, is_new2, drop2 = db.upsert_listing(sc2)
    assert lid2 == lid1
    assert is_new2 is False
    assert drop2 == 600

    row = db.get_listing_by_id(lid1)
    assert row is not None
    assert row["price_drop_eur"] == 600
    assert any(a["source"] == "coches_com" for a in row["alt_urls"])

    # Favoritos y notas
    assert db.set_user_status(lid1, "favorite") is True
    assert db.set_user_note(lid1, "Llamar mañana") is True
    favs = db.get_listings(tab="favorites")
    assert len(favs) == 1
    assert favs[0]["user_note"] == "Llamar mañana"


def test_cash_price_not_overwritten_by_financed_duplicate(tmp_path):
    s = Settings()
    db = Database(tmp_path / "cash_shield.db")

    # 1. Wallapop trae contado confirmado 15.990 EUR (excepcion) y financiado 12.990 EUR
    r_cash = RawListing(
        source="wallapop",
        external_id="wp-10",
        url="https://es.wallapop.com/item/10",
        title="Skoda Scala 1.0 TSI DSG",
        make="Skoda",
        model="Scala",
        year=2022,
        km=74148,
        price_listed=12990,
        price_cash=15990,
        price_financed=12990,
        effective_price=15990,
        price_is_financed_only=False,
        fuel="Gasolina",
        power_hp=110,
        province="Málaga",
        has_camera=True,
        has_screen=True,
    )
    sc_cash = score_listing(r_cash, s)
    assert sc_cash is not None
    lid1, is_new1, _ = db.upsert_listing(sc_cash)
    assert is_new1 is True

    # 2. AutoScout24 trae el mismo coche pero solo con precio financiado 12.990 EUR
    r_fin = RawListing(
        source="autoscout24",
        external_id="as-10",
        url="https://www.autoscout24.es/anuncios/10",
        title="Skoda Scala 1.0 TSI DSG",
        make="Skoda",
        model="Scala",
        year=2022,
        km=74148,
        price_listed=12990,
        price_cash=None,
        price_financed=12990,
        effective_price=12990,
        price_is_financed_only=True,
        fuel="Gasolina",
        power_hp=110,
        province="Madrid",
    )
    sc_fin = score_listing(r_fin, s)
    assert sc_fin is not None
    lid2, is_new2, drop2 = db.upsert_listing(sc_fin)
    assert lid2 == lid1
    assert is_new2 is False
    assert drop2 == 0

    row = db.get_listing_by_id(lid1)
    assert row is not None
    assert row["effective_price"] == 15990
    assert row["price_cash"] == 15990
    assert row["price_is_financed_only"] is False
    assert row["price_drop_eur"] == 0


def test_prune_stale_listings(tmp_path):
    s = Settings()
    db = Database(tmp_path / "prune.db")

    r_old = RawListing(
        source="wallapop",
        external_id="old-act",
        url="https://example.com/old-act",
        title="Seat Ibiza DSG",
        make="SEAT",
        model="Ibiza",
        year=2020,
        km=50000,
        effective_price=13000,
        price_cash=13000,
        province="Málaga",
    )
    r_fav = RawListing(
        source="wallapop",
        external_id="old-fav",
        url="https://example.com/old-fav",
        title="Toyota Yaris Hybrid",
        make="Toyota",
        model="Yaris",
        year=2021,
        km=40000,
        effective_price=14000,
        price_cash=14000,
        province="Málaga",
    )
    lid_old, _, _ = db.upsert_listing(score_listing(r_old, s))
    lid_fav, _, _ = db.upsert_listing(score_listing(r_fav, s))
    db.set_user_status(lid_fav, "favorite")

    with db.connect() as conn:
        conn.execute("UPDATE listings SET last_seen_at = '2026-01-01T00:00:00+00:00'")

    pruned = db.prune_stale_listings(max_age_days=7)
    assert pruned == 1
    assert db.get_listing_by_id(lid_old)["user_status"] == "discarded"
    assert db.get_listing_by_id(lid_fav)["user_status"] == "favorite"


def test_fleet_clone_dedup_and_clean_db(tmp_path):
    s = Settings()
    db = Database(tmp_path / "fleet.db")

    # Dos clones de flota del mismo coche/concesionario/precio con distinto km (63k y 85k)
    y1 = RawListing(
        source="coches_com",
        external_id="cc-y1",
        url="https://www.coches.com/y1",
        title="Toyota Yaris 120H 1.5 Active Plus",
        make="Toyota",
        model="Yaris",
        year=2023,
        km=63728,
        effective_price=13490,
        price_cash=13490,
        fuel="Híbrido",
        power_hp=116,
        province="Baleares",
    )
    y2 = RawListing(
        source="coches_com",
        external_id="cc-y2",
        url="https://www.coches.com/y2",
        title="Toyota Yaris 120H 1.5 Active Plus",
        make="Toyota",
        model="Yaris",
        year=2023,
        km=85500,
        effective_price=13490,
        price_cash=13490,
        fuel="Híbrido",
        power_hp=116,
        province="Baleares",
    )
    lid1, is_new1, _ = db.upsert_listing(score_listing(y1, s))
    lid2, is_new2, _ = db.upsert_listing(score_listing(y2, s))
    assert is_new1 is True
    assert is_new2 is False
    assert lid2 == lid1

    # Insertar manualmente en SQL filas heredadas: 1 manual + 1 "Palmas, Las" + 2 duplicados
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO listings (source, external_id, fingerprint, url, title, make, model, year, km, effective_price, province, description, score, first_seen_at, last_seen_at)
            VALUES ('wallapop', 'man-1', 'x1', 'https://example.com/man', 'Ford Kuga 2017', 'Ford', 'Kuga', 2017, 85000, 14000, 'Sevilla', 'Cambio manual 6 vel', 60, '2026-12-08T00:00:00Z', '2026-12-08T00:00:00Z'),
                   ('coches_com', 'pal-1', 'x2', 'https://example.com/pal', 'DS DS3 Crossback', 'DS', 'DS3', 2022, 72000, 12900, 'Palmas, Las', '', 70, '2026-12-08T00:00:00Z', '2026-12-08T00:00:00Z')
            """
        )

    res = db.deduplicate_and_clean_db()
    assert res["removed_manual"] == 1
    assert res["removed_non_peninsula"] == 1
    all_rows = db.get_all_listings_for_export()
    assert len(all_rows) == 1
    assert any(a["url"] == "https://www.coches.com/y2" for a in all_rows[0]["alt_urls"])


def test_reconcile_and_rescore_purges_4seats_and_fixes_electric_mokka(tmp_path):
    s = Settings()
    db = Database(tmp_path / "reconcile.db")

    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO listings (
                source, external_id, fingerprint, url, title, make, model, year, km,
                effective_price, price_cash, fuel, dgt_label, province, description, score,
                first_seen_at, last_seen_at
            ) VALUES
            ('wallapop', 'wp-aygo', 'fp-aygo', 'https://es.wallapop.com/item/aygo', 'Toyota Aygo X Cross 1.0 Play', 'Toyota', 'Aygo X', 2023, 6340, 15399, 15399, 'Eléctrico', '0', 'Madrid', 'Elevalunas eléctricos', 78, '2026-12-08T00:00:00Z', '2026-12-08T00:00:00Z'),
            ('wallapop', 'wp-puretech', 'fp-pt', 'https://es.wallapop.com/item/pt', 'Peugeot 208 1.2 PureTech Allure', 'Peugeot', '208', 2020, 45000, 10500, 10500, 'Gasolina', 'C', 'Madrid', 'Correa humeda', 72, '2026-12-08T00:00:00Z', '2026-12-08T00:00:00Z'),
            ('wallapop', 'wp-corsa14', 'fp-c14', 'https://es.wallapop.com/item/corsa14', 'Opel Corsa 1.4 Selective Automático', 'Opel', 'Corsa', 2018, 62000, 9900, 9900, 'Eléctrico', '0', 'Barcelona', 'Gasolina automático con elevalunas eléctricos', 74, '2026-12-08T00:00:00Z', '2026-12-08T00:00:00Z')
            """
        )

    res = db.reconcile_and_rescore_db(s)
    assert res["removed"] == 2
    assert res["fixed_fuel"] >= 1
    rows = db.get_all_listings_for_export()
    assert len(rows) == 1
    assert rows[0]["external_id"] == "wp-corsa14"
    assert rows[0]["fuel"] == "Gasolina"
    assert rows[0]["dgt_label"] == "C"


def test_get_listings_budget_10k_filters_and_sorts(tmp_path):
    s = Settings()
    db = Database(tmp_path / "budget10.db")

    yaris_10k = score_listing(
        RawListing(
            source="coches_net",
            external_id="y10",
            url="https://example.com/y10",
            title="Toyota Yaris 1.5 Hybrid Style Automático",
            make="Toyota",
            model="Yaris",
            year=2018,
            km=68000,
            price_cash=9200,
            effective_price=9200,
            fuel="Híbrido",
            has_camera=True,
            has_screen=True,
            province="Málaga",
        ),
        s,
    )
    yaris_exc = score_listing(
        RawListing(
            source="coches_net",
            external_id="y10exc",
            url="https://example.com/y10exc",
            title="Toyota Yaris 1.5 Hybrid Feel! Automático",
            make="Toyota",
            model="Yaris",
            year=2020,
            km=52000,
            price_cash=10500,
            effective_price=10500,
            fuel="Híbrido",
            has_camera=True,
            has_screen=True,
            province="Málaga",
        ),
        s,
    )
    corolla_15k = score_listing(
        RawListing(
            source="coches_net",
            external_id="c15",
            url="https://example.com/c15",
            title="Toyota Corolla 125H Active Tech Automático",
            make="Toyota",
            model="Corolla",
            year=2021,
            km=55000,
            price_cash=13900,
            effective_price=13900,
            fuel="Híbrido",
            has_camera=True,
            has_screen=True,
            province="Málaga",
        ),
        s,
    )
    assert yaris_10k is not None and yaris_exc is not None and corolla_15k is not None

    db.upsert_listing(yaris_10k)
    db.upsert_listing(yaris_exc)
    db.upsert_listing(corolla_15k)

    rows_10k = db.get_listings(tab="ranking", budget="10k")
    assert len(rows_10k) == 2
    assert all(r["effective_price"] <= s.budget10_exception_max_price_eur for r in rows_10k)
    assert all(r["score_10k"] is not None for r in rows_10k)
    assert rows_10k[0]["score_10k"] >= rows_10k[1]["score_10k"]

    rows_15k = db.get_listings(tab="ranking", budget="15k")
    assert len(rows_15k) == 3


def test_verify_listings_liveness_purges_dead_and_keeps_live_or_blocked(tmp_path):
    import json
    import httpx
    from bot_coche.detail_enricher import verify_listings_liveness

    s = Settings()
    db = Database(tmp_path / "liveness.db")

    specs = [
        ("dead-404", "https://www.autoscout24.es/anuncios/dead-404", 41000, 2019),
        ("dead-410", "https://www.autoscout24.es/anuncios/dead-410", 52000, 2020),
        ("dead-wlp", "https://es.wallapop.com/item/yaris-sold-1", 63000, 2021),
        ("live-200", "https://www.autoscout24.es/anuncios/live-200", 34000, 2022),
        ("blocked-403", "https://www.autocasion.com/coches-segunda-mano/blocked-403", 74000, 2018),
    ]
    for eid, url, km_val, yr_val in specs:
        sc = score_listing(
            RawListing(
                source="wallapop" if "wallapop" in url else "autoscout24",
                external_id=eid,
                url=url,
                title=f"Toyota Yaris 1.5 Hybrid {eid}",
                make="Toyota",
                model="Yaris",
                year=yr_val,
                km=km_val,
                price_cash=11000,
                effective_price=11000,
                fuel="Híbrido",
            ),
            s,
        )
        assert sc is not None
        db.upsert_listing(sc)

    def _handler(request: httpx.Request) -> httpx.Response:
        u = str(request.url)
        if "dead-404" in u:
            return httpx.Response(404, request=request)
        if "dead-410" in u:
            return httpx.Response(410, request=request)
        if "yaris-sold-1" in u:
            nd = json.dumps({"props": {"pageProps": {"item": {"flags": {"sold": True}}}}})
            html = f'<html><script id="__NEXT_DATA__" type="application/json">{nd}</script></html>'
            return httpx.Response(200, text=html, request=request)
        if "blocked-403" in u:
            return httpx.Response(403, request=request)
        return httpx.Response(200, text="<html><body><h1>Toyota Yaris Hybrid disponible</h1></body></html>", request=request)

    transport = httpx.MockTransport(_handler)
    res = verify_listings_liveness(
        db,
        s,
        seen_keys=set(),
        max_checks=20,
        client_factory=lambda: httpx.Client(transport=transport),
    )
    assert res["checked"] == 5
    assert res["removed_dead"] == 3
    assert res["confirmed_live"] == 1
    assert res["skipped_blocked"] == 1

    surviving_ids = {r["external_id"] for r in db.get_all_listings_for_export()}
    assert surviving_ids == {"live-200", "blocked-403"}


