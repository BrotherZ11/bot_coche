"""Tests para formato de alertas Top 10 con enlaces en Telegram y disparo desde runner."""

from bot_coche.config import Settings
from bot_coche.database import Database
from bot_coche.models import RawListing
from bot_coche.notifier import format_listing_caption, format_top10_ranking
from bot_coche.runner import run_scan
from bot_coche.scoring import score_listing


def test_top10_caption_and_ranking_message():
    row = {
        "id": 7,
        "source": "coches_com",
        "score": 82,
        "title": "Toyota Yaris 120H Active Tech",
        "url": "https://example.com/yaris-7",
        "effective_price": 13990,
        "price_cash": 13990,
        "km": 32000,
        "year": 2023,
        "fuel": "Híbrido",
        "dgt_label": "ECO",
        "power_hp": 116,
        "city": "Málaga",
        "province": "Málaga",
        "equipment_tags": ["Cámara", "Pantalla"],
        "pros": ["Muy cerca (Málaga)"],
        "warnings": [],
    }
    cap = format_listing_caption(row, reason="new", rank_pos=2)
    assert "¡ENTRA EN EL TOP 10 (#2)!" in cap
    assert "https://example.com/yaris-7" in cap

    msg = format_top10_ranking([row], highlight_ids={7}, dashboard_url="https://brotherz11.github.io/bot_coche/")
    assert "🥇 🆕" in msg
    assert '<a href="https://example.com/yaris-7">Toyota Yaris 120H Active Tech</a>' in msg
    assert "https://brotherz11.github.io/bot_coche/" in msg


def test_runner_sends_top10_when_new_car_enters_top10(tmp_path, monkeypatch):
    cfg = Settings(
        db_path=tmp_path / "t.db",
        docs_dir=tmp_path / "docs",
        telegram_bot_token="fake-token",
        telegram_chat_id="12345",
        dashboard_public_url="https://brotherz11.github.io/bot_coche/",
    )
    db = Database(cfg.db_path)
    # Pre-poblar con 1 coche para no estar en modo was_empty
    existing = RawListing(
        source="wallapop",
        external_id="old-1",
        url="https://example.com/old-1",
        title="Seat Ibiza 1.0 TSI DSG",
        make="SEAT",
        model="Ibiza",
        year=2018,
        km=85000,
        effective_price=12500,
        price_cash=12500,
        province="Sevilla",
    )
    db.upsert_listing(score_listing(existing, cfg))

    new_car = RawListing(
        source="syrsa_yamovil",
        external_id="new-1",
        url="https://example.com/new-1",
        title="Toyota Corolla 125H Active Tech",
        make="Toyota",
        model="Corolla",
        year=2022,
        km=28000,
        effective_price=14400,
        price_cash=14400,
        fuel="Híbrido",
        power_hp=122,
        province="Málaga",
        has_camera=True,
        has_screen=True,
    )

    import bot_coche.runner as runner_mod

    monkeypatch.setitem(runner_mod.SCRAPER_REGISTRY, "syrsa_yamovil", lambda s: [new_car])
    monkeypatch.setattr(runner_mod, "enrich_listings", lambda items, s: 0)

    sent_alerts = []
    sent_top10 = []
    monkeypatch.setattr(
        runner_mod.TelegramNotifier,
        "send_listing_alert",
        lambda self, row, reason="new", price_drop_delta=0, rank_pos=None: sent_alerts.append((row["external_id"], rank_pos)) or True,
    )
    monkeypatch.setattr(
        runner_mod.TelegramNotifier,
        "send_top10_ranking",
        lambda self, rows, highlight_ids=None, dashboard_url="": sent_top10.append((len(rows), highlight_ids, dashboard_url)) or True,
    )

    summary = run_scan(cfg, sources=["syrsa_yamovil"], send_notifications=True, export_static=False)
    assert summary.notified == 1
    assert sent_alerts == [("new-1", 1)]
    assert len(sent_top10) == 1
    assert sent_top10[0][0] == 2
    assert sent_top10[0][2] == "https://brotherz11.github.io/bot_coche/"
