"""Правила «Capoo» (источник 3, CAPOO | Trading Club) для перенаправления.

Сделки и статистика — в тех же таблицах, что у «Стандарта» (signals/events, итоги в R):
три равных ордера, R за тейк = R позиции на этом тейке / 3.
Вход по рынку: цену берём из котировок в момент поста «Открываем SELL по текущей цене»,
пост публикуем сразу, а когда автор присылает стоп и тейки — дописываем их в этот же пост.
"""
import json
import logging
from datetime import datetime, timedelta
from decimal import Decimal

from .capoo import (GROUP_KINDS, ORDERS, SYMBOL, classify, format_be_closed, format_close, format_open,
                    format_sl_move, format_stop, parse_open, result_r)
from .db import row_tps
from .logic import (Signal, fmt_price, fmt_r, format_be, format_signal, format_tp_change, format_tp_hit,
                    format_tp_update, round2)
from .prices import PriceUnavailable

log = logging.getLogger("capoo")

LEVELS_WAIT = timedelta(minutes=15)   # уровни приходят через минуту после входа; позже — это уже другой вход
STANDALONE_MAX_AGE = timedelta(days=1)  # сообщение без реплая относим к открытой сделке не старше суток


def format_signal_noprice(direction, sl, tps) -> str:
    """Цены нет — публикуем уровни без R (сделку не ведём, статистики по ней не будет)."""
    side = "SHORT ⬇️" if direction == "SELL" else "LONG ⬆️"
    lines = [f"#GOLD {side}", "",
             f"открываем {ORDERS} равных ордера, дабы иметь возможность фиксировать по одному ордеру "
             "на каждом тейк-профите", "",
             "◻️Вход по рынку", "", f"👺SL {fmt_price(sl)}", ""]
    lines += [f"✅TP{i}: {fmt_price(tp)}" for i, tp in enumerate(tps, 1)]
    return "\n".join(lines)


class Source3:
    def __init__(self, bot, db, prices, now, admin_id=None):
        self.bot, self.db, self.prices, self.now = bot, db, prices, now
        self.admin_id = admin_id

    # ---------------------------------------------------------------- служебное
    async def _price(self, direction):
        try:
            return round2(await self.prices.get(SYMBOL, direction))
        except PriceUnavailable as e:
            log.warning("цена недоступна: %s", e)
            if self.admin_id:
                try:
                    await self.bot.send(self.admin_id, f"⚠️ Capoo: нет цены золота ({e}). "
                                                       "Пост отправлен без цены, сделка не отслеживается.")
                except RuntimeError:
                    pass
            return None

    def _pending(self, route):
        v = self.db.get(f"capoo_open:{route['id']}")
        return json.loads(v) if v else None

    def _link(self, route, src_id, sid):
        self.db.set(f"capoo_link:{route['id']}:{src_id}", sid)

    def _row(self, sid):
        return self.db.conn.execute("SELECT * FROM signals WHERE id=?", (sid,)).fetchone()

    def _thread(self, route, msg):
        """Сделка, к которой относится реплай: на пост с уровнями, на пост входа или на ответ к ним."""
        reply_id = msg.reply_to.reply_to_msg_id if msg.reply_to else None
        if not reply_id:
            return None
        row = self.db.by_src(route["id"], reply_id)
        if row is None:
            sid = self.db.get(f"capoo_link:{route['id']}:{reply_id}")
            row = self._row(int(sid)) if sid else None
        return row

    @staticmethod
    def _data(row):
        d = json.loads(row["data"])
        return d, Signal.from_dict(d)

    def _save(self, row, d, sig, **fields):
        d.update(sig.to_dict())
        self.db.update_signal(row["id"], data=json.dumps(d), **fields)

    # ---------------------------------------------------------------- сообщения
    async def handle(self, route, msg):
        text = msg.message or ""
        op = parse_open(text)
        if op:
            if op.has_levels:
                await self._levels(route, msg, op)
            else:
                await self._open_now(route, msg, op)
            return
        kind = classify(text)
        if not kind:
            return  # аналитика, реклама, отчёты, приветствия, «ожидаем позицию» и т.п. не копируем
        if kind[0] in GROUP_KINDS and len(kind) > 1:
            await self._apply_group(route, msg, kind)
            return
        row = self._thread(route, msg)
        if row is None:
            row = self._latest(route, kind)
        if row is None or row["status"] != "open":
            log.info("%s без открытой сделки, пропуск", kind[0])
            return
        self._link(route, msg.id, row["id"])
        await self._apply(row, kind)

    async def _open_now(self, route, msg, op):
        """«🔴 XAU/USD — SELL / Открываем SELL по золоту по текущей цене» — публикуем сразу."""
        p = self._pending(route)
        if p and p["src"] == msg.id:
            return
        entry = await self._price(op.direction)
        dst = await self.bot.send(route["target"], format_open(op.direction, entry))
        self.db.set(f"capoo_open:{route['id']}", json.dumps({
            "src": msg.id, "dst": dst, "chat": route["target"], "direction": op.direction,
            "entry": None if entry is None else str(entry), "at": self.now().isoformat()}))
        log.info("вход %s по %s -> %s", op.direction, entry, dst)

    async def _levels(self, route, msg, op):
        """Стоп и тейки: дописываем в пост входа или, если его не было, публикуем сигнал целиком."""
        if self.db.by_src(route["id"], msg.id):
            return
        p = self._pending(route)
        if p and (p["direction"] != op.direction
                  or self.now() - datetime.fromisoformat(p["at"]) > LEVELS_WAIT):
            p = None
        if p:
            entry = Decimal(p["entry"]) if p["entry"] else None
            self.db.set(f"capoo_open:{route['id']}", "")
        else:
            entry = await self._price(op.direction)
        # цена уже за стопом — R не посчитать, публикуем без цены
        if entry is not None and (entry == op.sl or (op.sl > entry) != (op.direction == "SELL")):
            log.warning("вход %s за стопом %s — без R", entry, op.sl)
            entry = None
        if entry is None:
            text = format_signal_noprice(op.direction, op.sl, op.tps)
        else:
            sig = Signal(op.direction, SYMBOL, entry, entry, op.sl, op.tps)
            text = format_signal(sig)
        if p:
            await self.bot.edit(p["chat"], p["dst"], text)
            chat, dst = p["chat"], p["dst"]
        else:
            chat, dst = route["target"], await self.bot.send(route["target"], text)
        if entry is None:
            return
        sid = self.db.add_signal(route["id"], msg.id, chat, dst, sig, self.now().isoformat())
        if p:
            self._link(route, p["src"], sid)  # ответы автора на пост входа — к этой сделке
        log.info("сигнал %s вход %s SL %s TP %s -> %s", op.direction, entry, op.sl, op.tps, dst)

    async def handle_edit(self, route, msg):
        """Автор поправил стоп/тейки — правим и у себя, пока по сделке не было тейков."""
        op = parse_open(msg.message or "")
        row = self.db.by_src(route["id"], msg.id)
        if not op or not op.has_levels or row is None or row["status"] != "open" or row_tps(row):
            return
        d, sig = self._data(row)
        if (sig.sl, sig.tps) == (op.sl, op.tps):
            return
        sig.sl, sig.tps = op.sl, op.tps
        await self.bot.edit(row["dst_chat"], row["dst_msg_id"], format_signal(sig))
        self._save(row, d, sig)
        log.info("сигнал #%s отредактирован", row["id"])

    async def _apply_group(self, route, msg, kind):
        """«По этим двум сделкам получили SL» — отдельный ответ на каждую из последних открытых сделок."""
        act, count = kind
        rows = self._recent(route)
        if count:
            rows = rows[-count:]
        if not rows:
            log.info("%s без открытой сделки, пропуск", act)
        for row in rows:
            self._link(route, msg.id, row["id"])
            await self._apply(row, (act,))

    def _recent(self, route):
        return [r for r in self.db.open_signals(route["id"])
                if self.now() - datetime.fromisoformat(r["created_at"]) <= STANDALONE_MAX_AGE]

    def _latest(self, route, kind):
        """Сообщение без реплая — к последней открытой сделке (для тейка — где этот тейк ещё не взят)."""
        rows = self._recent(route)
        if kind[0] == "tp":
            rows = [r for r in rows if kind[1] not in row_tps(r)] or rows
        elif kind[0] == "be":
            rows = [r for r in rows if not r["be_moved"]] or rows
        return rows[-1] if rows else None

    # ---------------------------------------------------------------- действия
    async def _apply(self, row, kind):
        d, sig = self._data(row)
        hits = row_tps(row)
        chat, reply_to, ts = row["dst_chat"], row["dst_msg_id"], self.now()
        sl_cur = Decimal(d["sl_cur"]) if d.get("sl_cur") else sig.sl
        left = sig.n - len(hits)
        act = kind[0]

        def event(k, r):
            self.db.add_event(row["id"], k, r, ts.date().isoformat(), ts.isoformat())

        if act == "tp":
            idx = kind[1]
            if idx > sig.n or idx in hits:
                return
            hits.append(idx)
            text = format_tp_hit(sig, idx)
            fields = {}
            if len(hits) < sig.n and not row["be_moved"]:
                # правило канала: после TP1 остальные ордера — в безубыток
                text += f"\n\nпо остальным ордерам переставляем стоп-лосс в безубыток {fmt_price(sig.entry)}"
                fields["be_moved"] = 1
                d["sl_cur"] = str(sig.entry)
            await self.bot.send(chat, text, reply_to=reply_to)
            event("tp", sig.tp_r(idx))
            self._save(row, d, sig, tps_hit=json.dumps(hits),
                       status="closed" if len(hits) >= sig.n else "open", **fields)
        elif act == "be":
            if row["be_moved"]:
                return
            await self.bot.send(chat, format_be(sig), reply_to=reply_to)
            d["sl_cur"] = str(sig.entry)
            self._save(row, d, sig, be_moved=1)
        elif act == "beclosed":
            total = sum((sig.tp_r(i) for i in hits), Decimal(0))
            await self.bot.send(chat, format_be_closed(total), reply_to=reply_to)
            event("sl", Decimal(0))  # 0R по оставшимся ордерам; без тейков — «в безубыток» в статистике
            self._save(row, d, sig, status="closed")
        elif act in ("close", "close1"):
            n_close = 1 if act == "close1" else left
            price = await self._price(sig.direction)
            r = None if price is None else result_r(sig.direction, sig.entry, sig.sl, price, n_close, sig.n)
            if act == "close1":
                idx = next(i for i in range(1, sig.n + 1) if i not in hits)
                hits.append(idx)
                text = ("закрываем один ордер по текущей цене" if price is None
                        else f"закрываем один ордер по текущей цене {fmt_price(price)}, {fmt_r(r)}")
            else:
                text = format_close(price, r)
            await self.bot.send(chat, text, reply_to=reply_to)
            if r is not None:
                event("close", r)
            done = act == "close" or len(hits) >= sig.n
            self._save(row, d, sig, tps_hit=json.dumps(hits), status="closed" if done else "open")
        elif act == "sl":
            r = result_r(sig.direction, sig.entry, sig.sl, sl_cur, left, sig.n)
            await self.bot.send(chat, format_stop(r, sl_cur != sig.sl), reply_to=reply_to)
            event("sl", r)
            self._save(row, d, sig, status="closed")
        elif act == "tpmove":
            new = kind[1] if isinstance(kind[1], dict) else {i: kind[1] for i in range(1, sig.n + 1)}
            changed = {i: p for i, p in new.items() if i <= sig.n and i not in hits and sig.tps[i - 1] != p}
            if not changed:
                return
            for i, p in changed.items():
                sig.tps[i - 1] = p
            if len(changed) == 1:
                (i, p), = changed.items()
                text = format_tp_change(i, p)
            else:
                text = format_tp_update(sig)
            await self.bot.send(chat, text, reply_to=reply_to)
            self._save(row, d, sig)
        elif act == "slmove":
            price = kind[1]
            if price == sl_cur:
                return
            await self.bot.send(chat, format_sl_move(price), reply_to=reply_to)
            d["sl_cur"] = str(price)
            self._save(row, d, sig, **({"be_moved": 1} if price == sig.entry else {}))
        log.info("%s по сигналу #%s", kind, row["id"])
