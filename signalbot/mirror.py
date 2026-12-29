"""Английская копия канала: всё, что выходит в канале-источнике (Aurum Research Club),
переводим и публикуем вторым ботом в отдельный канал. Ответы остаются ответами, фото — с подписью,
правки переносятся. История до первого запуска не публикуется."""
import asyncio
import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

log = logging.getLogger("mirror")

CATCH_UP = timedelta(hours=1)  # после перезапуска старее этого не досылаем: сигнал уже неактуален
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
TAG = re.compile(r"<[^>]+>")
FORMATTING = ("Bold", "Italic", "Underline", "Strike", "Code", "Pre", "TextUrl", "Blockquote")

PROMPT = """You translate posts of a Russian-language trading signals channel into English for its \
English-language twin channel. Reply with the translated post only: no preamble, quotes or comments.

Keep every number, price, ticker, hashtag, emoji, line break, HTML tag and URL exactly as in the \
original. The one change to numbers: a decimal comma becomes a decimal point. Do not add, drop or \
explain anything.

Use the wording of an English trading channel: тейк / тейк-профит is TP or take profit, стоп-лосс is \
stop loss, безубыток / БУ is breakeven (BE), к депозиту is "to the deposit", итог дня is daily \
summary, вход is entry, отменяем ордера is "cancelling the orders"."""


def numbers(text: str) -> Counter:
    return Counter(n.replace(",", ".") for n in NUMBER.findall(text))


def faithful(source: str, result: str) -> bool:
    """Перевод годится: русского не осталось, все цифры и разметка на месте."""
    return (bool(result) and not CYRILLIC.search(result)
            and not numbers(source) - numbers(result)
            and Counter(TAG.findall(source)) == Counter(TAG.findall(result)))


class EnglishTranslator:
    def __init__(self, api_key: str, model: str):
        self.model = model
        self.client = None
        if api_key:
            from anthropic import AsyncAnthropic  # импорт здесь, чтобы тесты шли без пакета
            self.client = AsyncAnthropic(api_key=api_key)

    async def translate(self, text: str):
        """Английский текст или None. Пост без русского возвращается как есть."""
        if not CYRILLIC.search(text):
            return text
        if self.client is None:
            log.error("ANTHROPIC_API_KEY не задан — переводить нечем")
            return None
        for _ in range(2):
            try:
                resp = await self.client.beta.messages.create(
                    model=self.model,
                    max_tokens=8000,
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                    output_config={"effort": "low"},
                    system=PROMPT,
                    messages=[{"role": "user", "content": text}],
                )
            except Exception:
                log.exception("ошибка Claude API")
                continue
            out = "".join(b.text for b in resp.content if b.type == "text").strip()
            if resp.stop_reason == "end_turn" and faithful(text, out):
                return out
            log.warning("перевод отклонён (%s): %r -> %r", resp.stop_reason, text, out)
        return None


def to_html(msg) -> str:
    """Текст сообщения с разметкой, которую принимает Bot API."""
    text = msg.message or ""
    entities = [e for e in (getattr(msg, "entities", None) or [])
                if type(e).__name__.removeprefix("MessageEntity") in FORMATTING]
    if not entities:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    from telethon.extensions import html
    return html.unparse(text, entities)


def photo_of(msg) -> bool:
    return bool(getattr(msg, "photo", None)) and not getattr(msg, "web_preview", None)


def unsupported(msg) -> bool:
    """Служебные сообщения, видео, голосовые, файлы и стикеры не копируем."""
    if getattr(msg, "action", None):
        return True
    return bool(getattr(msg, "document", None)) and not getattr(msg, "web_preview", None)


class Mirror:
    def __init__(self, bot, db, source: int, target: int, translator, alert=None):
        self.bot, self.db = bot, db
        self.source, self.target = source, target
        self.translator = translator
        self.alert = alert  # async (text) -> None: сообщить админу, что пост не ушёл
        self.queue = None  # создаётся в attach, внутри работающего цикла asyncio
        self.cursor_key = f"en_cursor:{source}:{target}"
        db.conn.execute("""CREATE TABLE IF NOT EXISTS mirror_messages (
            source INTEGER NOT NULL, src_id INTEGER NOT NULL, target INTEGER NOT NULL,
            dst_id INTEGER NOT NULL, photo INTEGER NOT NULL, text TEXT NOT NULL,
            PRIMARY KEY(source, src_id, target))""")
        db.conn.commit()

    def mapped(self, src_id):
        return self.db.conn.execute(
            "SELECT * FROM mirror_messages WHERE source=? AND src_id=? AND target=?",
            (self.source, src_id, self.target)).fetchone()

    def remember(self, src_id, dst_id, photo, text):
        self.db.conn.execute("INSERT OR REPLACE INTO mirror_messages VALUES (?,?,?,?,?,?)",
                             (self.source, src_id, self.target, dst_id, int(photo), text))
        self.db.conn.commit()

    async def handle(self, msg, reader, edited=False):
        if unsupported(msg):
            return
        text, photo = to_html(msg), photo_of(msg)
        if not text and not photo:
            return
        old = self.mapped(msg.id)
        # правкой считаем только новый текст: реакции и счётчики тоже приходят как правки
        if (old is None) == edited or (old and old["text"] == text):
            return
        english = await self.translator.translate(text) if text else ""
        if english is None:
            await self._report(msg, "не переведён")
            return
        if old:
            await self._edit(old, english)
            self.remember(msg.id, old["dst_id"], old["photo"], text)
            return
        parent_id = msg.reply_to.reply_to_msg_id if msg.reply_to else None
        parent = self.mapped(parent_id) if parent_id else None
        reply = parent["dst_id"] if parent else None
        if photo:
            data = await reader.download_media(msg, file=bytes)
            if len(english) <= 1024:
                dst = await self.bot.send_photo(self.target, data, english, reply_to=reply)
            else:  # подпись не помещается: фото, а текст — следом ответом на него
                first = await self.bot.send_photo(self.target, data, "", reply_to=reply)
                dst = await self.bot.send(self.target, english, reply_to=first, html=True)
                photo = False
        else:
            dst = await self.bot.send(self.target, english, reply_to=reply, html=True)
        self.remember(msg.id, dst, photo, text)
        log.info("en: %s -> %s", msg.id, dst)

    async def _edit(self, old, english):
        method, field = ("editMessageCaption", "caption") if old["photo"] else ("editMessageText", "text")
        params = {"chat_id": self.target, "message_id": old["dst_id"], "parse_mode": "HTML", field: english}
        if not old["photo"]:
            params["disable_web_page_preview"] = True
        try:
            await self.bot.call(method, **params)
        except RuntimeError as e:
            if "not modified" not in str(e):
                raise

    async def _report(self, msg, what):
        log.error("en: пост %s %s", msg.id, what)
        if self.alert:
            link = f"https://t.me/c/{str(abs(self.source))[3:]}/{msg.id}"
            try:
                await self.alert(f"⚠️ Английский канал: пост {what}. {link}")
            except Exception:
                log.exception("en: не удалось предупредить админа")

    async def process(self, msg, reader, edited=False):
        try:
            await self.handle(msg, reader, edited=edited)
        except Exception:
            log.exception("en: сообщение %s", msg.id)
            await self._report(msg, "не отправлен")
        if not edited:
            self.db.set(self.cursor_key, max(int(self.db.get(self.cursor_key, 0)), msg.id))

    async def catch_up(self, reader):
        """Досылаем вышедшее, пока сервис был остановлен. При первом запуске только запоминаем место."""
        cursor = self.db.get(self.cursor_key)
        if cursor is None:
            latest = await reader.get_messages(self.source, limit=1)
            self.db.set(self.cursor_key, latest[0].id if latest else 0)
            return
        since = datetime.now(timezone.utc) - CATCH_UP
        async for msg in reader.iter_messages(self.source, min_id=int(cursor), reverse=True):
            if msg.date >= since:
                await self.process(msg, reader)

    async def run(self, reader):
        """Один обработчик по очереди: ответы не обгоняют свой сигнал, а перевод не тормозит пересылку."""
        try:
            await self.catch_up(reader)
        except Exception:
            log.exception("en: не удалось догрузить пропущенное")
        while True:
            msg, edited = await self.queue.get()
            await self.process(msg, reader, edited=edited)

    def attach(self, reader):
        from telethon import events

        self.queue = asyncio.Queue()

        async def on_new(event):
            self.queue.put_nowait((event.message, False))

        async def on_edit(event):
            self.queue.put_nowait((event.message, True))

        reader.add_event_handler(on_new, events.NewMessage(chats=self.source))
        reader.add_event_handler(on_edit, events.MessageEdited(chats=self.source))
        self.task = asyncio.create_task(self.run(reader))
        log.info("en: копирую %s -> %s на английском", self.source, self.target)
