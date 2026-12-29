"""Подключение английского канала:  venv/bin/python -m signalbot.en_setup -100…

Спрашивает токен второго бота (ввод скрыт), проверяет, что бот может публиковать в канале
и что перевод через Claude работает, и записывает настройки в .env."""
import asyncio
import sys
from getpass import getpass

from . import config
from .botapi import BotAPI
from .mirror import EnglishTranslator

ENV = config.BASE / ".env"


def save(values: dict):
    lines = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    lines = [x for x in lines if x.split("=", 1)[0].strip() not in values]
    lines += [f"{k}={v}" for k, v in values.items()]
    ENV.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def check_bot(token: str, channel: int):
    bot = BotAPI(token)
    try:
        me = await bot.me()
        chat = await bot.call("getChat", chat_id=channel)
        member = await bot.call("getChatMember", chat_id=chat["id"], user_id=me["id"])
    except RuntimeError as e:
        sys.exit(f"❌ {e}\nПроверьте токен, ID канала и что бот добавлен в канал администратором.")
    finally:
        await bot.close()
    if member["status"] != "creator" and not member.get("can_post_messages"):
        sys.exit(f"❌ У @{me['username']} нет права публиковать в «{chat.get('title')}».")
    print(f"✅ @{me['username']} может публиковать в «{chat.get('title')}»")


async def main():
    if len(sys.argv) != 2:
        sys.exit("Формат: venv/bin/python -m signalbot.en_setup -100XXXXXXXXXX")
    channel = int(sys.argv[1])
    if channel == config.EN_SOURCE_CHANNEL:
        sys.exit("❌ Это канал-источник. Нужен ID нового, английского канала.")
    token = getpass("Токен нового бота (ввод не виден): ").strip()
    await check_bot(token, channel)
    values = {"EN_BOT_TOKEN": token, "EN_CHANNEL": str(channel)}
    key = config.ANTHROPIC_API_KEY
    if not key:
        key = getpass("ANTHROPIC_API_KEY не задан. Ключ Claude API (ввод не виден): ").strip()
        values["ANTHROPIC_API_KEY"] = key
    sample = await EnglishTranslator(key, config.CLAUDE_MODEL).translate("🚨 сработал стоп-лосс. -1R")
    if sample is None:
        sys.exit("❌ Перевод не работает — проверьте ключ Claude API. .env не изменён.")
    print(f"✅ Перевод работает: {sample}")
    save(values)
    print("✅ Записано в .env. Теперь: systemctl restart signalbot")


if __name__ == "__main__":
    asyncio.run(main())
