"""Tests de endpoints del dashboard Starlette y exportacion estatica."""

import json
from starlette.testclient import TestClient

from bot_coche.config import Settings
from bot_coche.database import Database
from bot_coche.models import RawListing
from bot_coche.runner import export_static_ranking
from bot_coche.scoring import score_listing
from bot_coche.web.app import create_app


def test_dashboard_routes(tmp_path, monkeypatch):
    cfg = Settings(db_path=tmp_path / "web.db", docs_dir=tmp_path / "docs")
    db = Database(cfg.db_path)
    raw = RawListing(
        source="autoscout24",
        external_id="as-1",
        url="https://www.autoscout24.es/anuncios/test",
        title="Suzuki Swift 1.2 Dualjet GLX Auto",
        make="Suzuki",
        model="Swift",
        year=2021,
        km=31000,
        effective_price=13400,
        price_cash=13400,
        fuel="Híbrido",
        power_hp=83,
        province="Cádiz",
        has_camera=True,
        has_screen=True,
    )
    lid, _, _ = db.upsert_listing(score_listing(raw, cfg))

    app = create_app(cfg, with_scheduler=False)
    client = TestClient(app)

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "bot_coche" in r_home.text

    r_list = client.get("/api/listings?tab=ranking")
    assert r_list.status_code == 200
    data = r_list.json()
    assert len(data["items"]) == 1
    assert data["items"][0]["id"] == lid

    r_status = client.post(f"/api/listings/{lid}/status", json={"status": "favorite"})
    assert r_status.status_code == 200
    r_note = client.post(f"/api/listings/{lid}/note", json={"note": "Cerca de Setenil"})
    assert r_note.status_code == 200

    r_fav = client.get("/api/listings?tab=favorites")
    assert len(r_fav.json()["items"]) == 1
    assert r_fav.json()["items"][0]["user_note"] == "Cerca de Setenil"

    r_st = client.get("/api/status")
    assert r_st.status_code == 200
    assert r_st.json()["stats"]["favorites_count"] == 1

    # Verificar /api/export incluyendo excepciones y price_history
    exc_raw = RawListing(
        source="coches_com",
        external_id="cc-exc",
        url="https://www.coches.com/exc",
        title="Mazda CX-3 2.0 Skyactiv-G Auto",
        make="Mazda",
        model="CX-3",
        year=2021,
        km=108000,
        effective_price=15600,
        price_cash=15600,
        fuel="Gasolina",
        power_hp=121,
        province="Málaga",
    )
    db.upsert_listing(score_listing(exc_raw, cfg))

    r_exp = client.get("/api/export")
    assert r_exp.status_code == 200
    exp_data = r_exp.json()
    assert len(exp_data["items"]) == 2
    assert "price_history" in exp_data["items"][0]

    # Verificar export_static_ranking -> docs/index.html, data.json, styles.css, app.js
    export_static_ranking(db, cfg)
    assert (cfg.docs_dir / "index.html").exists()
    assert (cfg.docs_dir / "styles.css").exists()
    assert (cfg.docs_dir / "app.js").exists()
    data_json = json.loads((cfg.docs_dir / "data.json").read_text(encoding="utf-8"))
    assert len(data_json["items"]) == 2
    assert any(it["is_exception"] for it in data_json["items"])

    # Verificar POST /api/watchlist con mock de red y ruta temporal
    import bot_coche.scrapers.custom_watchlist as cw
    import bot_coche.web.app as web_app

    monkeypatch.setattr(cw, "DEFAULT_WATCHLIST_PATH", tmp_path / "watchlist.json")
    monkeypatch.setattr(
        web_app,
        "fetch_single_url",
        lambda u: RawListing(
            source="watchlist",
            external_id="w-1",
            url=u,
            title="MG 3 1.5Hybrid+ 195cv Acabado LUXURY",
            make="MG",
            model="3",
            year=2024,
            km=19000,
            price_listed=14990,
            price_cash=14990,
            effective_price=14990,
            fuel="Híbrido",
            power_hp=195,
            has_camera=True,
            has_screen=True,
            description="EL PRECIO ANUNCIADO NO ESTÁ VINCULADO A NINGUNA OBLIGACIÓN DE FINANCIACIÓN",
        ),
    )
    r_wl = client.post(
        "/api/watchlist",
        json={"url": "https://www.mpautomocion.com/autos/mg-3-test/"},
        headers={"Origin": "https://brotherz11.github.io"},
    )
    assert r_wl.status_code == 200
    assert r_wl.headers.get("access-control-allow-origin") == "https://brotherz11.github.io"
    wl_json = r_wl.json()
    assert wl_json["analyzed"] is True
    assert wl_json["accepted"] is True
    assert wl_json["rank_pos"] is not None
    assert wl_json["item"]["price_cash"] == 14990

    # Verificar rechazo explicado en espanol cuando el usuario sube un coche manual
    monkeypatch.setattr(
        web_app,
        "fetch_single_url",
        lambda u: RawListing(
            source="watchlist",
            external_id="w-man",
            url=u,
            title="Seat Ibiza 1.0 TSI Cambio Manual",
            year=2022,
            km=40000,
            price_cash=12500,
            effective_price=12500,
            transmission="Manual",
        ),
    )
    r_wl_bad = client.post("/api/watchlist", json={"url": "https://example.com/ibiza-manual"})
    assert r_wl_bad.status_code == 200
    assert r_wl_bad.json()["accepted"] is False
    assert "manual" in r_wl_bad.json()["rejection_reason"].lower()

    # Verificar arranque con lifespan + scheduler
    app_sched = create_app(cfg, with_scheduler=True)
    with TestClient(app_sched) as c_sched:
        r_sched = c_sched.get("/api/status")
        assert r_sched.status_code == 200
        assert r_sched.json()["next_run_at"] is not None


def test_dashboard_dual_budget_10k_and_switcher(tmp_path):
    cfg = Settings(db_path=tmp_path / "web10.db", docs_dir=tmp_path / "docs")
    db = Database(cfg.db_path)

    car_15k = score_listing(
        RawListing(
            source="autoscout24",
            external_id="c15-1",
            url="https://www.autoscout24.es/anuncios/c15",
            title="Suzuki Swift 1.2 Dualjet GLX Auto",
            make="Suzuki",
            model="Swift",
            year=2021,
            km=31000,
            effective_price=13400,
            price_cash=13400,
            fuel="Híbrido",
            power_hp=83,
            province="Málaga",
            has_camera=True,
            has_screen=True,
        ),
        cfg,
    )
    car_10k = score_listing(
        RawListing(
            source="coches_net",
            external_id="c10-1",
            url="https://www.coches.net/c10",
            title="Toyota Yaris 1.5 Hybrid Style Auto",
            make="Toyota",
            model="Yaris",
            year=2018,
            km=65000,
            effective_price=9400,
            price_cash=9400,
            fuel="Híbrido",
            power_hp=100,
            province="Málaga",
            has_camera=True,
            has_screen=True,
        ),
        cfg,
    )
    assert car_15k is not None and car_10k is not None
    db.upsert_listing(car_15k)
    db.upsert_listing(car_10k)

    app = create_app(cfg, with_scheduler=False)
    client = TestClient(app)

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert 'id="btn-budget-15k"' in r_home.text
    assert 'id="btn-budget-10k"' in r_home.text
    assert 'id="reliability-banner"' in r_home.text
    assert 'id="f-highrel"' in r_home.text

    r_10k = client.get("/api/listings?tab=ranking&budget=10k")
    assert r_10k.status_code == 200
    items_10k = r_10k.json()["items"]
    assert len(items_10k) == 1
    assert items_10k[0]["external_id"] == "c10-1"
    assert items_10k[0]["effective_price"] <= cfg.budget10_exception_max_price_eur

    r_15k = client.get("/api/listings?tab=ranking&budget=15k")
    assert r_15k.status_code == 200
    assert len(r_15k.json()["items"]) == 2

    export_static_ranking(db, cfg)
    html_text = (cfg.docs_dir / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-budget-15k"' in html_text
    assert 'id="btn-budget-10k"' in html_text
    assert 'id="reliability-banner"' in html_text


def test_profile_stays_local_and_out_of_public_files(tmp_path):
    cfg = Settings(db_path=tmp_path / "p.db", docs_dir=tmp_path / "docs")
    client = TestClient(create_app(cfg, with_scheduler=False))
    assert client.get("/api/profile").json() == {}
    assert client.post("/api/profile", json={"income": 4321.5, "nota": "texto"}).json() == {"ok": True}
    assert client.get("/api/profile").json() == {"income": 4321.5}
    # La web publica no puede leerlo aunque el servidor local este encendido
    assert client.get("/api/profile", headers={"Origin": "https://brotherz11.github.io"}).status_code == 403
    assert client.get("/api/profile", headers={"Host": "malicioso.example"}).status_code == 403

    export_static_ranking(Database(cfg.db_path), cfg)
    for path in cfg.docs_dir.iterdir():
        assert "4321" not in path.read_text(encoding="utf-8")


def test_watchlist_rejects_puretech_with_clear_reason(tmp_path, monkeypatch):
    from bot_coche.web import app as web_app

    import bot_coche.scrapers.custom_watchlist as cw

    # Sin esto la prueba escribe en el data/watchlist.json real
    monkeypatch.setattr(cw, "DEFAULT_WATCHLIST_PATH", tmp_path / "watchlist.json")
    cfg = Settings(db_path=tmp_path / "wpure.db", docs_dir=tmp_path / "docs")
    app = create_app(cfg, with_scheduler=False)
    client = TestClient(app)

    monkeypatch.setattr(
        web_app,
        "fetch_single_url",
        lambda u: RawListing(
            source="watchlist",
            external_id="w-pt",
            url=u,
            title="Peugeot 2008 1.2 PureTech Allure EAT8",
            make="Peugeot",
            model="2008",
            year=2021,
            km=42000,
            price_cash=13500,
            effective_price=13500,
            fuel="Gasolina",
        ),
    )
    r = client.post("/api/watchlist", json={"url": "https://example.com/2008-puretech"})
    assert r.status_code == 200
    body = r.json()
    assert body["analyzed"] is True
    assert body["accepted"] is False
    assert "puretech" in body["rejection_reason"].lower()


