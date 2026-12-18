"""Выгрузка истории канала в JSONL — чтобы по ней написать правила нового источника.

    systemctl stop signalbot          # сессия аккаунта одна, бот должен быть остановлен
    venv/bin/python -m signalbot.dump "Capoo" 180
    systemctl start signalbot

Первый аргумент — часть названия канала (или его ID), второй — сколько дней назад (по умолчанию 180).
Файл: data/dump_<id>.jsonl — по строке на сообщение: id, дата, реплай, есть ли медиа, текст.
"""
import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone

from telethon import TelegramClient

from . import config


async def main(ref: str, days: int):
    client = TelegramClient(config.SESSION, config.API_ID, config.API_HASH)
    await client.connect()
    if not await client.is_user_authorized():
        sys.exit("аккаунт не авторизован: python -m signalbot.login")
    chat = None
    async for d in client.iter_dialogs():
        if str(d.id) == ref or ref.lower() in (d.name or "").lower():
            chat = d
            break
    if chat is None:
        sys.exit(f"канал «{ref}» не найден среди ваших диалогов")
    since = datetime.now(timezone.utc) - timedelta(days=days)
    path = config.BASE / "data" / f"dump_{chat.id}.jsonl"
    n = 0
    with open(path, "w", encoding="utf-8") as f:
        async for m in client.iter_messages(chat.entity):
            if m.date < since:
                break
            f.write(json.dumps({
                "id": m.id,
                "date": m.date.isoformat(),
                "reply_to": m.reply_to.reply_to_msg_id if m.reply_to else None,
                "media": type(m.media).__name__ if m.media else None,
                "text": m.message or "",
            }, ensure_ascii=False) + "\n")
            n += 1
    print(f"{chat.name} (id {chat.id}): {n} сообщений за {days} дн. -> {path}")
    await client.disconnect()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    asyncio.run(main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 180))
