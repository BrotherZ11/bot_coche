"""Tests de finanzas, precio de mercado, etiquetas y revision previa de fichas."""

import json

import pytest

from bot_coche.analysis import analyze
from bot_coche.config import Settings
from bot_coche.database import Database
from bot_coche.detail_enricher import apply_cached_reviews, find_highlights
from bot_coche.finance import (
    Profile,
    compare_payment,
    extract_finance_offer,
    implied_tin,
    load_profile,
    monthly_payment,
    personal_quota,
    principal_for_payment,
    purchase_extras,
)
from bot_coche.market import Market, deal_label
from bot_coche.models import RawListing
from bot_coche.scoring import is_robotized_gearbox, score_listing
from bot_coche.scrapers.base import normalize_fuel
from bot_coche.scrapers.common import PortalBlocked, get_page
from bot_coche.scrapers.renew import parse_renew


def _car(price, year=2020, km=60000, i=0, **kw):
    return {
        "make": "Toyota", "model": "Yaris", "title": "Toyota Yaris Hybrid", "fuel": "Híbrido", "year": year, "km": km,
        "price_cash": price, "effective_price": price, "url": f"https://x/{price}-{km}-{i}", "seller_type": "concesionario", **kw,
    }


@pytest.fixture
def market():
    return Market([_car(13500 + i * 100, km=50000 + i * 2500, i=i) for i in range(10)])


def test_monthly_payment_known_value_and_inverse():
    assert monthly_payment(10000, 7.5, 60) == pytest.approx(200.38, abs=0.01)
    assert monthly_payment(6000, 0, 60) == 100
    assert principal_for_payment(200.38, 7.5, 60) == pytest.approx(10000, abs=1)
    assert implied_tin(10000, 200.38, 60) == pytest.approx(7.5, abs=0.02)
    assert implied_tin(10000, 100, 60) is None  # la cuota no cubre ni el capital: hay entrada o cuota final


def test_financed_discount_can_cost_more_than_paying_cash():
    res = compare_payment(13400, 12900, {"tin": 11.95})
    assert res["dealer_discount"] == 500
    assert res["dealer_total"] > res["loan_total"] > res["cash_total"]
    assert res["best"] == "prestamo"


def test_extract_finance_offer_ignores_warranty_months():
    text = "Garantía 24 meses. TIN 9,99 % TAE: 12,35% en 96 meses. Importe total adeudado: 17.480,50 €"
    assert extract_finance_offer("Garantía de 24 meses incluida") == {}
    offer = extract_finance_offer(text.replace("Garantía 24 meses. ", ""))
    assert offer == {"tin": 9.99, "tae": 12.35, "months": 96, "total": 17480}


def test_purchase_extras_by_seller_and_province():
    private = purchase_extras(10000, "particular", "Málaga")
    assert private["impuesto"] == 400 and private["viaje"] == 0
    assert "impuesto" not in purchase_extras(10000, "concesionario", "Madrid")


def test_market_reference_and_labels(market):
    for price, expected in ((11500, "chollo"), (12900, "buena"), (13900, "justo"), (15800, "caro"), (8500, "sospechoso")):
        row = _car(price)
        assert deal_label(row, market.reference(row))["label"] == expected, price


def test_financed_only_price_is_never_a_bargain(market):
    row = _car(9900, price_cash=None, price_is_financed_only=True)
    assert deal_label(row, market.reference(row))["label"] == "gancho"


def test_no_reference_without_comparables(market):
    row = _car(9000, title="Lada Niva", make="Lada", model="Niva")
    assert market.reference(row) is None
    assert deal_label(row, None)["label"] == "sin_datos"


def test_unreviewed_car_is_not_recommended_nor_chollo(market):
    row = _car(11500, score=85, score_breakdown={"fiabilidad": 12}, province="Málaga")
    pending = analyze(row, {}, market)
    assert (pending["deal"], pending["verified"], pending["recommended"]) == ("buena", False, False)
    done = analyze(row, {"status": "ok"}, market)
    assert (done["deal"], done["verified"], done["recommended"]) == ("chollo", True, True)
    assert done["rank"] > pending["rank"]


def test_financeable_amount_is_not_taken_as_price(market):
    res = analyze(_car(14500, price_financed=10000, score=70), {"status": "ok"}, market)
    assert res["payment"]["dealer_price"] == 14500


def test_review_is_cached_until_price_changes(tmp_path):
    db = Database(tmp_path / "r.db")
    raw = RawListing(source="clicars", external_id="1", url="https://x/1", title="Toyota Yaris", price_listed=12000, effective_price=12000)
    raw.price_cash = 13000
    raw.review = {
        "status": "ok", "at": "2099-01-01T00:00:00+00:00", "base": 12000, "flag": "", "finance_offer": {"tin": 9.9},
        "fields": {"price_cash": 13000, "effective_price": 13000, "price_is_financed_only": False},
    }
    assert db.save_reviews([raw]) == 1

    def fresh(price):
        return RawListing(source="clicars", external_id="1", url="https://x/1", title="Toyota Yaris", price_listed=price, effective_price=price)

    same, changed = fresh(12000), fresh(11500)
    assert apply_cached_reviews([same, changed], db.get_reviews()) == 1
    assert same.price_cash == 13000 and same.review["cached"] and same.finance_offer == {"tin": 9.9}
    assert not changed.review


def test_highlights():
    found = {h["text"]: h["type"] for h in find_highlights("Único propietario, libro de revisiones, coche importado de Alemania")}
    assert found["Único propietario"] == "good"
    assert found["Importado: pide historial de km"] == "warn"


def test_robotized_gearbox_is_penalised_not_hidden():
    amt = RawListing(source="a", external_id="1", url="u", title="Kia Picanto 1.0 Auto", make="Kia", model="Picanto", year=2022,
                     km=30000, price_cash=11500, effective_price=11500, fuel="Gasolina")
    assert is_robotized_gearbox(amt)
    scored = score_listing(amt, Settings())
    assert scored.score_breakdown["fiabilidad"] < 9
    assert "robotizado" in scored.warnings[0]
    aygo_x = RawListing(source="a", external_id="2", url="u", title="Toyota Aygo X 1.0 CVT", make="Toyota", model="Aygo X", year=2023)
    assert not is_robotized_gearbox(aygo_x)


def test_full_hybrid_is_not_plugin():
    assert normalize_fuel("Híbrido enchufable", "Renault Captur E-Tech full hybrid 145") == "Híbrido"


def test_profile_is_private_and_margin(tmp_path, monkeypatch):
    monkeypatch.delenv("PERFIL_JSON", raising=False)
    assert not load_profile(tmp_path / "no.json").is_set
    path = tmp_path / "perfil.json"
    path.write_text(json.dumps({"income": 2000, "expenses": 1000, "savings": 9000, "investing": 100, "running_costs": 200}), encoding="utf-8")
    profile = load_profile(path)
    assert profile.max_entry == 5000 and profile.monthly_margin == 700
    quota = personal_quota(10000, 500, profile)
    assert quota["entry"] == 4500
    assert quota["monthly"] == round(monthly_payment(5500, 7.5, 48))
    assert personal_quota(10000, 500, Profile()) is None


class _Client:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text

    def get(self, url):
        return self

    def raise_for_status(self):
        pass


def test_blocked_portals_are_respected():
    with pytest.raises(PortalBlocked):
        get_page(_Client(403), "u")
    with pytest.raises(PortalBlocked):
        get_page(_Client(200, "<h1>Pardon Our Interruption</h1>"), "u")
    assert get_page(_Client(404), "u") is None


def test_blocked_source_is_reported_and_left_alone(tmp_path, monkeypatch):
    import bot_coche.runner as runner

    calls = []

    def blocked(_):
        calls.append(1)
        raise PortalBlocked("HTTP 403")

    monkeypatch.setattr(runner, "SCRAPER_REGISTRY", {"vetado": blocked})
    cfg = Settings(db_path=tmp_path / "b.db", docs_dir=tmp_path / "docs")
    first = runner.run_scan(cfg, send_notifications=False, export_static=False)
    assert first.source_stats["vetado"]["status"] == "blocked"
    runner.run_scan(cfg, send_notifications=False, export_static=False)
    assert len(calls) == 1


def test_parse_renew():
    car = {
        "productId": "abc", "transmission": {"label": "Automático"}, "prices": [{"customerDisplayPrice": 14990}],
        "brand": {"label": "RENAULT"}, "model": {"label": "CLIO"}, "version": {"label": "Clio Techno E-Tech 145"},
        "mileage": 31000, "firstRegistrationDate": "2022-03-01", "energy": {"label": "Híbrido"}, "engine": {"powerOutputHp": 145},
        "vehicleExhibitionSite": {"address": {"postalCode": "29006", "locality": "MALAGA"}}, "equipments": [{"label": "Cámara de visión trasera"}],
        "financingInfo": {"financingOffers": [
            {"duration": 36, "monthlyPayment": 480, "downPayment": 0},
            {"duration": 60, "monthlyPayment": 330.5, "downPayment": 0},
            {"duration": 60, "monthlyPayment": 300, "downPayment": 1500},
        ]},
    }
    state = json.dumps(json.dumps({"page": {"data": [car, {**car, "productId": "m", "transmission": {"label": "Manual"}}]}}))
    items = parse_renew(f"<script>window.APP_STATE=JSON.parse({state});</script>")
    assert len(items) == 1
    it = items[0]
    assert (it.title, it.price_cash, it.year, it.province) == ("Renault Clio Techno E-Tech 145", 14990, 2022, "Málaga")
    assert it.finance_offer == {"monthly": 330.5, "months": 60}
    assert it.has_camera


def test_ds3_petrol_automatic_is_puretech():
    from bot_coche.scoring import check_mechanical_reliability

    ds3 = RawListing(source="a", external_id="1", url="u", title="DS 3 110 S&S EAT6 Be Chic", make="DS", model="3", year=2019, fuel="Gasolina")
    assert "PureTech" in check_mechanical_reliability(ds3)
    diesel = RawListing(source="a", external_id="1", url="u", title="DS 3 Crossback BlueHDi 130", make="DS", model="3", year=2023, fuel="Diésel")
    assert check_mechanical_reliability(diesel) is None


def test_price_history_noise_is_hidden():
    from bot_coche.runner import clean_price_history

    def hist(*prices):
        return [{"price": p, "seen_at": "2026-12-01"} for p in prices]

    assert clean_price_history(hist(14000, 13500, 13000)) == (hist(14000, 13500, 13000), False)
    assert clean_price_history(hist(9290, 8790, 9290, 8790, 9290)) == ([], True)
    assert clean_price_history(hist(8790, 8790, 8790, 8790)) == ([], True)


def test_duplicate_ad_of_same_site_is_not_a_price_drop(tmp_path):
    db = Database(tmp_path / "dup.db")

    def ad(ext, price):
        return score_listing(
            RawListing(source="autoscout24", external_id=ext, url=f"https://x/{ext}", title="Toyota Yaris 1.5 Hybrid", make="Toyota",
                       model="Yaris", year=2020, km=50000, price_cash=price, price_listed=price, effective_price=price, fuel="Híbrido"),
            Settings(),
        )

    lid, _, _ = db.upsert_listing(ad("a", 13500))
    assert db.upsert_listing(ad("b", 13000)) == (lid, False, 0)
    row = db.get_listing_by_id(lid)
    assert row["effective_price"] == 13500 and row["alt_urls"][0]["price"] == 13000
    assert db.upsert_listing(ad("a", 13000))[2] == 500


def test_hidden_robotized_gearboxes_are_rejected():
    from bot_coche.scoring import check_mechanical_reliability

    def car(title, year, fuel):
        make, model = title.split()[:2]
        return RawListing(source="a", external_id="1", url="u", title=title, make=make, model=model, year=year, fuel=fuel)

    assert "Dualogic" in check_mechanical_reliability(car("Fiat 500L 1.3 Mjt Aut. 85", 2014, "Diésel"))
    assert "ETG6" in check_mechanical_reliability(car("Peugeot 208 1.6 HDi Allure", 2014, "Diésel"))
    assert check_mechanical_reliability(car("Fiat 500X 1.4 DCT", 2018, "Gasolina")) is None
    assert check_mechanical_reliability(car("Peugeot 2008 BlueHDi 120 EAT6", 2017, "Diésel")) is None


def test_market_samples_skip_damaged_and_hook_prices(tmp_path):
    db = Database(tmp_path / "m.db")

    def ad(i, price, desc=""):
        return RawListing(source="a", external_id=str(i), url=f"https://x/{i}", title="Opel Astra", year=2018, km=70000, price_cash=price, description=desc)

    db.record_market_samples([ad(1, 11000), ad(2, 3900), ad(3, 7000, "motor roto, para piezas")])
    with db.connect() as conn:
        assert [r["url"] for r in conn.execute("SELECT url FROM market_samples")] == ["https://x/1"]


def test_unreviewed_backlog_is_opened_even_if_not_in_search(tmp_path, monkeypatch):
    import bot_coche.runner as runner

    cfg = Settings(db_path=tmp_path / "b.db", docs_dir=tmp_path / "docs")
    db = Database(cfg.db_path)

    def ad(ext, km, year=2020):
        return RawListing(source="autoscout24", external_id=ext, url=f"https://x/{ext}", title="Toyota Yaris 1.5 Hybrid", make="Toyota",
                          model="Yaris", year=year, km=km, price_cash=13500, price_listed=13500, effective_price=13500, fuel="Híbrido",
                          description="Precio al contado: 13.500 €")

    db.upsert_listing(score_listing(ad("abre", 40000), cfg))
    db.upsert_listing(score_listing(ad("falla", 80000, 2018), cfg))

    def fake_enrich(items, _settings):
        for item in items:
            if item.external_id == "abre":
                item.price_cash = 13500
                item.review = {"status": "ok", "base": 13500, "at": "2099-01-01T00:00:00+00:00", "fields": {}}
        return 1

    monkeypatch.setattr(runner, "enrich_listings", fake_enrich)
    monkeypatch.setattr(runner, "verify_listings_liveness", lambda *a, **k: {"removed_dead": 0})
    monkeypatch.setattr(runner, "SCRAPER_REGISTRY", {"autoscout24": lambda _s: [ad("nuevo", 60000, 2022)]})
    runner.run_scan(cfg, send_notifications=False)
    rows = {r["external_id"]: r for r in db.get_listings(tab="all")}
    assert rows["abre"]["analysis"]["verified"] is True
    assert rows["falla"]["price_cash"] == 13500 and rows["falla"]["analysis"]["verified"] is False
