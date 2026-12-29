"""Notificador de alertas por Telegram con foto, puntuacion y analisis."""

from __future__ import annotations

import html
import re
import httpx

from .config import Settings
from .finance import load_profile, personal_quota


def _fmt_eur(val: int | None) -> str:
    if val is None:
        return "N/D"
    return f"{val:,} €".replace(",", ".")


def _fmt_km(val: int | None) -> str:
    if val is None:
        return "N/D"
    return f"{val:,} km".replace(",", ".")


DEAL_BADGES = {
    "chollo": "🔥 CHOLLO",
    "buena": "✅ BUENA COMPRA",
    "justo": "👍 Precio justo",
    "caro": "💸 Caro",
    "sospechoso": "⚠️ Demasiado barato: desconfía",
    "gancho": "🎣 Precio gancho",
}


def format_deal_lines(row: dict) -> list[str]:
    """Etiqueta de compra, comparacion con el mercado y coste real de cada forma de pago."""
    info = row.get("analysis") or {}
    lines: list[str] = []
    badge = DEAL_BADGES.get(info.get("deal", ""))
    ref = info.get("market") or {}
    if badge:
        text = f"<b>{badge}</b>"
        if ref and info.get("pct") is not None:
            text += f" · {info['pct']:+d} % frente a {_fmt_eur(ref.get('price'))} de mercado ({ref.get('n')} similares)"
        lines.append(text)
    pay = info.get("payment") or {}
    if pay.get("loan_monthly") and pay.get("dealer_monthly") and row.get("price_financed"):
        lines.append(
            f"🧮 A {pay['months']} meses: préstamo ≈{pay['loan_monthly']} €/mes ({_fmt_eur(pay['loan_total'])}) · "
            f"vendedor ≈{pay['dealer_monthly']} €/mes ({_fmt_eur(pay['dealer_total'])})"
        )
    # Solo si el usuario guarda su perfil como secreto; el mensaje va a su chat privado
    mine = personal_quota(row.get("price_cash") or 0, sum((info.get("extras") or {}).values()), load_profile())
    if mine and row.get("price_cash"):
        lines.append(f"👤 Con tu entrada de {_fmt_eur(mine['entry'])}: ≈{mine['monthly']} €/mes × {mine['months']}; te quedan ≈{mine['left']} €/mes")
    return lines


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
        *format_deal_lines(row),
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


def format_url_analysis_reply(result: dict, dashboard_url: str = "") -> str:
    """Formatea la respuesta de Telegram al analizar un enlace enviado por el usuario."""
    if result.get("accepted") and result.get("item"):
        row = result["item"]
        score = int(row.get("score") or 0)
        title = html.escape(str(row.get("title") or "Coche"))
        url = html.escape(str(row.get("url") or ""))
        rank_pos = result.get("rank_pos")
        total = result.get("total_ranking") or ""
        if rank_pos:
            pos_str = f"📊 Puesto <b>#{rank_pos}</b>" + (f" de {total}" if total else "")
        elif row.get("is_exception"):
            pos_str = f"⭐ Guardado en <b>Excepciones</b> ({html.escape(str(row.get('exception_reason') or '>15k€ / >100k km'))})"
        else:
            pos_str = "✅ Añadido al catálogo"

        eff = _fmt_eur(row.get("effective_price"))
        price_line = f"💶 <b>{eff}</b>"
        if row.get("price_is_financed_only"):
            price_line += " (⚠️ financiado)"
        elif row.get("price_financed") and row.get("price_cash"):
            price_line += f" al contado (financiado: {_fmt_eur(row.get('price_financed'))})"

        loc = html.escape(", ".join(dict.fromkeys(p for p in (row.get("city"), row.get("province")) if p)) or "España")
        lines = [
            f"🔍 <b>ANÁLISIS COMPLETADO</b> · 🏆 <b>{score}/100</b>",
            f"<b>{title}</b>",
            pos_str,
            price_line,
            *format_deal_lines(row),
            f"📅 {row.get('year') or 'N/D'} · 🛣 {_fmt_km(row.get('km'))} · ⛽ {html.escape(str(row.get('fuel') or 'N/D'))} · 🏷 {html.escape(str(row.get('dgt_label') or '?'))} · 📍 {loc}",
        ]
        if row.get("pros"):
            lines.append("✅ " + html.escape(" | ".join(row["pros"][:3])))
        if row.get("warnings"):
            lines.append("⚠️ " + html.escape(" | ".join(row["warnings"][:3])))
        if url:
            lines.append(f"🔗 <a href=\"{url}\">Ver anuncio original</a>")
        if dashboard_url:
            lines.append(f"📊 <a href=\"{html.escape(dashboard_url)}\">Ver en Dashboard 24/7</a>")
        return "\n".join(lines)[:4000]

    reason = html.escape(str(result.get("rejection_reason") or result.get("error") or "No encaja en tus filtros."))
    extracted = result.get("extracted") or {}
    lines = ["❌ <b>ANUNCIO NO AÑADIDO AL RANKING</b>", f"Motivo: {reason}"]
    if extracted.get("title"):
        lines.append(
            f"Detectado: <b>{html.escape(str(extracted['title']))}</b> · {_fmt_eur(extracted.get('effective_price'))} · {_fmt_km(extracted.get('km'))} · {extracted.get('year') or 'N/D'}"
        )
    if dashboard_url:
        lines.append(f"💡 Si la web bloqueó la lectura, puedes meterlo en <a href=\"{html.escape(dashboard_url)}\">Dashboard 24/7 → Datos manuales</a>.")
    return "\n".join(lines)[:4000]


def format_top10_ranking(
    top10_rows: list[dict],
    highlight_ids: set[int] | None = None,
    dashboard_url: str = "",
    heading: str = "🏆 <b>RANKING ACTUAL — TOP 10 COCHES</b>",
    use_10k_score: bool = False,
) -> str:
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    hl = highlight_ids or set()
    lines = [heading, ""]
    for idx, row in enumerate(top10_rows[:10], 1):
        rid = int(row.get("id") or 0)
        prefix = medals.get(idx, f"#{idx}")
        new_mark = " 🆕" if rid in hl else ""
        is_exc = row.get("is_exception_10k") if use_10k_score else row.get("is_exception")
        sc_val = row.get("score_10k") if (use_10k_score and row.get("score_10k") is not None) else row.get("score")
        exc_mark = " ⭐" if is_exc else ""
        title = html.escape(str(row.get("title") or "Coche")[:65])
        url = html.escape(str(row.get("url") or ""))
        prov = html.escape(str(row.get("province") or row.get("city") or "España"))
        badge = {"chollo": "🔥 ", "buena": "✅ "}.get((row.get("analysis") or {}).get("deal", ""), "")
        lines.append(
            f"{prefix}{new_mark} {badge}<b>[{sc_val}/100{exc_mark}]</b> <a href=\"{url}\">{title}</a>\n"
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

    def fetch_incoming_urls(self, last_update_id: int = 0) -> tuple[list[tuple[str, str]], int]:
        """Lee mensajes enviados por el usuario autorizado al bot buscando URLs de coches."""
        if not self.is_configured:
            return [], last_update_id
        params: dict[str, int] = {"timeout": 0, "limit": 20}
        if last_update_id > 0:
            params["offset"] = last_update_id + 1
        with httpx.Client(timeout=6.0) as client:
            resp = client.get(f"{self.base_url}/getUpdates", params=params)
            resp.raise_for_status()
            data = resp.json()

        max_id = last_update_id
        found: list[tuple[str, str]] = []
        seen_urls: set[str] = set()
        for upd in data.get("result") or []:
            uid = int(upd.get("update_id") or 0)
            if uid > max_id:
                max_id = uid
            msg = upd.get("message") or {}
            chat_id = str((msg.get("chat") or {}).get("id") or "")
            if chat_id != self.chat_id:
                continue
            text = str(msg.get("text") or msg.get("caption") or "").strip()
            for raw_u in re.findall(r"https?://[^\s<>\"']+", text):
                u = raw_u.rstrip(".,);]")
                if u and u not in seen_urls:
                    seen_urls.add(u)
                    found.append((u, text))
        return found, max_id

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
    score_10k = row.get("score_10k")
    is_exception = bool(row.get("is_exception"))
    exception_worthy = bool(row.get("exception_worthy"))

    if is_exception and not exception_worthy:
        if score_10k is not None and not row.get("is_exception_10k") and int(score_10k) >= settings.notify_min_score:
            pass
        else:
            return False

    if not is_exception and score < settings.notify_min_score:
        if score_10k is None or int(score_10k) < settings.notify_min_score:
            return False

    if is_new:
        return True

    if price_drop_delta >= settings.price_drop_notify_eur:
        last_notified_price = row.get("last_notified_price")
        curr_price = row.get("effective_price")
        if last_notified_price is None or (curr_price and curr_price <= last_notified_price - settings.price_drop_notify_eur):
            return True

    return False
