"""Перевод постов бота на английский по шаблонам, без внешних сервисов.

Переводим построчно. Пост считается постом бота, если в нём есть русские строки и каждая
совпала с шаблоном; всё остальное (ручные посты) не копируется. Изменили или добавили текст
поста в другом модуле — добавьте строку сюда и в tests/test_mirror.py."""
import re

CYRILLIC = re.compile(r"[А-Яа-яЁё]")

MONTHS = dict(zip(
    "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split(),
    "January February March April May June July August September October November December".split()))

P = r"(\d+(?:\.\d+)?)"                # цена
R = r"([+-]?\d+(?:\.\d+)?(?:R|%))"    # итог в R или % депозита
LINK = r'<a href="([^"]*)">'
ARROW = r"(📈|📉)"

_EACH_TP = ", дабы иметь возможность фиксировать по одному ордеру на каждом тейк-профите"
_EACH_TP_EN = " so we can close one order at each take profit"

# строка целиком (регулярное выражение) -> замена
LINES = [
    # сигнал «Стандарт» и Capoo
    (r"открываем 1 ордер", "opening 1 order"),
    (rf"открываем (\d+) равных ордер\w*{_EACH_TP}", rf"opening \1 equal orders{_EACH_TP_EN}"),
    (rf"открываем (\d+) равных ордер\w* по текущей цене{_EACH_TP}",
     rf"opening \1 equal orders at the current price{_EACH_TP_EN}"),
    (rf"◻️Вход {P}", r"◻️Entry \1"),
    (r"◻️Вход по рынку", "◻️Entry at market"),
    (r"⏳ стоп-лосс и тейк-профиты — через минуту, допишем в этот пост",
     "⏳ stop loss and take profits coming in a minute, we will add them to this post"),
    # ответы на сигнал
    (rf"🔥 TP(\d+) взят - {P} (\S+), {R}", r"🔥 TP\1 hit - \2 \3, \4"),
    (rf"🚨 меняем TP(\d+) на {P}", r"🚨 changing TP\1 to \2"),
    (r"🚨 обновляем тейк-профиты:", "🚨 updating take profits:"),
    (rf"переставляем стоп-лосс в безубыток на точку входа {P}",
     r"moving stop loss to breakeven at the entry point \1"),
    (rf"по остальным ордерам переставляем стоп-лосс в безубыток {P}",
     r"moving stop loss to breakeven at \1 on the remaining orders"),
    (rf"переносим стоп-лосс на {P}", r"moving stop loss to \1"),
    (r"🚨 сработал стоп-лосс в безубыток\. 0R", "🚨 stop loss hit at breakeven. 0R"),
    (rf"🚨 сработал стоп-лосс\. {R}", r"🚨 stop loss hit. \1"),
    (rf"🚨 сработал перенесённый стоп-лосс\. {R}", r"🚨 moved stop loss hit. \1"),
    (r"отменяем ордера по этой позиции", "cancelling the orders on this position"),
    (r"🔁 перезаход: позиция снова активна", "🔁 re-entry: the position is active again"),
    (r"✅ заходим в позицию сейчас", "✅ entering the position now"),
    (r"⚠️ очень высокий риск — снижайте риск на сделку максимально",
     "⚠️ very high risk — keep your risk on this trade to a minimum"),
    (rf"🤝 оставшиеся ордера закрыты в безубыток\. итог позиции {R}",
     r"🤝 remaining orders closed at breakeven. position result \1"),
    (r"🤝 позиция закрыта в безубыток\. 0R", "🤝 position closed at breakeven. 0R"),
    (r"закрываем оставшиеся ордера по текущей цене", "closing the remaining orders at the current price"),
    (rf"закрываем оставшиеся ордера по текущей цене {P}, {R}",
     r"closing the remaining orders at the current price \1, \2"),
    (r"закрываем один ордер по текущей цене", "closing one order at the current price"),
    (rf"закрываем один ордер по текущей цене {P}, {R}", r"closing one order at the current price \1, \2"),
    # Forex Bulls
    (rf"Вход {P}", r"Entry \1"),
    (r"Вход по рынку", "Entry at market"),
    (r"Takeprofit: открытый", "Takeprofit: open"),
    (rf"в {LINK}этом</a> боте отображено точное количество лотов, на которое нужно открыть позицию, "
     r"дабы при стопе ты потерял ровно 1% от своего депозита",
     r'<a href="\1">This bot</a> shows the exact lot size to open, so that a stop loss costs you '
     r"exactly 1% of your deposit"),
    (r"закрываем сделку в профит по текущей цене\.", "closing the trade in profit at the current price."),
    (rf"закрываем сделку в профит по текущей цене\. {R} к депозиту",
     r"closing the trade in profit at the current price. \1 to the deposit"),
    (r"🔥 тейк-профит взят\.", "🔥 take profit hit."),
    (rf"🔥 тейк-профит взят\. {R} к депозиту", r"🔥 take profit hit. \1 to the deposit"),
    (r"сработал стоп-лосс в безубыток\. 0% к депозиту", "stop loss hit at breakeven. 0% to the deposit"),
    (rf"🚨 сработал стоп-лосс\. {R} к депозиту", r"🚨 stop loss hit. \1 to the deposit"),
    (r"закрываем сделку по текущей цене\.", "closing the trade at the current price."),
    # индикатор #1 (пересылка из ретры)
    (rf"🔸 Вход сейчас или {P}", r"🔸 Entry now or \1"),
    (rf"✅ GOLD TP (\d) ВЗЯТ {ARROW}", r"✅ GOLD TP \1 HIT \2"),
    (rf"🏁 GOLD ФИНАЛЬНЫЙ TP ВЗЯТ {ARROW}", r"🏁 GOLD FINAL TP HIT \1"),
    (r"📈 Прибыль по сделке:", "📈 Trade profit:"),
    (rf"{R} \({R} риск\)", r"\1 (\2 risk)"),
    (r"⚡️ Рекомендуем перевести позицию в безубыток \(БУ\)",
     "⚡️ We recommend moving the position to breakeven (BE)"),
    (r"❌ GOLD Сработал стоп-лосс", "❌ GOLD Stop loss hit"),
    (rf"📉 {R} закрыто по этой сделке\.", r"📉 \1 closed on this trade."),
    (r"Риск под контролем 🎯", "Risk under control 🎯"),
    (r"🛡 GOLD ОСТАНОВЛЕН НА БУ", "🛡 GOLD STOPPED AT BE"),
    (rf"Зафиксировано: {R}", r"Locked in: \1"),
    (rf"{LINK}пообщаться насчет сделки</a>", r'<a href="\1">discuss the trade</a>'),
    (rf"{LINK}получать автоматический расчет позиции</a>", r'<a href="\1">get automatic position sizing</a>'),
    # итоги дня
    (rf"торговая сессия (\d+) ({'|'.join(MONTHS)}):", lambda m: f"trading session {m[1]} {MONTHS[m[2]]}:"),
    (r"✅профитных позиций - (\d+)", r"✅profitable positions - \1"),
    (r"🚨стоп-лоссов - (\d+)", r"🚨stop losses - \1"),
    (r"🤝в безубыток - (\d+)", r"🤝breakeven - \1"),
    (rf"🏁итог дня: {R}", r"🏁daily total: \1"),
]
RULES = [(re.compile(pattern), repl) for pattern, repl in LINES]

TITLE = re.compile(r"#\S+ (?:LONG|SHORT)\b")   # строка с инструментом в сигнале
LOTS_NOTE = "боте отображено точное количество лотов"  # подпись сигнала Forex Bulls


def _line(line: str):
    """Английская строка или None, если строка русская и незнакомая."""
    line = line.strip()
    if not CYRILLIC.search(line):
        return line
    for pattern, repl in RULES:
        m = pattern.fullmatch(line)
        if m:
            return repl(m) if callable(repl) else m.expand(repl)
    return None


def to_english(text: str):
    """Пост на английском или None — это не пост бота."""
    if not CYRILLIC.search(text):
        return None
    lines = text.split("\n")
    out = [_line(x) for x in lines]
    # свой заголовок сигнала Forex Bulls («🏷 Заголовок сигнала») переводить нечем — убираем его
    if LOTS_NOTE in text:
        title = next((i for i, x in enumerate(lines) if TITLE.match(x.strip())), 0)
        out = [x for x in out[:title] if x is not None] + out[title:]
    if any(x is None for x in out):
        return None
    return "\n".join(out).strip("\n")
