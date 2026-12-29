"""Persistencia SQLite, deduplicacion multiplataforma e historial de precios."""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import Settings
from .models import RawListing, ScoredListing
from .scrapers.base import has_salvage_or_damage_text, infer_dgt_label, is_manual_car, normalize_fuel

MAKE_ALIASES = {
    "vw": "volkswagen",
    "volkswagen": "volkswagen",
    "mercedesbenz": "mercedes",
    "mercedes": "mercedes",
    "citroen": "citroen",
    "skoda": "skoda",
    "ssangyong": "ssangyong",
    "lynkco": "lynkco",
}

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


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def canonical_make_model(make: str, model: str, title: str) -> tuple[str, str]:
    """Normaliza marca y modelo eliminando alias, anos y duplicaciones de marca."""
    title_clean = re.sub(r"^[¡!¿?\s]*(?:s[oó]lo|oferta|ocasi[oó]n)?\s*(?:\d[\d.]*\s*km[!¡\s]*)?", "", _strip_accents(title).lower()).strip()
    tokens = re.findall(r"[a-z0-9]+", title_clean)

    m_raw = re.sub(r"[^a-z0-9]", "", _strip_accents(make).lower())
    if not m_raw and tokens:
        m_raw = tokens[0]
    make_c = MAKE_ALIASES.get(m_raw, m_raw)

    mod_raw = _strip_accents(model or "").lower()
    # Quitar anos (2014..2027) y tokens iguales a la marca del modelo
    mod_tokens = [
        t for t in re.findall(r"[a-z0-9]+", mod_raw)
        if not re.fullmatch(r"20[12]\d", t) and t != make_c and t != m_raw
    ]
    if not mod_tokens and len(tokens) > 1:
        for t in tokens[1:]:
            if not re.fullmatch(r"20[12]\d", t) and t != make_c and t != m_raw:
                mod_tokens.append(t)
                break
    mod_c = "".join(mod_tokens)
    # Casos como "ds3" cuando marca es "ds" -> "3", "mg3" cuando marca es "mg" -> "3"
    if make_c and mod_c.startswith(make_c) and len(mod_c) > len(make_c):
        mod_c = mod_c[len(make_c):]
    return make_c or "unknown", mod_c or "car"


def extract_dealer_ref(description: str) -> str:
    m = re.search(r"\bref\.?\s*[:#]?\s*(\d{6,})\b", description or "", re.I)
    return m.group(1) if m else ""


def compute_fingerprint(raw: RawListing) -> str:
    """Genera huella para detectar el mismo vehiculo publicado en varias webs."""
    make_c, mod_c = canonical_make_model(raw.make, raw.model, raw.title)
    year = str(raw.year or 0)
    if raw.km is not None:
        km_bucket = str((raw.km // 2000) * 2000)
        return f"{make_c}|{mod_c}|{year}|{km_bucket}"
    prov = re.sub(r"[^a-z0-9]", "", _strip_accents(raw.province or raw.city).lower())[:12]
    return f"{make_c}|{mod_c}|{year}|na|{prov}"


def _is_market_sample(raw: RawListing) -> bool:
    """Averiados, manuales y precios gancho falsearian el precio de mercado."""
    floor = 9500 if raw.year >= 2024 else 6000 if raw.year >= 2017 else 3500
    text = f"{raw.title} {raw.version} {raw.description}"
    return raw.price_cash >= floor and not has_salvage_or_damage_text(text) and not is_manual_car(
        raw.title, raw.version, raw.transmission, raw.description
    )


class Database:
    """Capa de acceso SQLite en modo WAL."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS listings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    url TEXT NOT NULL,
                    alt_urls_json TEXT NOT NULL DEFAULT '[]',
                    title TEXT NOT NULL,
                    make TEXT DEFAULT '',
                    model TEXT DEFAULT '',
                    version TEXT DEFAULT '',
                    year INTEGER,
                    km INTEGER,
                    price_listed INTEGER,
                    price_cash INTEGER,
                    price_financed INTEGER,
                    effective_price INTEGER,
                    price_is_financed_only INTEGER NOT NULL DEFAULT 0,
                    initial_price INTEGER,
                    price_drop_eur INTEGER NOT NULL DEFAULT 0,
                    transmission TEXT DEFAULT '',
                    fuel TEXT DEFAULT '',
                    power_hp INTEGER,
                    dgt_label TEXT DEFAULT '',
                    city TEXT DEFAULT '',
                    province TEXT DEFAULT '',
                    region TEXT DEFAULT '',
                    seller_type TEXT DEFAULT '',
                    seller_name TEXT DEFAULT '',
                    image_url TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    has_camera INTEGER NOT NULL DEFAULT 0,
                    has_screen INTEGER NOT NULL DEFAULT 0,
                    has_sensors INTEGER NOT NULL DEFAULT 0,
                    equipment_status TEXT DEFAULT 'sin_confirmar',
                    equipment_tags_json TEXT NOT NULL DEFAULT '[]',
                    is_super_deal INTEGER NOT NULL DEFAULT 0,
                    price_evaluation INTEGER,
                    score INTEGER NOT NULL DEFAULT 0,
                    score_breakdown_json TEXT NOT NULL DEFAULT '{}',
                    pros_json TEXT NOT NULL DEFAULT '[]',
                    warnings_json TEXT NOT NULL DEFAULT '[]',
                    is_exception INTEGER NOT NULL DEFAULT 0,
                    exception_reason TEXT DEFAULT '',
                    exception_worthy INTEGER NOT NULL DEFAULT 0,
                    score_10k INTEGER,
                    is_exception_10k INTEGER NOT NULL DEFAULT 0,
                    exception_reason_10k TEXT DEFAULT '',
                    exception_worthy_10k INTEGER NOT NULL DEFAULT 0,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    notified_at TEXT,
                    last_notified_price INTEGER,
                    user_status TEXT NOT NULL DEFAULT 'active',
                    user_note TEXT NOT NULL DEFAULT '',
                    raw_json TEXT NOT NULL DEFAULT '{}',
                    UNIQUE(source, external_id)
                );

                CREATE INDEX IF NOT EXISTS idx_listings_fingerprint ON listings(fingerprint);
                CREATE INDEX IF NOT EXISTS idx_listings_score ON listings(score DESC);
                CREATE INDEX IF NOT EXISTS idx_listings_status ON listings(user_status);

                CREATE TABLE IF NOT EXISTS price_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    listing_id INTEGER NOT NULL,
                    price INTEGER NOT NULL,
                    seen_at TEXT NOT NULL,
                    FOREIGN KEY(listing_id) REFERENCES listings(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS source_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    found_count INTEGER NOT NULL DEFAULT 0,
                    new_count INTEGER NOT NULL DEFAULT 0,
                    error_message TEXT DEFAULT ''
                );

                -- Revision completa de cada ficha: evita releer la misma pagina en cada escaneo
                CREATE TABLE IF NOT EXISTS reviews (
                    url TEXT PRIMARY KEY,
                    reviewed_at TEXT NOT NULL,
                    data_json TEXT NOT NULL
                );

                -- Todos los precios vistos (tambien los de coches descartados) para estimar el mercado
                CREATE TABLE IF NOT EXISTS market_samples (
                    url TEXT PRIMARY KEY,
                    make TEXT, model TEXT, title TEXT, fuel TEXT,
                    year INTEGER, km INTEGER, price_cash INTEGER,
                    seen_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            for col_def in (
                "ALTER TABLE listings ADD COLUMN score_10k INTEGER",
                "ALTER TABLE listings ADD COLUMN is_exception_10k INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE listings ADD COLUMN exception_reason_10k TEXT DEFAULT ''",
                "ALTER TABLE listings ADD COLUMN exception_worthy_10k INTEGER NOT NULL DEFAULT 0",
                "ALTER TABLE listings ADD COLUMN finance_offer_json TEXT NOT NULL DEFAULT '{}'",
                "ALTER TABLE listings ADD COLUMN analysis_json TEXT NOT NULL DEFAULT '{}'",
            ):
                try:
                    conn.execute(col_def)
                except sqlite3.OperationalError:
                    pass
            conn.execute("CREATE INDEX IF NOT EXISTS idx_listings_score10k ON listings(score_10k DESC)")

    def count_listings(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM listings").fetchone()
            return int(row["c"]) if row else 0

    def get_meta(self, key: str, default: str = "") -> str:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM bot_meta WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO bot_meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    # ------------------------------------------------ Revisiones y mercado
    def get_reviews(self, max_age_hours: int = 72) -> dict[str, dict[str, Any]]:
        """Revisiones de ficha todavia vigentes, por URL."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=max_age_hours)).replace(microsecond=0).isoformat()
        with self.connect() as conn:
            rows = conn.execute("SELECT url, data_json FROM reviews WHERE reviewed_at >= ?", (cutoff,)).fetchall()
        return {r["url"]: json.loads(r["data_json"]) for r in rows}

    def save_reviews(self, listings: list[RawListing]) -> int:
        fresh = [r for r in listings if r.review and not r.review.get("cached")]
        with self.connect() as conn:
            conn.executemany(
                "INSERT INTO reviews (url, reviewed_at, data_json) VALUES (?, ?, ?) "
                "ON CONFLICT(url) DO UPDATE SET reviewed_at = excluded.reviewed_at, data_json = excluded.data_json",
                [(r.url, r.review.get("at") or utc_now_iso(), json.dumps(r.review, ensure_ascii=False)) for r in fresh],
            )
            cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).replace(microsecond=0).isoformat()
            conn.execute("DELETE FROM reviews WHERE reviewed_at < ?", (cutoff,))
        return len(fresh)

    def record_market_samples(self, listings: list[RawListing], max_age_days: int = 21) -> None:
        now = utc_now_iso()
        rows = [
            (r.url, r.make, r.model, r.title, r.fuel, r.year, r.km, r.price_cash, now)
            for r in listings
            if r.price_cash and not r.price_is_financed_only and r.year and r.km and _is_market_sample(r)
        ]
        with self.connect() as conn:
            conn.executemany("INSERT OR REPLACE INTO market_samples VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
            cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).replace(microsecond=0).isoformat()
            conn.execute("DELETE FROM market_samples WHERE seen_at < ?", (cutoff,))

    def analyze_all(self) -> dict[str, int]:
        """Calcula mercado, etiqueta, coste de compra y revision de todos los coches guardados."""
        from .analysis import analyze
        from .market import Market

        reviews = self.get_reviews(max_age_hours=24 * 30)
        counts: dict[str, int] = {}
        with self.connect() as conn:
            samples = [dict(r) for r in conn.execute("SELECT * FROM market_samples")]
            rows = [self._hydrate_row(r) for r in conn.execute("SELECT * FROM listings")]
            market = Market([*samples, *rows])
            updates = []
            for row in rows:
                urls = [row["url"], *(a.get("url") for a in row["alt_urls"])]
                review = next((reviews[u] for u in urls if u in reviews), {})
                result = analyze(row, review, market)
                counts[result["deal"]] = counts.get(result["deal"], 0) + 1
                updates.append((json.dumps(result, ensure_ascii=False), row["id"]))
            conn.executemany("UPDATE listings SET analysis_json = ? WHERE id = ?", updates)
        return counts

    def set_finance_offers(self, offers: dict[int, dict[str, Any]]) -> None:
        with self.connect() as conn:
            conn.executemany(
                "UPDATE listings SET finance_offer_json = ? WHERE id = ?",
                [(json.dumps(o, ensure_ascii=False), i) for i, o in offers.items()],
            )

    def upsert_listing(self, scored: ScoredListing) -> tuple[int, bool, int]:
        """Inserta o actualiza anuncio. Retorna (listing_id, is_new, price_drop_delta)."""
        raw = scored.raw
        now = utc_now_iso()
        fp = compute_fingerprint(raw)
        price = raw.effective_price or raw.price_listed

        with self.connect() as conn:
            existing = conn.execute(
                "SELECT * FROM listings WHERE source = ? AND external_id = ?",
                (raw.source, raw.external_id),
            ).fetchone()

            if existing is None:
                dealer_ref = extract_dealer_ref(raw.description)
                if dealer_ref:
                    existing = conn.execute(
                        "SELECT * FROM listings WHERE description LIKE ? LIMIT 1",
                        (f"%{dealer_ref}%",),
                    ).fetchone()

            if existing is None and raw.year:
                existing = conn.execute(
                    "SELECT * FROM listings WHERE fingerprint = ? LIMIT 1",
                    (fp,),
                ).fetchone()

            # Deteccion de clones de flota en la misma plataforma/provincia y mismo precio (~300 EUR)
            if existing is None and raw.year and price:
                make_c, mod_c = canonical_make_model(raw.make, raw.model, raw.title)
                prov_norm = re.sub(r"[^a-z0-9]", "", _strip_accents(raw.province or "").lower())
                same_src_rows = conn.execute(
                    "SELECT * FROM listings WHERE source = ? AND year = ? AND user_status != 'discarded'",
                    (raw.source, raw.year),
                ).fetchall()
                for cand in same_src_rows:
                    c_make, c_mod = canonical_make_model(cand["make"], cand["model"], cand["title"])
                    c_prov = re.sub(r"[^a-z0-9]", "", _strip_accents(cand["province"] or "").lower())
                    c_price = cand["effective_price"] or cand["price_listed"]
                    if c_make == make_c and c_mod == mod_c and c_prov == prov_norm and c_price and abs(c_price - price) <= 300:
                        existing = cand
                        break

            if existing is None:
                cur = conn.execute(
                    """
                    INSERT INTO listings (
                        source, external_id, fingerprint, url, alt_urls_json,
                        title, make, model, version, year, km,
                        price_listed, price_cash, price_financed, effective_price, price_is_financed_only,
                        initial_price, price_drop_eur,
                        transmission, fuel, power_hp, dgt_label,
                        city, province, region, seller_type, seller_name,
                        image_url, description,
                        has_camera, has_screen, has_sensors, equipment_status, equipment_tags_json,
                        is_super_deal, price_evaluation,
                        score, score_breakdown_json, pros_json, warnings_json,
                        is_exception, exception_reason, exception_worthy,
                        score_10k, is_exception_10k, exception_reason_10k, exception_worthy_10k,
                        first_seen_at, last_seen_at, raw_json
                    ) VALUES (?, ?, ?, ?, '[]', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        raw.source,
                        raw.external_id,
                        fp,
                        raw.url,
                        raw.title,
                        raw.make,
                        raw.model,
                        raw.version,
                        raw.year,
                        raw.km,
                        raw.price_listed,
                        raw.price_cash,
                        raw.price_financed,
                        price,
                        1 if raw.price_is_financed_only else 0,
                        price,
                        raw.transmission,
                        raw.fuel,
                        raw.power_hp,
                        raw.dgt_label,
                        raw.city,
                        raw.province,
                        raw.region,
                        raw.seller_type,
                        raw.seller_name,
                        raw.image_url,
                        raw.description[:2500],
                        1 if raw.has_camera else 0,
                        1 if raw.has_screen else 0,
                        1 if raw.has_sensors else 0,
                        raw.equipment_status,
                        json.dumps(raw.equipment_tags, ensure_ascii=False),
                        1 if raw.is_super_deal else 0,
                        raw.price_evaluation,
                        scored.score,
                        json.dumps(scored.score_breakdown, ensure_ascii=False),
                        json.dumps(scored.pros, ensure_ascii=False),
                        json.dumps(scored.warnings, ensure_ascii=False),
                        1 if scored.is_exception else 0,
                        scored.exception_reason,
                        1 if scored.exception_worthy else 0,
                        scored.score_10k,
                        1 if scored.is_exception_10k else 0,
                        scored.exception_reason_10k,
                        1 if scored.exception_worthy_10k else 0,
                        now,
                        now,
                        json.dumps(raw.raw_data, ensure_ascii=False)[:4000],
                    ),
                )
                listing_id = int(cur.lastrowid)
                if price:
                    conn.execute(
                        "INSERT INTO price_history (listing_id, price, seen_at) VALUES (?, ?, ?)",
                        (listing_id, price, now),
                    )
                return listing_id, True, 0

            # Actualizacion de anuncio existente o duplicado en otra web
            listing_id = int(existing["id"])
            alt_urls: list[dict[str, str]] = json.loads(existing["alt_urls_json"] or "[]")
            other_ad = raw.url != existing["url"]
            if other_ad:
                alt_urls = [a for a in alt_urls if a.get("url") != raw.url]
                alt_urls.append({"source": raw.source, "url": raw.url, "price": raw.price_cash or price})

            old_price = existing["effective_price"]
            old_cash = existing["price_cash"]
            old_fin_only = bool(existing["price_is_financed_only"])
            incoming_cash = raw.price_cash
            incoming_fin_only = bool(raw.price_is_financed_only)

            # Blindaje economico: nunca sobrescribir un precio al contado confirmado con uno financiado de OTRA fuente
            # ni el de este anuncio con el de otro repetido de la misma web (daba falsas bajadas de precio)
            keep_existing_cash = (
                other_ad
                and old_cash is not None
                and not old_fin_only
                and (raw.source == existing["source"] or incoming_fin_only or incoming_cash is None)
            )
            if keep_existing_cash:
                best_price = old_cash
                best_cash = old_cash
                best_fin = raw.price_financed or existing["price_financed"]
                best_fin_only = 0
                best_score = existing["score"]
                best_breakdown = existing["score_breakdown_json"]
                best_pros = existing["pros_json"]
                best_warnings = existing["warnings_json"]
                best_is_exc = existing["is_exception"]
                best_exc_reason = existing["exception_reason"]
                best_exc_worthy = existing["exception_worthy"]
                best_score_10k = existing["score_10k"]
                best_is_exc_10k = existing["is_exception_10k"]
                best_exc_reason_10k = existing["exception_reason_10k"]
                best_exc_worthy_10k = existing["exception_worthy_10k"]
            else:
                best_price = price if price is not None else old_price
                best_cash = incoming_cash if incoming_cash is not None else (None if incoming_fin_only else old_cash)
                best_fin = raw.price_financed or existing["price_financed"]
                best_fin_only = 1 if incoming_fin_only else 0
                best_score = scored.score
                best_breakdown = json.dumps(scored.score_breakdown, ensure_ascii=False)
                best_pros = json.dumps(scored.pros, ensure_ascii=False)
                best_warnings = json.dumps(scored.warnings, ensure_ascii=False)
                best_is_exc = 1 if scored.is_exception else 0
                best_exc_reason = scored.exception_reason
                best_exc_worthy = 1 if scored.exception_worthy else 0
                best_score_10k = scored.score_10k
                best_is_exc_10k = 1 if scored.is_exception_10k else 0
                best_exc_reason_10k = scored.exception_reason_10k
                best_exc_worthy_10k = 1 if scored.exception_worthy_10k else 0

            initial_price = existing["initial_price"] or best_price or old_price
            price_drop_delta = 0
            total_drop = int(existing["price_drop_eur"] or 0)

            comparable_drop = (
                raw.source == existing["source"]
                or (old_cash is not None and not old_fin_only and incoming_cash is not None and not incoming_fin_only)
            )
            if comparable_drop and best_price and old_price and best_price < old_price:
                price_drop_delta = old_price - best_price
                if initial_price and initial_price > best_price:
                    total_drop = initial_price - best_price
                conn.execute(
                    "INSERT INTO price_history (listing_id, price, seen_at) VALUES (?, ?, ?)",
                    (listing_id, best_price, now),
                )
            elif best_price and not old_price:
                conn.execute(
                    "INSERT INTO price_history (listing_id, price, seen_at) VALUES (?, ?, ?)",
                    (listing_id, best_price, now),
                )

            # Preservar el mejor nivel de equipamiento ya detectado
            has_cam = bool(existing["has_camera"]) or raw.has_camera
            has_scr = bool(existing["has_screen"]) or raw.has_screen
            has_sen = bool(existing["has_sensors"]) or raw.has_sensors
            eq_status = existing["equipment_status"]
            if raw.equipment_status == "confirmado" or (has_cam or has_scr or has_sen):
                eq_status = "confirmado"
            elif raw.equipment_status == "probable" and eq_status == "sin_confirmar":
                eq_status = "probable"

            merged_tags = sorted(
                set(json.loads(existing["equipment_tags_json"] or "[]")) | set(raw.equipment_tags)
            )
            best_desc = raw.description if len(raw.description) > len(existing["description"] or "") else existing["description"]
            best_img = raw.image_url or existing["image_url"]

            conn.execute(
                """
                UPDATE listings SET
                    alt_urls_json = ?,
                    title = CASE WHEN length(?) > length(title) THEN ? ELSE title END,
                    km = COALESCE(?, km),
                    price_listed = COALESCE(?, price_listed),
                    price_cash = ?,
                    price_financed = ?,
                    effective_price = ?,
                    price_is_financed_only = ?,
                    initial_price = COALESCE(initial_price, ?),
                    price_drop_eur = ?,
                    power_hp = COALESCE(?, power_hp),
                    fuel = CASE WHEN ? != '' THEN ? ELSE fuel END,
                    dgt_label = CASE WHEN ? != '' THEN ? ELSE dgt_label END,
                    city = CASE WHEN city = '' THEN ? ELSE city END,
                    province = CASE WHEN province = '' OR province LIKE '{%' THEN ? ELSE province END,
                    image_url = ?,
                    description = ?,
                    has_camera = ?,
                    has_screen = ?,
                    has_sensors = ?,
                    equipment_status = ?,
                    equipment_tags_json = ?,
                    is_super_deal = MAX(is_super_deal, ?),
                    score = ?,
                    score_breakdown_json = ?,
                    pros_json = ?,
                    warnings_json = ?,
                    is_exception = ?,
                    exception_reason = ?,
                    exception_worthy = ?,
                    score_10k = ?,
                    is_exception_10k = ?,
                    exception_reason_10k = ?,
                    exception_worthy_10k = ?,
                    last_seen_at = ?
                WHERE id = ?
                """,
                (
                    json.dumps(alt_urls, ensure_ascii=False),
                    raw.title,
                    raw.title,
                    raw.km,
                    raw.price_listed,
                    best_cash,
                    best_fin,
                    best_price,
                    best_fin_only,
                    initial_price,
                    total_drop,
                    raw.power_hp,
                    raw.fuel,
                    raw.fuel,
                    raw.dgt_label,
                    raw.dgt_label,
                    raw.city,
                    raw.province,
                    best_img,
                    (best_desc or "")[:2500],
                    1 if has_cam else 0,
                    1 if has_scr else 0,
                    1 if has_sen else 0,
                    eq_status,
                    json.dumps(merged_tags, ensure_ascii=False),
                    1 if raw.is_super_deal else 0,
                    best_score,
                    best_breakdown,
                    best_pros,
                    best_warnings,
                    best_is_exc,
                    best_exc_reason,
                    best_exc_worthy,
                    best_score_10k,
                    best_is_exc_10k,
                    best_exc_reason_10k,
                    best_exc_worthy_10k,
                    now,
                    listing_id,
                ),
            )
            return listing_id, False, price_drop_delta

    def mark_notified(self, listing_id: int, price: int | None) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                "UPDATE listings SET notified_at = ?, last_notified_price = ? WHERE id = ?",
                (now, price, listing_id),
            )

    def record_source_run(
        self,
        source: str,
        started_at: str,
        finished_at: str,
        status: str,
        found_count: int = 0,
        new_count: int = 0,
        error_message: str = "",
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO source_runs (source, started_at, finished_at, status, found_count, new_count, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (source, started_at, finished_at, status, found_count, new_count, error_message[:500]),
            )

    def get_latest_source_runs(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT sr.*
                FROM source_runs sr
                INNER JOIN (
                    SELECT source, MAX(id) AS max_id FROM source_runs GROUP BY source
                ) latest ON sr.id = latest.max_id
                ORDER BY sr.source
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def set_user_status(self, listing_id: int, status: str) -> bool:
        if status not in ("active", "favorite", "discarded"):
            raise ValueError(f"Estado invalido: {status}")
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE listings SET user_status = ? WHERE id = ?",
                (status, listing_id),
            )
            return cur.rowcount > 0

    def set_user_note(self, listing_id: int, note: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE listings SET user_note = ? WHERE id = ?",
                (note.strip()[:1000], listing_id),
            )
            return cur.rowcount > 0

    def get_listing_by_id(self, listing_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
            return self._hydrate_row(row) if row else None

    def get_listings(
        self,
        tab: str = "ranking",
        source: str = "",
        andalucia_only: bool = False,
        camera_only: bool = False,
        cash_only: bool = False,
        q: str = "",
        min_score: int = 0,
        limit: int = 100,
        budget: str = "15k",
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        is_10k = budget == "10k"

        if tab == "discarded":
            clauses.append("user_status = 'discarded'")
        else:
            clauses.append("user_status != 'discarded'")

        if is_10k:
            clauses.append("score_10k IS NOT NULL")

        exc_col = "is_exception_10k" if is_10k else "is_exception"
        worthy_col = "exception_worthy_10k" if is_10k else "exception_worthy"
        score_col = "score_10k" if is_10k else "score"

        if tab == "all":
            pass
        elif tab == "ranking":
            clauses.append(f"({exc_col} = 0 OR {worthy_col} = 1)")
        elif tab == "budget":
            clauses.append(f"{exc_col} = 0")
        elif tab == "exceptions":
            clauses.append(f"{exc_col} = 1")
        elif tab == "favorites":
            clauses.append("user_status = 'favorite'")
        elif tab == "drops":
            clauses.append("price_drop_eur > 0")

        if source:
            clauses.append("source = ?")
            params.append(source)

        if andalucia_only:
            clauses.append(
                "lower(province) IN ('malaga', 'málaga', 'cadiz', 'cádiz', 'sevilla', 'cordoba', 'córdoba', 'granada', 'huelva', 'jaen', 'jaén', 'almeria', 'almería')"
            )

        if camera_only:
            clauses.append("(has_camera = 1 OR has_screen = 1)")

        if cash_only:
            clauses.append("price_is_financed_only = 0")

        if min_score > 0:
            clauses.append(f"{score_col} >= ?")
            params.append(min_score)

        if q.strip():
            like = f"%{q.strip()}%"
            clauses.append("(title LIKE ? OR make LIKE ? OR model LIKE ? OR city LIKE ? OR province LIKE ? OR description LIKE ?)")
            params.extend([like, like, like, like, like, like])

        where_sql = " AND ".join(clauses) if clauses else "1=1"
        order_sql = (
            f"price_drop_eur DESC, {score_col} DESC"
            if tab == "drops"
            else f"{score_col} DESC, effective_price ASC"
        )

        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM listings WHERE {where_sql} ORDER BY {order_sql} LIMIT ?",
                (*params, limit),
            ).fetchall()
            return [self._hydrate_row(r) for r in rows]

    def get_best(self, budget: str = "15k", limit: int = 10, verified_only: bool = True) -> list[dict[str, Any]]:
        """Mejores coches ya revisados: calidad del coche ajustada por lo bien que esta de precio."""
        rows = self.get_listings(tab="ranking", budget=budget, limit=2000)
        is_10k = budget == "10k"

        def _rank(row: dict[str, Any]) -> tuple[int, int]:
            score = int((row.get("score_10k") if is_10k else row.get("score")) or 0)
            rank = row["analysis"].get("rank")
            return (score if rank is None else score + int(rank) - int(row.get("score") or 0), -int(row["effective_price"] or 0))

        if verified_only:
            rows = [r for r in rows if r["analysis"].get("verified") and r["analysis"].get("deal") != "sospechoso"]
        return sorted(rows, key=_rank, reverse=True)[:limit]

    def get_all_listings_for_export(self, limit: int = 2000) -> list[dict[str, Any]]:
        """Devuelve todos los coches (activos, favoritos, excepciones y descartados) con su historial de precios."""
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM listings ORDER BY score DESC, effective_price ASC LIMIT ?",
                (limit,),
            ).fetchall()
            hist_rows = conn.execute(
                "SELECT listing_id, price, seen_at FROM price_history ORDER BY seen_at ASC, id ASC"
            ).fetchall()

        history_map: dict[int, list[dict[str, Any]]] = {}
        for hr in hist_rows:
            history_map.setdefault(int(hr["listing_id"]), []).append(
                {"price": int(hr["price"]), "seen_at": str(hr["seen_at"])}
            )

        items: list[dict[str, Any]] = []
        for r in rows:
            item = self._hydrate_row(r)
            item["price_history"] = history_map.get(int(item["id"]), [])
            items.append(item)
        return items

    def prune_stale_listings(self, max_age_days: int = 7) -> int:
        """Marca como descartados anuncios activos no vistos en >max_age_days."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).replace(microsecond=0).isoformat()
        with self.connect() as conn:
            cur = conn.execute(
                """
                UPDATE listings
                SET user_status = 'discarded'
                WHERE user_status = 'active' AND last_seen_at < ?
                """,
                (cutoff,),
            )
            return cur.rowcount

    def deduplicate_and_clean_db(self) -> dict[str, int]:
        """Elimina manuales colados, excluidos de Canarias/Ceuta/Melilla y fusiona duplicados/clones de flota."""
        removed_manual = 0
        removed_non_peninsula = 0
        fixed_dgt_labels = 0
        merged_dupes = 0

        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM listings").fetchall()
            to_delete_ids: set[int] = set()

            for r in rows:
                if r["user_status"] == "favorite":
                    continue
                prov_l = _strip_accents(r["province"] or "").lower()
                city_l = _strip_accents(r["city"] or "").lower()
                if any(sub in prov_l or sub in city_l for sub in NON_PENINSULA_SUBSTRINGS):
                    to_delete_ids.add(int(r["id"]))
                    removed_non_peninsula += 1
                    continue
                if is_manual_car(r["title"], r["version"] or "", r["transmission"] or "", r["description"] or ""):
                    to_delete_ids.add(int(r["id"]))
                    removed_manual += 1

            if to_delete_ids:
                conn.executemany("DELETE FROM listings WHERE id = ?", [(i,) for i in to_delete_ids])

            # Limpiar provincias corruptas y etiquetas ECO falsas heredadas en Gasolina/Diésel puros
            surviving_rows = conn.execute("SELECT id, title, version, description, fuel, year, dgt_label, province FROM listings").fetchall()
            for sr in surviving_rows:
                rid = int(sr["id"])
                if sr["province"] and len(sr["province"]) > 45:
                    conn.execute("UPDATE listings SET province = '' WHERE id = ?", (rid,))
                fuel_l = _strip_accents(sr["fuel"] or "").lower()
                if sr["dgt_label"] == "ECO" and fuel_l in ("gasolina", "diesel"):
                    blob = _strip_accents(f"{sr['title']} {sr['version'] or ''} {sr['description'] or ''}").lower()
                    if not re.search(r"\b(?:hibrid|hybrid|mhev|hev|glp|gnc|bifuel|e-tech|48v|mild)\b", blob):
                        fixed_dgt = infer_dgt_label(sr["fuel"], sr["year"])
                        if fixed_dgt != "ECO":
                            conn.execute(
                                "UPDATE listings SET dgt_label = ?, score = MAX(0, score - 2) WHERE id = ?",
                                (fixed_dgt, rid),
                            )
                            fixed_dgt_labels += 1

            # Recargar activos para fusionar duplicados y clones de flota
            active_rows = [
                dict(r)
                for r in conn.execute("SELECT * FROM listings WHERE user_status != 'discarded'").fetchall()
            ]

            def _winner_key(row: dict[str, Any]) -> tuple:
                return (
                    1 if row["user_status"] == "favorite" else 0,
                    1 if not row["price_is_financed_only"] else 0,
                    int(row["score"] or 0),
                    -(int(row["km"]) if row["km"] is not None else 999999),
                    -(int(row["effective_price"]) if row["effective_price"] is not None else 999999),
                )

            def _merge_group(group: list[dict[str, Any]]) -> None:
                nonlocal merged_dupes
                if len(group) < 2:
                    return
                group_sorted = sorted(group, key=_winner_key, reverse=True)
                winner = group_sorted[0]
                winner_id = int(winner["id"])
                alt_urls: list[dict[str, str]] = json.loads(winner.get("alt_urls_json") or "[]")
                known_urls = {winner["url"]} | {a.get("url") for a in alt_urls if a.get("url")}

                for loser in group_sorted[1:]:
                    lid = int(loser["id"])
                    if lid == winner_id:
                        continue
                    if loser["url"] not in known_urls:
                        alt_urls.append({"source": loser["source"], "url": loser["url"]})
                        known_urls.add(loser["url"])
                    for la in json.loads(loser.get("alt_urls_json") or "[]"):
                        if la.get("url") and la["url"] not in known_urls:
                            alt_urls.append(la)
                            known_urls.add(la["url"])
                    conn.execute("DELETE FROM listings WHERE id = ?", (lid,))
                    merged_dupes += 1

                conn.execute(
                    "UPDATE listings SET alt_urls_json = ? WHERE id = ?",
                    (json.dumps(alt_urls, ensure_ascii=False), winner_id),
                )

            # Pasada 1: mismo (make_c, model_c, year, km_bucket_2000) entre cualquier web
            fp_groups: dict[str, list[dict[str, Any]]] = {}
            for row in active_rows:
                if row["year"] and row["km"] is not None:
                    mk, md = canonical_make_model(row["make"], row["model"], row["title"])
                    key = f"{mk}|{md}|{row['year']}|{(int(row['km']) // 2000) * 2000}"
                    fp_groups.setdefault(key, []).append(row)
            for grp in fp_groups.values():
                _merge_group(grp)

            # Pasada 2: mismo Ref de concesionario en descripcion
            active_rows = [
                dict(r)
                for r in conn.execute("SELECT * FROM listings WHERE user_status != 'discarded'").fetchall()
            ]
            ref_groups: dict[str, list[dict[str, Any]]] = {}
            for row in active_rows:
                ref = extract_dealer_ref(row.get("description") or "")
                if ref:
                    ref_groups.setdefault(ref, []).append(row)
            for grp in ref_groups.values():
                _merge_group(grp)

            # Pasada 3: clones de flota en la misma plataforma + provincia + precio similar (<=300 EUR)
            active_rows = [
                dict(r)
                for r in conn.execute("SELECT * FROM listings WHERE user_status != 'discarded'").fetchall()
            ]
            fleet_buckets: dict[str, list[dict[str, Any]]] = {}
            for row in active_rows:
                price = row["effective_price"] or row["price_listed"]
                if row["year"] and price:
                    mk, md = canonical_make_model(row["make"], row["model"], row["title"])
                    prov_n = re.sub(r"[^a-z0-9]", "", _strip_accents(row["province"] or "").lower())
                    key = f"{row['source']}|{mk}|{md}|{row['year']}|{prov_n}"
                    fleet_buckets.setdefault(key, []).append(row)

            for grp in fleet_buckets.values():
                if len(grp) < 2:
                    continue
                grp.sort(key=lambda r: int(r["effective_price"] or r["price_listed"] or 0))
                cluster: list[dict[str, Any]] = [grp[0]]
                for row in grp[1:]:
                    p_prev = int(cluster[-1]["effective_price"] or cluster[-1]["price_listed"] or 0)
                    p_curr = int(row["effective_price"] or row["price_listed"] or 0)
                    if abs(p_curr - p_prev) <= 300:
                        cluster.append(row)
                    else:
                        _merge_group(cluster)
                        cluster = [row]
                _merge_group(cluster)

        return {
            "removed_manual": removed_manual,
            "removed_non_peninsula": removed_non_peninsula,
            "fixed_dgt_labels": fixed_dgt_labels,
            "merged_dupes": merged_dupes,
        }

    def delete_by_source_key(self, source: str, external_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM listings WHERE source = ? AND external_id = ? AND user_status != 'favorite'",
                (source, external_id),
            )

    def delete_by_id(self, listing_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM price_history WHERE listing_id = ?", (listing_id,))
            conn.execute("DELETE FROM listings WHERE id = ?", (listing_id,))

    def mark_listing_dead(self, listing_id: int, reason: str = "Anuncio retirado/vendido") -> None:
        with self.connect() as conn:
            row = conn.execute("SELECT user_status, user_note FROM listings WHERE id = ?", (listing_id,)).fetchone()
            if not row:
                return
            if row["user_status"] == "favorite":
                old_note = (row["user_note"] or "").strip()
                new_note = f"{old_note} · {reason}".strip(" ·") if reason not in old_note else old_note
                conn.execute(
                    "UPDATE listings SET user_status = 'discarded', user_note = ? WHERE id = ?",
                    (new_note[:1000], listing_id),
                )
            else:
                conn.execute("DELETE FROM price_history WHERE listing_id = ?", (listing_id,))
                conn.execute("DELETE FROM listings WHERE id = ?", (listing_id,))

    def touch_last_seen(self, listing_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE listings SET last_seen_at = ? WHERE id = ?",
                (utc_now_iso(), listing_id),
            )

    def purge_old_discarded(self, max_age_days: int = 7) -> int:
        """Elimina definitivamente descartados antiguos para mantener limpio data.json."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).replace(microsecond=0).isoformat()
        with self.connect() as conn:
            cur = conn.execute(
                "DELETE FROM listings WHERE user_status = 'discarded' AND last_seen_at < ?",
                (cutoff,),
            )
            return cur.rowcount

    def get_unseen_active_for_liveness(
        self,
        exclude_keys: set[tuple[str, str]],
        limit: int = 160,
        force_top_n: int = 20,
    ) -> list[dict[str, Any]]:
        """Devuelve Top 15k/10k activos (siempre verificados) + anuncios no vistos en este ciclo."""
        out: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        with self.connect() as conn:
            if force_top_n > 0:
                top15 = conn.execute(
                    """
                    SELECT id, source, external_id, url, title, user_status, last_seen_at, score, score_10k
                    FROM listings
                    WHERE user_status != 'discarded'
                    ORDER BY COALESCE(score, 0) DESC, last_seen_at ASC
                    LIMIT ?
                    """,
                    (force_top_n,),
                ).fetchall()
                top10 = conn.execute(
                    """
                    SELECT id, source, external_id, url, title, user_status, last_seen_at, score, score_10k
                    FROM listings
                    WHERE user_status != 'discarded' AND score_10k IS NOT NULL
                    ORDER BY score_10k DESC, COALESCE(score, 0) DESC, last_seen_at ASC
                    LIMIT ?
                    """,
                    (force_top_n,),
                ).fetchall()
                for r in [*top15, *top10]:
                    rid = int(r["id"])
                    if rid not in seen_ids:
                        seen_ids.add(rid)
                        out.append(dict(r))

            rows = conn.execute(
                """
                SELECT id, source, external_id, url, title, user_status, last_seen_at, score, score_10k
                FROM listings
                WHERE user_status != 'discarded'
                ORDER BY MAX(COALESCE(score_10k, 0), COALESCE(score, 0)) DESC, last_seen_at ASC
                LIMIT ?
                """,
                (max(limit * 3, 400),),
            ).fetchall()
        for r in rows:
            if len(out) >= limit:
                break
            rid = int(r["id"])
            if rid in seen_ids or (r["source"], r["external_id"]) in exclude_keys:
                continue
            seen_ids.add(rid)
            out.append(dict(r))
        return out[:limit]

    def get_unverified_autoscout_rows(self, limit: int = 25) -> list[RawListing]:
        """Devuelve anuncios cacheados de AutoScout24 cuyo precio al contado aun no se ha verificado en ficha."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM listings
                WHERE source = 'autoscout24'
                  AND user_status != 'discarded'
                  AND seller_type != 'particular'
                  AND price_financed IS NULL
                  AND price_is_financed_only = 0
                  AND (effective_price IS NULL OR effective_price <= 15500)
                  AND lower(COALESCE(description, '')) NOT LIKE '%contado%'
                ORDER BY score DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        results: list[RawListing] = []
        for r in rows:
            results.append(
                RawListing(
                    source=r["source"],
                    external_id=r["external_id"],
                    url=r["url"],
                    title=r["title"],
                    make=r["make"] or "",
                    model=r["model"] or "",
                    version=r["version"] or "",
                    year=r["year"],
                    km=r["km"],
                    price_listed=r["price_listed"] or r["effective_price"],
                    price_cash=None,
                    price_financed=r["price_financed"],
                    effective_price=r["effective_price"] or r["price_listed"],
                    price_is_financed_only=bool(r["price_is_financed_only"]),
                    transmission=r["transmission"] or "Automático",
                    fuel=r["fuel"] or "",
                    power_hp=r["power_hp"],
                    dgt_label=r["dgt_label"] or "",
                    city=r["city"] or "",
                    province=r["province"] or "",
                    region=r["region"] or "",
                    seller_type=r["seller_type"] or "concesionario",
                    seller_name=r["seller_name"] or "",
                    image_url=r["image_url"] or "",
                    description=r["description"] or "",
                    has_camera=bool(r["has_camera"]),
                    has_screen=bool(r["has_screen"]),
                    has_sensors=bool(r["has_sensors"]),
                    equipment_status=r["equipment_status"] or "sin_confirmar",
                    equipment_tags=json.loads(r["equipment_tags_json"] or "[]"),
                    is_super_deal=bool(r["is_super_deal"]),
                    price_evaluation=r["price_evaluation"],
                )
            )
        return results

    def reconcile_and_rescore_db(self, settings: Settings) -> dict[str, int]:
        """Re-normaliza combustible/DGT, purga coches <5 plazas o electricos cortos cacheados y recalcula scores."""
        from .scoring import score_listing

        removed = 0
        rescored = 0
        fixed_fuel = 0
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM listings WHERE user_status != 'discarded'").fetchall()
            for r in rows:
                rid = int(r["id"])
                fuel = r["fuel"] or ""
                dgt_label = r["dgt_label"] or ""
                blob = f"{r['title']} {r['version'] or ''} {r['description'] or ''}"

                # Corregir falsos "Eléctrico" de Wallapop por "elevalunas eléctricos" / "espejos eléctricos"
                if _strip_accents(fuel).lower() == "electrico":
                    re_fuel = normalize_fuel("", blob)
                    if re_fuel and _strip_accents(re_fuel).lower() != "electrico":
                        fuel = re_fuel
                        dgt_label = infer_dgt_label(fuel, r["year"])
                        fixed_fuel += 1
                elif not fuel:
                    re_fuel = normalize_fuel("", blob)
                    if re_fuel:
                        fuel = re_fuel
                        dgt_label = infer_dgt_label(fuel, r["year"])

                raw = RawListing(
                    source=r["source"],
                    external_id=r["external_id"],
                    url=r["url"],
                    title=r["title"],
                    make=r["make"] or "",
                    model=r["model"] or "",
                    version=r["version"] or "",
                    year=r["year"],
                    km=r["km"],
                    price_listed=r["price_listed"],
                    price_cash=r["price_cash"],
                    price_financed=r["price_financed"],
                    effective_price=r["effective_price"],
                    price_is_financed_only=bool(r["price_is_financed_only"]),
                    transmission=r["transmission"] or "Automático",
                    fuel=fuel,
                    power_hp=r["power_hp"],
                    dgt_label=dgt_label,
                    city=r["city"] or "",
                    province=r["province"] or "",
                    region=r["region"] or "",
                    seller_type=r["seller_type"] or "concesionario",
                    seller_name=r["seller_name"] or "",
                    image_url=r["image_url"] or "",
                    description=r["description"] or "",
                    has_camera=bool(r["has_camera"]),
                    has_screen=bool(r["has_screen"]),
                    has_sensors=bool(r["has_sensors"]),
                    equipment_status=r["equipment_status"] or "sin_confirmar",
                    equipment_tags=json.loads(r["equipment_tags_json"] or "[]"),
                    is_super_deal=bool(r["is_super_deal"]),
                    price_evaluation=r["price_evaluation"],
                )
                scored = score_listing(raw, settings)
                if scored is None:
                    if r["user_status"] != "favorite":
                        conn.execute("DELETE FROM listings WHERE id = ?", (rid,))
                        removed += 1
                    continue

                conn.execute(
                    """
                    UPDATE listings SET
                        fuel = ?,
                        dgt_label = ?,
                        score = ?,
                        score_breakdown_json = ?,
                        pros_json = ?,
                        warnings_json = ?,
                        is_exception = ?,
                        exception_reason = ?,
                        exception_worthy = ?,
                        score_10k = ?,
                        is_exception_10k = ?,
                        exception_reason_10k = ?,
                        exception_worthy_10k = ?
                    WHERE id = ?
                    """,
                    (
                        raw.fuel,
                        raw.dgt_label,
                        scored.score,
                        json.dumps(scored.score_breakdown, ensure_ascii=False),
                        json.dumps(scored.pros, ensure_ascii=False),
                        json.dumps(scored.warnings, ensure_ascii=False),
                        1 if scored.is_exception else 0,
                        scored.exception_reason,
                        1 if scored.exception_worthy else 0,
                        scored.score_10k,
                        1 if scored.is_exception_10k else 0,
                        scored.exception_reason_10k,
                        1 if scored.exception_worthy_10k else 0,
                        rid,
                    ),
                )
                rescored += 1

        return {"removed": removed, "rescored": rescored, "fixed_fuel": fixed_fuel}

    def get_stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN user_status != 'discarded' AND (is_exception = 0 OR exception_worthy = 1) THEN 1 ELSE 0 END) AS ranking_count,
                    SUM(CASE WHEN user_status != 'discarded' AND is_exception = 0 THEN 1 ELSE 0 END) AS budget_count,
                    SUM(CASE WHEN user_status != 'discarded' AND is_exception = 1 AND exception_worthy = 1 THEN 1 ELSE 0 END) AS exception_worthy_count,
                    SUM(CASE WHEN user_status != 'discarded' AND score_10k IS NOT NULL AND (is_exception_10k = 0 OR exception_worthy_10k = 1) THEN 1 ELSE 0 END) AS ranking_10k_count,
                    SUM(CASE WHEN user_status != 'discarded' AND score_10k IS NOT NULL AND is_exception_10k = 0 THEN 1 ELSE 0 END) AS budget_10k_count,
                    SUM(CASE WHEN user_status = 'favorite' THEN 1 ELSE 0 END) AS favorites_count,
                    SUM(CASE WHEN user_status != 'discarded' AND price_drop_eur > 0 THEN 1 ELSE 0 END) AS drops_count,
                    SUM(CASE WHEN user_status != 'discarded' AND (has_camera = 1 OR has_screen = 1) THEN 1 ELSE 0 END) AS equipped_count,
                    MAX(last_seen_at) AS last_seen_at
                FROM listings
                """
            ).fetchone()
            return {k: (row[k] if row and row[k] is not None else 0) for k in row.keys()} if row else {}

    @staticmethod
    def _hydrate_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["alt_urls"] = json.loads(d.pop("alt_urls_json", "[]") or "[]")
        d["equipment_tags"] = json.loads(d.pop("equipment_tags_json", "[]") or "[]")
        d["score_breakdown"] = json.loads(d.pop("score_breakdown_json", "{}") or "{}")
        d["pros"] = json.loads(d.pop("pros_json", "[]") or "[]")
        d["warnings"] = json.loads(d.pop("warnings_json", "[]") or "[]")
        d["finance_offer"] = json.loads(d.pop("finance_offer_json", "{}") or "{}")
        d["analysis"] = json.loads(d.pop("analysis_json", "{}") or "{}")
        d.pop("raw_json", None)
        d["has_camera"] = bool(d["has_camera"])
        d["has_screen"] = bool(d["has_screen"])
        d["has_sensors"] = bool(d["has_sensors"])
        d["price_is_financed_only"] = bool(d["price_is_financed_only"])
        d["is_super_deal"] = bool(d["is_super_deal"])
        d["is_exception"] = bool(d["is_exception"])
        d["exception_worthy"] = bool(d["exception_worthy"])
        d["is_exception_10k"] = bool(d.get("is_exception_10k"))
        d["exception_worthy_10k"] = bool(d.get("exception_worthy_10k"))
        return d
