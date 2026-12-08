"""Notificador de alertas por Telegram con foto, puntuacion y analisis."""

from __future__ import annotations

import html
import httpx

from .config import Settings


def _fmt_eur(val: int | None) -> str:
    if val is None:
        return "N/D"
    return f"{val:,} €".replace(",", ".")


def _fmt_km(val: int | None) -> str:
    if val is None:
        return "N/D"
    return f"{val:,} km".replace(",", ".")


def format_listing_caption(
    row: dict,
    reason: str = "new",
    price_drop_delta: int = 0,
    rank_pos: int | None = None,
) -> str:
    score = int(row.get("score") or 0)
    title = html.escape(str(row.get("title") or "Coche automático"))
    url = html.escape(str(row.get("url") or ""))
    source = html.escape(str(row.get("source") or "").upper())

    if rank_pos is not None and 1 <= rank_pos <= 10:
        if reason == "price_drop":
            header = f"🔥 <b>¡TOP 10 (#{rank_pos}) POR BAJADA (-{_fmt_eur(price_drop_delta)})!</b> · 🏆 <b>{score}/100</b>"
        else:
            header = f"🔥 <b>¡ENTRA EN EL TOP 10 (#{rank_pos})!</b> · 🏆 <b>{score}/100</b>"
    elif reason == "price_drop":
        header = f"📉 <b>BAJADA DE PRECIO (-{_fmt_eur(price_drop_delta)})</b> · 🏆 <b>{score}/100</b>"
    elif row.get("is_exception"):
        exc = html.escape(str(row.get("exception_reason") or "Excepción destacada"))
        header = f"⭐ <b>EXCEPCIÓN MUY BUENA</b> ({exc}) · 🏆 <b>{score}/100</b>"
    else:
        header = f"🚗 <b>NUEVO EN RANKING</b> · 🏆 <b>{score}/100</b>"

    eff = _fmt_eur(row.get("effective_price"))
    price_line = f"💶 <b>{eff}</b>"
    if row.get("price_is_financed_only"):
        price_line += " (⚠️ <i>sujeto a financiación</i>)"
    elif row.get("price_financed") and row.get("price_cash"):
        price_line += f" al contado (financiado: {_fmt_eur(row.get('price_financed'))})"

    year = row.get("year") or "N/D"
    km = _fmt_km(row.get("km"))
    fuel = html.escape(str(row.get("fuel") or "N/D"))
    dgt = html.escape(str(row.get("dgt_label") or "?"))
    hp = f" · {row['power_hp']} CV" if row.get("power_hp") else ""

    loc_parts = [p for p in (row.get("city"), row.get("province")) if p]
    loc = html.escape(", ".join(dict.fromkeys(loc_parts)) or "España")

    eq_tags = row.get("equipment_tags") or []
    if eq_tags:
        eq_str = html.escape(", ".join(eq_tags))
    elif row.get("equipment_status") == "probable":
        eq_str = "Probable (confirmar en anuncio)"
    else:
        eq_str = "Sin confirmar en portada"

    lines = [
        header,
        f"<b>{title}</b>",
        price_line,
        f"📅 {year} · 🛣 {km} · ⛽ {fuel}{hp} · 🏷 Etiqueta {dgt}",
        f"📍 {loc} · 🏢 {source}",
        f"📷 Equipamiento: {eq_str}",
    ]

    pros = row.get("pros") or []
    if pros:
        lines.append("✅ " + html.escape(" | ".join(pros[:3])))

    warnings = row.get("warnings") or []
    if warnings:
        lines.append("⚠️ " + html.escape(" | ".join(warnings[:2])))

    lines.append(f"🔗 <a href=\"{url}\">Ver anuncio original</a>")
    return "\n".join(lines)[:1020]


def format_top10_ranking(
    top10_rows: list[dict],
    highlight_ids: set[int] | None = None,
    dashboard_url: str = "",
) -> str:
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    hl = highlight_ids or set()
    lines = ["🏆 <b>RANKING ACTUAL — TOP 10 COCHES</b>", ""]
    for idx, row in enumerate(top10_rows[:10], 1):
        rid = int(row.get("id") or 0)
        prefix = medals.get(idx, f"#{idx}")
        new_mark = " 🆕" if rid in hl else ""
        exc_mark = " ⭐" if row.get("is_exception") else ""
        title = html.escape(str(row.get("title") or "Coche")[:65])
        url = html.escape(str(row.get("url") or ""))
        prov = html.escape(str(row.get("province") or row.get("city") or "España"))
        lines.append(
            f"{prefix}{new_mark} <b>[{row.get('score')}/100{exc_mark}]</b> <a href=\"{url}\">{title}</a>\n"
            f"   💶 {_fmt_eur(row.get('effective_price'))} · {_fmt_km(row.get('km'))} · {row.get('year') or 'N/D'} · 📍 {prov}"
        )
    if dashboard_url:
        lines.append("")
        lines.append(f"📊 <a href=\"{html.escape(dashboard_url)}\">Abrir Dashboard Completo 24/7</a>")
    return "\n".join(lines)[:4050]


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str):
        self.token = (token or "").strip()
        self.chat_id = (chat_id or "").strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.token and self.chat_id)

    @property
    def base_url(self) -> str:
        return f"https://api.telegram.org/bot{self.token}"

    def send_text(self, text: str) -> bool:
        if not self.is_configured:
            return False
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(
                    f"{self.base_url}/sendMessage",
                    json={
                        "chat_id": self.chat_id,
                        "text": text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": False,
                    },
                )
                return resp.status_code == 200
        except Exception:
            return False

    def send_listing_alert(
        self,
        row: dict,
        reason: str = "new",
        price_drop_delta: int = 0,
        rank_pos: int | None = None,
    ) -> bool:
        if not self.is_configured:
            return False
        caption = format_listing_caption(
            row,
            reason=reason,
            price_drop_delta=price_drop_delta,
            rank_pos=rank_pos,
        )
        img_url = str(row.get("image_url") or "").strip()

        with httpx.Client(timeout=20.0) as client:
            if img_url.startswith("http"):
                try:
                    resp = client.post(
                        f"{self.base_url}/sendPhoto",
                        json={
                            "chat_id": self.chat_id,
                            "photo": img_url,
                            "caption": caption,
                            "parse_mode": "HTML",
                        },
                    )
                    if resp.status_code == 200:
                        return True
                except Exception:
                    pass
            try:
                resp = client.post(
                    f"{self.base_url}/sendMessage",
                    json={
                        "chat_id": self.chat_id,
                        "text": caption,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": False,
                    },
                )
                return resp.status_code == 200
            except Exception:
                return False

    def send_top10_ranking(
        self,
        top10_rows: list[dict],
        highlight_ids: set[int] | None = None,
        dashboard_url: str = "",
    ) -> bool:
        if not self.is_configured or not top10_rows:
            return False
        msg = format_top10_ranking(
            top10_rows,
            highlight_ids=highlight_ids,
            dashboard_url=dashboard_url,
        )
        return self.send_text(msg)

    def send_initial_digest(self, top_rows: list[dict]) -> bool:
        if not self.is_configured or not top_rows:
            return False
        lines = [
            "🚘 <b>Primer escaneo completado — Top ranking inicial</b>",
            "<i>A partir de ahora recibirás avisos automáticos solo con coches nuevos que encajen o bajadas de precio.</i>",
            "",
        ]
        for idx, row in enumerate(top_rows[:5], 1):
            title = html.escape(str(row.get("title") or ""))
            url = html.escape(str(row.get("url") or ""))
            prov = html.escape(str(row.get("province") or "España"))
            exc = " ⭐Excepción" if row.get("is_exception") else ""
            lines.append(
                f"<b>#{idx} [{row.get('score')}/100{exc}]</b> <a href=\"{url}\">{title}</a>\n"
                f"   💶 {_fmt_eur(row.get('effective_price'))} · {_fmt_km(row.get('km'))} · {row.get('year') or 'N/D'} · 📍 {prov}"
            )
        return self.send_text("\n".join(lines))

    @staticmethod
    def detect_chat_id(token: str) -> list[dict]:
        with httpx.Client(timeout=12.0) as client:
            resp = client.get(f"https://api.telegram.org/bot{token.strip()}/getUpdates")
            resp.raise_for_status()
            data = resp.json()
        chats: dict[int, dict] = {}
        for upd in data.get("result") or []:
            msg = upd.get("message") or upd.get("channel_post") or {}
            chat = msg.get("chat") or {}
            if chat.get("id"):
                chats[int(chat["id"])] = {
                    "id": chat["id"],
                    "type": chat.get("type"),
                    "title": chat.get("title") or chat.get("username") or chat.get("first_name") or "",
                }
        return list(chats.values())


def should_notify_listing(row: dict, settings: Settings, is_new: bool, price_drop_delta: int) -> bool:
    """Decide si un anuncio merece notificacion inmediata por Telegram."""
    if row.get("user_status") == "discarded":
        return False

    score = int(row.get("score") or 0)
    is_exception = bool(row.get("is_exception"))
    exception_worthy = bool(row.get("exception_worthy"))

    if is_exception and not exception_worthy:
        return False

    if not is_exception and score < settings.notify_min_score:
        return False

    if is_new:
        return True

    if price_drop_delta >= settings.price_drop_notify_eur:
        last_notified_price = row.get("last_notified_price")
        curr_price = row.get("effective_price")
        if last_notified_price is None or (curr_price and curr_price <= last_notified_price - settings.price_drop_notify_eur):
            return True

    return False
