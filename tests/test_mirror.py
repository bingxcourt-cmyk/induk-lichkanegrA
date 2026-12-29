import asyncio
import sys
import unittest
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from signalbot.db import DB
from signalbot.mirror import EnglishTranslator, Mirror, faithful, to_html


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


class Translator:
    async def translate(self, text):
        return None if "сломано" in text else "EN " + text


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


class TestMirror(unittest.TestCase):
    def setUp(self):
        self.bot, self.db, self.alerts = Bot(), DB(":memory:"), []

        async def alert(text):
            self.alerts.append(text)

        self.mirror = Mirror(self.bot, self.db, -1003978977082, -1002, Translator(), alert=alert)

    def test_reply_photo_and_edit(self):
        async def run():
            r = Reader()
            await self.mirror.process(msg(1, "сигнал <4128>", photo=True), r)
            await self.mirror.process(msg(1, "сигнал <4128>", photo=True), r)          # повтор
            await self.mirror.process(msg(2, "тейк", reply=1), r)
            await self.mirror.process(msg(2, "тейк", reply=1), r, edited=True)         # реакция, не правка
            await self.mirror.process(msg(2, "тейк 2", reply=1), r, edited=True)
            await self.mirror.process(msg(1, "сигнал 4129", photo=True), r, edited=True)
            await self.mirror.process(msg(9, "старый пост"), r, edited=True)           # не копировали
            await self.mirror.process(msg(3, "видео", document=True), r)
        asyncio.run(run())
        self.assertEqual(self.bot.calls, [
            ("photo", "EN сигнал &lt;4128&gt;", None),
            ("text", "EN тейк", 101),
            ("editMessageText", "EN тейк 2", 102),
            ("editMessageCaption", "EN сигнал 4129", 101)])

    def test_untranslated_is_not_posted(self):
        asyncio.run(self.mirror.process(msg(5, "сломано"), Reader()))
        self.assertEqual(self.bot.calls, [])
        self.assertIn("/3978977082/5", self.alerts[0])

    def test_first_start_skips_history_then_catches_up_recent(self):
        history = [msg(1, "давно")]

        async def run():
            await self.mirror.catch_up(Reader(history))
            history.extend([msg(2, "два часа назад", age=120), msg(3, "только что")])
            await self.mirror.catch_up(Reader(history))
        asyncio.run(run())
        self.assertEqual([c[1] for c in self.bot.calls], ["EN только что"])

    @unittest.skipUnless(find_spec("telethon"), "нет telethon")
    def test_formatting(self):
        from telethon.tl.types import MessageEntityBold, MessageEntityTextUrl
        entities = [MessageEntityBold(3, 3), MessageEntityTextUrl(11, 6, "https://t.me/c/1/134")]
        out = to_html(SimpleNamespace(message="🔥 TP1 <a> расчет", entities=entities))
        self.assertRegex(out, r'^🔥 <(strong|b)>TP1</(strong|b)> &lt;a&gt; <a href="https://t.me/c/1/134">расчет</a>$')

    def test_translation_check(self):
        src = '🔥 TP1 взят - 4014, +0,11R\n<a href="https://t.me/c/1/134">расчет</a>'
        good = '🔥 TP1 hit - 4014, +0.11R\n<a href="https://t.me/c/1/134">calculation</a>'
        self.assertTrue(faithful(src, good))
        for bad in [good.replace("4014", "4041"), good.replace("hit", "взят"), good.replace("</a>", ""),
                    good.replace("/134", "/135"), ""]:
            self.assertFalse(faithful(src, bad), bad)
        self.assertEqual(asyncio.run(EnglishTranslator("", "m").translate("#GOLD 4128")), "#GOLD 4128")
        self.assertIsNone(asyncio.run(EnglishTranslator("", "m").translate("стоп")))


if __name__ == "__main__":
    unittest.main()
