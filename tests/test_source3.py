"""Правила «Capoo» (источник 3) без Telegram: python3 tests/test_source3.py"""
import asyncio, os, sys, tempfile, types
from datetime import datetime
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.modules.setdefault("aiohttp", types.ModuleType("aiohttp"))

from signalbot.capoo import classify, parse_open
from signalbot.db import DB
from signalbot.prices import NoPrices
from signalbot.source3 import Source3

WAIT = ("🔔 ОЖИДАЕМ ПОЗИЦИЮ\n\nОткрывайте позицию тремя ордерами.\n\n✅ После достижения TP#1:\n\n"
        "• Закрываем первый ордер.\n• Второй и третий ордер переносим в безубыток.")
OPEN_SELL = "🔴 XAU/USD — SELL \n\nОткрываем SELL по золоту по текущей цене."
OPEN_EN = "XAU/USD — SELL 🔴\n\nOpen a SELL on Gold at the current price."
LEVELS = "XAUUSD SELL\n\nStop-Loss: 3791\n\nTake-Profit #1: 3778\nTake-Profit #2: 3774\nTake-Profit #3: 3768"
BE = "🔔 ПЕРЕНОСИМ STOP-LOSS В БЕЗУБЫТОК\n\nПеренесите Stop-Loss для всех ордеров в безубыток (на цену входа)."
TP1 = ("🔔 TAKE-PROFIT #1\n\n✅ Первую часть позиции закрывается по Take-Profit #1\n\n"
       "🔒2 и 3 части позиции перенесите Stop-Loss в безубыток (на цену входа)")
TP2 = ("🔔 TAKE-PROFIT #2\n\n✅ Вторую часть позиции закрываем по Take-Profit #2.\n\n"
       "🔒 Последнюю часть позиции оставляем в безубытке и продолжаем держать до Take-Profit #3.")
PROMO = ("ОБУЧАЮЩАЯ ПЛАТФОРМА СНОВА В СТРОЮ 👇🏻\n\nhttps://trading-club.net/\n\n"
         "Те, у кого есть аккаунты пользуйтесь этой ссылкой.\n\nУ кого аккаунта еще нет, пишите в личку сделаю.")

TWO_STOPS = ("По этим двум сделкам получили SL.\n\nТак как работали с короткими стоп-лоссами, риск на обе "
             "сделки не превысил стандартный риск на одну сделку.\n\nОжидаю новую точку входа")


def test_parse_open():
    o = parse_open(OPEN_SELL)
    assert (o.direction, o.has_levels) == ("SELL", False)
    assert parse_open("🟢 XAU/USD — BUY \n\nОткрываем BUY по золоту по текущей цене.").direction == "BUY"
    assert parse_open(OPEN_EN).direction == "SELL"
    o = parse_open(LEVELS)
    assert (o.direction, o.sl, o.tps) == ("SELL", Decimal(3791), [Decimal(3778), Decimal(3774), Decimal(3768)])
    o = parse_open("📈 XAU/USD BUY\n\nВход: Market / по текущей цене\n\nStop-Loss: 4046.5\nTake-Profit #1: 4062\n"
                   "Take-Profit #2: 4063\nTake-Profit #3: 4064\n❗️После Take-Profit #1 переносим второй ордер в безубыток.")
    assert (o.direction, o.sl, len(o.tps)) == ("BUY", Decimal("4046.5"), 3)
    assert parse_open("🤏 XAUUSD SELL 🤏\n\nStop-Loss: 4357\n\nTake-Profit #1: 4338").has_levels
    for junk in (WAIT, PROMO, "Аналитика по золоту на сегодня 📊", "XAUUSD", "", "Ожидаем TP-2 TP-3 ✅"):
        assert parse_open(junk) is None, junk


def test_classify():
    cases = {
        TP1: ("tp", 1), TP2: ("tp", 2), "🔔 TAKE-PROFIT #3\n\n✅ Тейк-профиты достигнуты": ("tp", 3),
        "TP2 ✅": ("tp", 2), "По этой сделки также TP3 ✅": ("tp", 3),
        BE: ("be",), "Переносим все ордера в безубыток (стоп-лосс на точку входа)": ("be",),
        "Моя точка входа — 4414.18\n\nТуда ставьте стоп-лосс сейчас.": ("be",),
        "Закрылись в безубыток ✅\n\nОжидаю новую точку входа.": ("beclosed",),
        "Остальные ордера закрылись в безубыток✅": ("beclosed",),
        "🔔 ЗАКРЫВАЕМ ПОЗИЦИЮ В БЕЗУБЫТОК\n\n✅позиции закрыты по цене входа": ("beclosed",),
        "Последний ордере закрылся в безубыток✅": ("beclosed",), "Закрылись в Б/У ✅": ("beclosed",),
        "Выбило в безубыток ✅": ("beclosed",), "Остальные ордера выбило в безубыток ✅": ("beclosed",),
        "Закрываем все ордера в профит ✅": ("close",), "Закрываем последний ордер в профит сейчас ✅": ("close",),
        "По этой сделке закрываем все ордера сейчас ‼️в безубыток или микро минус.": ("close",),
        "Закрываем все ордера в небольшой минус (-1.6 пипс)✅": ("close",),
        "Закрываем первый ордер в профит.\n\nОставшиеся 2 удерживаем": ("close1",),
        "SL\n\nПробили зону интереса.": ("sl",), "Получили короткий SL по этой сделке.": ("sl",),
        "Получаем Stop-Loss.": ("sl",), "Закрываемся по Stop-Loss.": ("sl",), "Выбило.": ("sl",),
        "По этой сделке получили короткий SL.": ("sl",), "Короткий SL": ("sl",),
        "Переносим все take-profit на 4200 ‼️": ("tpmove", Decimal(4200)),
        "Переносим 3-й take-profit на цену 4383.": ("tpmove", {3: Decimal(4383)}),
        "Переносим Take-Profit на новые уровни\n\nTP1 — 4198  \nTP2 — 4200\nTP3 — 4201":
            ("tpmove", {1: Decimal(4198), 2: Decimal(4200), 3: Decimal(4201)}),
        "Друзья по этой сделке замените значения Take-profit ✅\n\nTake-Profit #1: 3644\nTake-Profit #2: 3638":
            ("tpmove", {1: Decimal(3644), 2: Decimal(3638)}),
        "Перенесите Stop-loss на цену: 3656 ✅": ("slmove", Decimal(3656)),
        "Сместите SL по этой сделке на цену: 4060 ✅": ("slmove", Decimal(4060)),
        TWO_STOPS: ("sl", 2), "Получили SL по обеим сделкам.": ("sl", 2),
        "По обеим позициям получили короткий SL.": ("sl", 2), "Обе сделки закрылись по стопу": ("sl", 2),
        "По этим сделкам получили SL.": ("sl", 0),
        "По этим двум сделкам закрылись в безубыток ✅": ("beclosed", 2),
    }
    for text, want in cases.items():
        assert classify(text) == want, (text, classify(text))
    # реклама, отчёты, аналитика, болтовня — не копируем
    for junk in (WAIT, PROMO, "Отмена ❌\n\nНе получил подтверждение.", "Пока что отмена",
                 "Итоги торгового дня 🤝\n\n+835$", "Доброе утро 🌞", "Работаем с коротким Stop-loss.",
                 "Ожидаем тейк-профиты ✅", "Точку входа поймал ✅", "Друзья, забираем отличную сделку на +$3,000",
                 "Самая важная вещь при копировании сделок — это копировать всю систему",
                 "Закрываемся в безубыток, подробности в канале @capoo_club", ""):
        assert classify(junk) is None, junk


# ------------------------------------------------------- сценарии целиком

class FakeBot:
    def __init__(self):
        self.n, self.sent, self.edits = 100, [], []

    async def send(self, chat, text, reply_to=None, markup=None, html=False):
        self.n += 1
        self.sent.append((chat, reply_to, text))
        return self.n

    async def edit(self, chat, message_id, text, markup=None):
        self.edits.append((chat, message_id, text))


class FakePrices:
    price = Decimal("3783.2")

    async def get(self, symbol, direction):
        return self.price


class Msg:
    def __init__(self, id, text, reply=None, media=None):
        self.id, self.message, self.media = id, text, media
        self.reply_to = types.SimpleNamespace(reply_to_msg_id=reply) if reply else None


def setup(prices=None):
    db = DB(os.path.join(tempfile.mkdtemp(), "t.db"))
    rid = db.add_route(-1001, "CAPOO | Trading Club", -1002, "мой канал", datetime.now().isoformat())
    db.update_route(rid, rules="capoo")
    bot = FakeBot()
    return db, db.route(rid), bot, Source3(bot, db, prices or FakePrices(), datetime.now, admin_id=7)


def total(db, route):
    res = db.results("2000-01-01", "2100-01-01", route["id"])
    return sorted(str(v["r"]) for v in res.values())


def test_flow():
    """Вход → уровни дописываются в тот же пост → БУ → TP1, TP2 → остаток в безубыток; мусор не копируется."""
    db, route, bot, s = setup()

    async def run():
        for msg in [Msg(1, WAIT, media=object()), Msg(2, "Отмена ❌", 1), Msg(3, PROMO),
                    Msg(4, OPEN_SELL, media=object()),     # -> 101 сразу, вход 3783.2
                    Msg(4, OPEN_SELL, media=object()),     # дубль не шлём
                    Msg(5, LEVELS),                        # правка 101
                    Msg(6, "Работаем с коротким Stop-loss.", 4),
                    Msg(7, BE, media=object()),            # -> 102
                    Msg(8, TP1, media=object()),           # -> 103
                    Msg(9, TP2, media=object()),           # -> 104
                    Msg(10, "Итоги торгового дня 🤝\n\n+835$", media=object()),
                    Msg(11, "Закрылись в безубыток ✅", 4),  # реплай на пост входа -> 105
                    Msg(12, "Закрылись в безубыток ✅", 4)]:  # уже закрыта
            await s.handle(route, msg)
    asyncio.run(run())

    assert [r for _, r, _ in bot.sent] == [None, 101, 101, 101, 101], bot.sent
    assert bot.sent[0][2].startswith("#GOLD SHORT ⬇️\n\nоткрываем 3 равных ордера по текущей цене")
    assert "◻️Вход 3783.2" in bot.sent[0][2] and "⏳" in bot.sent[0][2]
    # вход 3783.2, SL 3791 — риск 7.8; TP1 0.67R/3, TP2 1.18R/3, TP3 1.95R/3
    assert bot.edits == [(-1002, 101, "#GOLD SHORT ⬇️\n\nоткрываем 3 равных ордера, дабы иметь возможность "
                          "фиксировать по одному ордеру на каждом тейк-профите\n\n◻️Вход 3783.2\n\n👺SL 3791\n\n"
                          "✅TP1: 3778 +0.22R\n✅TP2: 3774 +0.39R\n✅TP3: 3768 +0.65R")], bot.edits
    assert [t for _, _, t in bot.sent[1:]] == [
        "переставляем стоп-лосс в безубыток на точку входа 3783.2",
        "🔥 TP1 взят - 3778 GOLD, +0.22R",
        "🔥 TP2 взят - 3774 GOLD, +0.39R",
        "🤝 оставшиеся ордера закрыты в безубыток. итог позиции +0.61R",
    ]
    assert total(db, route) == ["0.61"]
    assert db.open_signals(route["id"]) == []


def test_stop_close_and_moves():
    db, route, bot, s = setup()
    fx = s.prices

    async def run():
        fx.price = Decimal(3650)
        await s.handle(route, Msg(1, OPEN_EN))                                            # 101
        await s.handle(route, Msg(2, "XAUUSD SELL\n\nStop-Loss: 3660\n\nTake-Profit #1: 3640\n"
                                     "Take-Profit #2: 3635\nTake-Profit #3: 3630"))
        await s.handle(route, Msg(3, "SL\n\nПробили зону интереса.", 1))                  # 102: -1R
        # уровни без поста входа — сигнал целиком по текущей цене
        fx.price = Decimal(4000)
        await s.handle(route, Msg(4, "XAUUSD BUY\n\nStop-Loss: 3990\n\nTake-Profit #1: 4010\n"
                                     "Take-Profit #2: 4020\nTake-Profit #3: 4030"))       # 103
        await s.handle(route, Msg(5, TP1))                                                # 104 + БУ
        fx.price = Decimal(4015)
        await s.handle(route, Msg(6, "Закрываем все ордера в профит ✅"))                  # 105: 2 ордера по 1.5R
        fx.price = Decimal(3700)
        await s.handle(route, Msg(7, "XAUUSD SELL\n\nStop-Loss: 3710\n\nTake-Profit #1: 3690\n"
                                     "Take-Profit #2: 3685\nTake-Profit #3: 3680"))       # 106
        await s.handle(route, Msg(8, "Переносим все take-profit на 3688 ‼️", 7))           # 107
        await s.handle(route, Msg(9, "Перенесите Stop-loss на цену: 3705 ✅", 7))          # 108
        await s.handle(route, Msg(10, "Получили короткий SL по этой сделке.", 7))         # 109: -0.50R
    asyncio.run(run())

    texts = [(r, t.split("\n")[0]) for _, r, t in bot.sent]
    assert texts == [
        (None, "#GOLD SHORT ⬇️"),
        (101, "🚨 сработал стоп-лосс. -1R"),
        (None, "#GOLD LONG ⬆️"),
        (103, "🔥 TP1 взят - 4010 GOLD, +0.33R"),
        (103, "закрываем оставшиеся ордера по текущей цене 4015, +1R"),
        (None, "#GOLD SHORT ⬇️"),
        (106, "🚨 обновляем тейк-профиты:"),
        (106, "переносим стоп-лосс на 3705"),
        (106, "🚨 сработал стоп-лосс. -0.50R"),
    ], texts
    assert bot.sent[3][2].endswith("по остальным ордерам переставляем стоп-лосс в безубыток 4000")
    assert "✅TP1: 3688 +0.40R" in bot.sent[6][2]
    assert total(db, route) == ["-0.50", "-1.00", "1.33"]


def test_two_stops():
    """Две сделки подряд, затем один общий пост про два стопа — стоп уходит ответом на обе."""
    db, route, bot, s = setup()
    levels = ("XAUUSD SELL\n\nStop-Loss: {}\n\nTake-Profit #1: 3606\nTake-Profit #2: 3600\n"
              "Take-Profit #3: 3593")

    async def run():
        s.prices.price = Decimal(3615)
        await s.handle(route, Msg(1, OPEN_SELL))                  # 101
        await s.handle(route, Msg(2, levels.format("3620")))
        await s.handle(route, Msg(3, OPEN_SELL))                  # 102
        await s.handle(route, Msg(4, levels.format("3620.5")))
        await s.handle(route, Msg(5, "Перенесите stop-loss по этой сделке на цену 3620.", 3))  # 103
        await s.handle(route, Msg(6, TWO_STOPS))                  # 104, 105
        await s.handle(route, Msg(6, TWO_STOPS))                  # повтор ничего не шлёт
    asyncio.run(run())

    assert [(r, t) for _, r, t in bot.sent[3:]] == [
        (101, "🚨 сработал стоп-лосс. -1R"),
        (102, "🚨 сработал стоп-лосс. -0.91R"),
    ], bot.sent
    assert total(db, route) == ["-0.91", "-1.00"]
    assert db.open_signals(route["id"]) == []


def test_edit():
    db, route, bot, s = setup()

    async def run():
        await s.handle(route, Msg(1, OPEN_SELL))
        await s.handle(route, Msg(2, LEVELS))
        await s.handle_edit(route, Msg(2, LEVELS.replace("3791", "3790")))
    asyncio.run(run())
    assert len(bot.edits) == 2 and "👺SL 3790" in bot.edits[1][2]


def test_no_price():
    db, route, bot, s = setup(NoPrices())

    async def run():
        await s.handle(route, Msg(1, OPEN_SELL))
        await s.handle(route, Msg(2, LEVELS))
        await s.handle(route, Msg(3, TP1))
    asyncio.run(run())
    to_channel = [m for m in bot.sent if m[0] == -1002]
    assert len(to_channel) == 1 and "◻️Вход по рынку" in to_channel[0][2]
    assert "◻️Вход по рынку" in bot.edits[0][2] and "✅TP1: 3778" in bot.edits[0][2] and "R\n" not in bot.edits[0][2] + "\n"
    assert any(m[0] == 7 for m in bot.sent)  # админ предупреждён
    assert db.open_signals(route["id"]) == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
