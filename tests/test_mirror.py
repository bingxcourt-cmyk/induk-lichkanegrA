import asyncio
import re
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if find_spec("aiohttp") is None:  # только для импорта: сеть тесты не трогают
    sys.modules["aiohttp"] = SimpleNamespace()
from signalbot import capoo, forexbulls, logic, retra
from signalbot.db import DB
from signalbot.english import CYRILLIC, to_english
from signalbot.mirror import Mirror, to_html
from signalbot.source3 import format_signal_noprice


def msg(mid, text, reply=None, age=0, **extra):
    return SimpleNamespace(id=mid, message=text, entities=None,
                           date=datetime.now(timezone.utc) - timedelta(minutes=age),
                           reply_to=SimpleNamespace(reply_to_msg_id=reply) if reply else None, **extra)


class Bot:
    def __init__(self):
        self.calls = []

    async def send(self, chat, text, **kw):
        self.calls.append(("text", text, kw.get("reply_to")))
        return 100 + len(self.calls)

    async def send_photo(self, chat, data, caption, reply_to=None):
        self.calls.append(("photo", caption, reply_to))
        return 100 + len(self.calls)

    async def call(self, method, **kw):
        self.calls.append((method, kw.get("text") or kw.get("caption"), kw["message_id"]))


class Reader:
    def __init__(self, history=()):
        self.history = list(history)

    async def download_media(self, *a, **k):
        return b"jpg"

    async def get_messages(self, *a, **k):
        return self.history[-1:]

    async def iter_messages(self, chat, min_id=0, reverse=False):
        for m in self.history:
            if m.id > min_id:
                yield m


def bot_posts():
    """Все тексты, которые бот публикует в канал, из настоящих функций оформления."""
    for n in (1, 2, 4, 5):
        sig = logic.Signal("SELL", "XAUUSD", D(4170), D(4170), D(4180), [D(4160 - i) for i in range(n)])
        yield logic.format_signal(sig)
    yield logic.format_tp_hit(sig, 1)
    yield logic.format_tp_change(2, D("4106.5"))
    yield logic.format_tp_update(sig)
    yield logic.format_be(sig)
    for hits, moved in ((0, False), (1, True), (1, False)):
        yield logic.format_stop(sig, hits, moved)
    yield from (logic.CANCEL_TEXT, logic.REENTRY_TEXT, logic.ENTER_TEXT, logic.RISK_TEXT)

    results = {1: {"r": D(2), "sl": False}, 2: {"r": D(-1), "sl": True}, 3: {"r": D(0), "sl": True}}
    for month in range(1, 13):
        title = f"торговая сессия {logic.ru_date(date(2026, month, 5))}:"
        yield logic.format_stats(title, results)
        yield logic.format_stats(title, results, unit="%")

    for entry, tp in ((D("4050.12"), D(4068)), (None, None)):
        yield forexbulls.format_signal("BUY", "XAUUSD", entry, D(4019), tp)
    for price in (D(4060), None):
        yield forexbulls.format_close(D(4050), D(4019), price)
        yield forexbulls.format_tp(D(4050), D(4019), price)
    for sl in (D(4019), D(4050), D(4040)):
        yield forexbulls.format_stop("BUY", D(4050), D(4019), sl)
    yield "закрываем сделку по текущей цене."
    yield "переносим стоп-лосс на 4050.00"

    yield capoo.format_open("SELL", D("4170.5"))
    yield capoo.format_open("BUY", None)
    yield format_signal_noprice("SELL", D(4180), [D(4160), D(4150), D(4140)])
    for r in (D("0.25"), D(0)):
        yield capoo.format_be_closed(r)
    yield capoo.format_close(None, None)
    yield capoo.format_close(D(4150), D("0.67"))
    for r, moved in ((D(-1), False), (D(0), True), (D("0.3"), True)):
        yield capoo.format_stop(r, moved)
    yield capoo.format_sl_move(D(4147))
    yield "по остальным ордерам переставляем стоп-лосс в безубыток 4170"
    yield "закрываем один ордер по текущей цене"
    yield "закрываем один ордер по текущей цене 4150, +0.22R"

    signal = ("#XAUUSD LONG 📈\n\n🔸 Вход сейчас или 4128.01\n🛑 SL 4125.39\n\n"
              + "\n".join(f"🎯 TP{i}  413{i}.63" for i in range(1, 5)))
    for text in (signal,
                 "✅ XAUUSD TP 1 ВЗЯТ 📈\n\n+1.00% (1.00% риск)\n\nРекомендуем перевести позицию в безубыток",
                 "🏁 XAUUSD ФИНАЛЬНЫЙ TP ВЗЯТ 📉\n+4.00% (1.00% риск)",
                 "❌ XAUUSD Сработал стоп-лосс\n📉 -1.00% закрыто по этой сделке.",
                 "🛡 XAUUSD остановлен на БУ\nЗафиксировано: +0.50%"):
        yield retra.format_message(text)[1]


class TestEnglish(unittest.TestCase):
    def test_every_bot_post_translates_with_same_numbers_and_links(self):
        for post in bot_posts():
            out = to_english(post)
            self.assertIsNotNone(out, post)
            self.assertIsNone(CYRILLIC.search(out), out)
            self.assertEqual(re.findall(r"\d+(?:\.\d+)?", out), re.findall(r"\d+(?:\.\d+)?", post), out)
            self.assertEqual(re.findall(r'href="[^"]*"', out), re.findall(r'href="[^"]*"', post), out)

    def test_wording(self):
        self.assertEqual(to_english("🚨 сработал стоп-лосс. -1R"), "🚨 stop loss hit. -1R")
        self.assertEqual(to_english("торговая сессия 26 октября:"), "trading session 26 October:")

    def test_manual_posts_are_skipped(self):
        for text in ("Друзья, сегодня без сделок", "Good morning!", "#GOLD 4128",
                     "🚨 сработал стоп-лосс. -1R\n\nне расстраиваемся, отобьём"):
            self.assertIsNone(to_english(text), text)

    def test_custom_header_is_dropped(self):
        post = forexbulls.format_signal("BUY", "XAUUSD", D(4050), D(4019), D(4068), header="Наш <лучший> сетап")
        out = to_english(post)
        self.assertTrue(out.startswith("#GOLD LONG\n"), out)


class TestMirror(unittest.TestCase):
    def setUp(self):
        self.bot, self.db, self.alerts = Bot(), DB(":memory:"), []

        async def alert(text):
            self.alerts.append(text)

        self.mirror = Mirror(self.bot, self.db, -1003978977082, -1002, alert=alert)

    def test_reply_photo_and_edit(self):
        async def run():
            r = Reader()
            await self.mirror.process(msg(1, "◻️Вход 4128", photo=True), r)
            await self.mirror.process(msg(1, "◻️Вход 4128", photo=True), r)              # повтор
            await self.mirror.process(msg(2, "переносим стоп-лосс на 4100", reply=1), r)
            await self.mirror.process(msg(2, "переносим стоп-лосс на 4100", reply=1), r, edited=True)  # реакция
            await self.mirror.process(msg(2, "переносим стоп-лосс на 4101", reply=1), r, edited=True)
            await self.mirror.process(msg(1, "◻️Вход 4129", photo=True), r, edited=True)
            await self.mirror.process(msg(9, "◻️Вход 4000"), r, edited=True)             # не копировали
            await self.mirror.process(msg(3, "◻️Вход 4000", document=True), r)           # видео
            await self.mirror.process(msg(4, "привет всем"), r)                          # ручной пост
            await self.mirror.process(msg(5, "", photo=True), r)                         # фото без подписи
        asyncio.run(run())
        self.assertEqual(self.bot.calls, [
            ("photo", "◻️Entry 4128", None),
            ("text", "moving stop loss to 4100", 101),
            ("editMessageText", "moving stop loss to 4101", 102),
            ("editMessageCaption", "◻️Entry 4129", 101)])
        self.assertEqual(self.alerts, [])

    def test_send_failure_alerts_admin(self):
        async def fail(*a, **k):
            raise RuntimeError("sendMessage: no rights")

        self.bot.send = fail
        asyncio.run(self.mirror.process(msg(5, "◻️Вход 4128"), Reader()))
        self.assertIn("/3978977082/5", self.alerts[0])

    def test_first_start_skips_history_then_catches_up_recent(self):
        history = [msg(1, "◻️Вход 1")]

        async def run():
            await self.mirror.catch_up(Reader(history))
            history.extend([msg(2, "◻️Вход 2", age=120), msg(3, "◻️Вход 3")])
            await self.mirror.catch_up(Reader(history))
        asyncio.run(run())
        self.assertEqual([c[1] for c in self.bot.calls], ["◻️Entry 3"])

    @unittest.skipUnless(find_spec("telethon"), "нет telethon")
    def test_formatting(self):
        from telethon.tl.types import MessageEntityBold, MessageEntityTextUrl
        entities = [MessageEntityBold(3, 3), MessageEntityTextUrl(11, 6, "https://t.me/c/1/134")]
        out = to_html(SimpleNamespace(message="🔥 TP1 <a> расчет", entities=entities))
        self.assertRegex(out, r'^🔥 <(strong|b)>TP1</(strong|b)> &lt;a&gt; <a href="https://t.me/c/1/134">расчет</a>$')

    @unittest.skipUnless(find_spec("telethon"), "нет telethon")
    def test_footer_links_survive_telethon(self):
        from telethon.extensions import html
        for post in bot_posts():
            if "<a " in post:
                text, entities = html.parse(post)
                out = to_english(to_html(SimpleNamespace(message=text, entities=entities)))
                self.assertIsNotNone(out, post)


if __name__ == "__main__":
    unittest.main()
