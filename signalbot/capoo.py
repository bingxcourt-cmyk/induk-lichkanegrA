"""Источник 3 (CAPOO | Trading Club): разбор сообщений и тексты постов.

Форматы взяты из истории канала с августа по декабрь 2026. Канал торгует только золото,
позиция — тремя равными ордерами по рынку:

    🔔 ОЖИДАЕМ ПОЗИЦИЮ                              — не копируем (и его «Отмена ❌» тоже)
    🔴 XAU/USD — SELL / Открываем SELL … по текущей цене  — вход: публикуем сразу с текущей ценой
    XAUUSD SELL / Stop-Loss: … / Take-Profit #1…#3  — уровни через минуту: дописываем их в пост
    🔔 ПЕРЕНОСИМ STOP-LOSS В БЕЗУБЫТОК, 🔔 TAKE-PROFIT #2, «Закрылись в безубыток ✅», «SL» …

Копируем только то, что распознано как действие по сделке. Аналитика, отчёты «+3600$»,
реклама платформы и клуба, приветствия и всё нераспознанное не копируются.
Модуль не зависит от Telegram — его можно проверять тестами отдельно.
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal

from .logic import D, NUM, fmt_price, fmt_r, round2

SYMBOL = "XAUUSD"
ORDERS = 3

# «🔴 XAU/USD — SELL», «📉 XAU/USD SELL», «XAU/USD — SELL 🔴», «XAUUSD BUY»
HEAD_RE = re.compile(r"^\W*XAU\s*/?\s*USD\W{0,6}?\b(BUY|SELL)\b", re.I)
OPEN_NOW_RE = re.compile(r"\b(?:Открываем|Open\s+an?)\s+(BUY|SELL)\b|по\s+текущей\s+цене|\bcurrent\s+price\b"
                         r"|\bMarket\b", re.I)  # с 16.12 вход бывает по-английски
SL_DEF_RE = re.compile(r"\bStop\s*-?\s*Loss\s*:\s*" + NUM, re.I)
TP_DEF_RE = re.compile(r"\bTake\s*-?\s*Profit\s*#\s*(\d)\s*:\s*" + NUM, re.I)

LINK_RE = re.compile(r"https?://|www\.|t\.me/|@\w{4,}", re.I)

# тейк: «🔔 TAKE-PROFIT #2», «TP1 ✅»
TP_HIT_RE = re.compile(r"^\W*(?:По\s+этой\s+сделк\w+\s+(?:также\s+)?)?(?:TAKE\s*-?\s*PROFIT\s*#\s*|TP\s*#?\s*)(\d)\b"
                       r"(?!\s*[—–:-]\s*\d)", re.I)
# стоп в безубыток (позиция ещё открыта)
BE_MOVE_RE = re.compile(r"^\W*(?:ПЕРЕНОСИМ\s+STOP\s*-?\s*LOSS\s+В\s+БЕЗУБЫТОК"
                        r"|Переносим\s+все\s+ордера\s+в\s+безубыток"
                        r"|Моя\s+точка\s+входа\b|Мой\s+безубыток\b"
                        r"|Сразу\s+(?:переводим\s+)?в\s+безубыток)", re.I)
# позиция закрыта в безубыток: «Закрылись в безубыток ✅», «Остальные ордера закрылись в безубыток»,
# «🔔 ЗАКРЫВАЕМ ПОЗИЦИЮ В БЕЗУБЫТОК», «Закрываем все ордера в безубыток», «Закрылись в Б/У»
_REST = r"(?:(?:Остальные|Оставшиеся)\s+(?:в\s+|два\s+|\d\s+)?ордера\s+|Последний\s+ордер\w*\s+|Эта\s+сделка\s+|Все\s+ордера\s+)"
_BE = r"(?:безубыт\w*|Б/?У\b)"
BE_CLOSED_RE = re.compile(r"^\W*(?:Получили\s+безубыток\b"
                          r"|" + _REST + r"?выбило\s+в\s+" + _BE +
                          r"|" + _REST + r"?(?:Закрыл\w*|Закрыва\w*)(?:\s+(?:все|оставшиеся|остальные|\d)?\s*"
                          r"(?:ордера|позицию))?\s+(?:в|по)\s+" + _BE + ")", re.I)
# закрыть сейчас по текущей цене: «Закрываем все ордера в профит», «Закрываем последний ордер
# в профит сейчас ✅», «По этой сделке закрываем все ордера сейчас ‼️ в безубыток или небольшой минус»
CLOSE_NOW_RE = re.compile(r"^\W*(?:По\s+этой\s+(?:сделке|позиции)\s+)?Закрываем\s+(?:все|последний|оставш\w*|"
                          r"остальн\w*|третий)\s+(?:ордер\w*|позици\w*)\b(?:\s+(?:в\s+(?:профит|плюс|небольшой\s+минус|минус)|сейчас))",
                          re.I)
# закрыть один ордер по текущей цене: «Закрываем первый ордер в профит. Оставшиеся 2 удерживаем»
CLOSE_ONE_RE = re.compile(r"^\W*Закрываем\s+(?:первый|второй|один)\s+ордер\b", re.I)
# стоп: «SL», «Получили короткий SL», «Получаем Stop-Loss.», «Закрылись по стопу», «Короткий SL»
SL_HIT_RE = re.compile(r"^\W*(?:SL\b(?!\s*[:—–-]?\s*\d)|(?:Получ\w+\s+)?(?:короткий\s+)?(?:SL|Stop\s*-?\s*Loss)\b\s*"
                       r"(?:по\s+этой\s+(?:сделке|позиции))?\s*[.!✅]*\s*(?:$|\n)"
                       r"|(?:По\s+этой\s+(?:сделке|позиции)\s+)?получ\w+\s+(?:короткий\s+)?(?:SL|стоп)"
                       r"|Закры(?:л|ва)\w*(?:\s+[а-яё]+){0,2}?\s+по\s+(?:короткому\s+)?(?:стоп|SL\b|Stop)"
                       r"|Выбило(?!\s+в\s+(?:безубыт|Б/?У)))", re.I)
# перенос тейков: «Переносим все take-profit на уровень 4600», «Переносим 3-й take-profit на цену 4383»,
# «Переносим take-profit:\nTP1 — 4577.8\nTP2 — 4575.5»
TP_MOVE_RE = re.compile(r"^\W*Перено\w+\s+(?:(все)\s+)?(?:(\d)\s*-?\s*(?:й|ий)?\s+)?(?:ордера\s+)?take\s*-?\s*profit\w*"
                        r"(?:\s+на\s+(?:уровень|цену)?\s*:?\s*" + NUM + ")?", re.I)
TP_LIST_RE = re.compile(r"\b(?:TP|Take\s*-?\s*Profit\s*#)\s*(\d)\s*[—–:-]+\s*" + NUM, re.I)
# «Друзья по этой сделке замените значения Take-profit ✅ / Take-Profit #1: 3644 …»
TP_REPLACE_RE = re.compile(r"\b(?:замените|меняем|измените|обновляем)\b[^\n]{0,30}take\s*-?\s*profit", re.I)
# перенос стопа на цену: «Сместите SL по этой сделке на цену: 4060», «Переводим стоп 4147»,
# «Переносим стоп-лосс на 4036»
SL_MOVE_RE = re.compile(r"^\W*(?:Сместите|Смещаем|Переносим|Переводим|Переставляем|Переставьте|Перенесите)\s+"
                        r"(?:все\s+ордера\s+)?(?:SL|стоп\w*(?:\s*-?\s*лосс\w*)?|Stop\s*-?\s*Loss)\b[^\d\n]{0,30}?" + NUM, re.I)

# итог сразу по нескольким сделкам: «По этим двум сделкам получили SL», «Получили SL по обеим сделкам»,
# «Обе сделки закрылись по стопу»
GROUP_RE = re.compile(r"\bпо\s+(?:(?:этим|нашим|всем|обеим|двум|тр[её]м|2|3)\s+){1,2}(?:сделкам|позициям)\b"
                      r"|^\W*(?:обе|две|три|все)\s+(?:эти\s+)?(?:сделки|позиции)\b", re.I)
GROUP_KINDS = ("sl", "beclosed", "close")


@dataclass
class Open:
    """Вход в позицию: направление и, если уже есть, уровни."""
    direction: str
    sl: Decimal = None
    tps: list = field(default_factory=list)

    @property
    def has_levels(self) -> bool:
        return self.sl is not None and len(self.tps) > 0


def parse_open(text: str):
    """«🔴 XAU/USD — SELL / Открываем SELL по текущей цене», «XAUUSD SELL / Stop-Loss … / Take-Profit #1 …»,
    старый формат «📉 XAU/USD SELL / Вход: Market / Stop-Loss … / Take-Profit #1 …». Иначе None."""
    text = (text or "").strip()
    m = HEAD_RE.search(text)
    if not m or LINK_RE.search(text):
        return None
    direction = m.group(1).upper()
    sl = SL_DEF_RE.search(text)
    tps = {}
    for t in TP_DEF_RE.finditer(text):
        tps.setdefault(int(t.group(1)), D(t.group(2)))
    if sl and tps:
        return Open(direction, D(sl.group(1)), [tps[k] for k in sorted(tps)])
    if OPEN_NOW_RE.search(text):
        return Open(direction)
    return None


def classify(text: str):
    """Сообщение о сделке. Возвращает кортеж или None (не копировать):

    ('tp', idx) — тейк №idx взят; ('be',) — стоп в безубыток; ('beclosed',) — закрылись в безубыток;
    ('close',) — закрыть оставшиеся ордера по текущей цене; ('close1',) — закрыть один ордер; ('sl',) — стоп;
    ('tpmove', {idx: цена} | цена) — перенос тейков (цена — все тейки на один уровень);
    ('slmove', цена) — стоп на цену.

    Если итог относится сразу к нескольким сделкам, у ('sl' | 'beclosed' | 'close') есть второй элемент —
    сколько сделок (0 — все открытые): ('sl', 2).
    """
    text = (text or "").strip()
    if not text or LINK_RE.search(text):
        return None
    group = GROUP_RE.search(text.split("\n", 1)[0])
    if group:
        kind = _classify_one((text[:group.start()] + text[group.end():]).strip())
        if kind and kind[0] in GROUP_KINDS:
            words = group.group(0).lower()
            count = 2 if re.search(r"обе|две|двум|\b2\b", words) else \
                3 if re.search(r"три|тр[её]м|\b3\b", words) else 0
            return (kind[0], count)
    return _classify_one(text)


def _classify_one(text: str):
    m = TP_HIT_RE.search(text)
    if m:
        return ("tp", int(m.group(1)))
    if BE_CLOSED_RE.search(text):
        return ("beclosed",)
    if CLOSE_NOW_RE.search(text):
        return ("close",)
    if CLOSE_ONE_RE.search(text):
        return ("close1",)
    if BE_MOVE_RE.search(text):
        return ("be",)
    if SL_HIT_RE.search(text):
        return ("sl",)
    if TP_REPLACE_RE.search(text):
        listed = {int(i): D(p) for i, p in TP_LIST_RE.findall(text)}
        if listed:
            return ("tpmove", listed)
    m = TP_MOVE_RE.search(text)
    if m:
        listed = {int(i): D(p) for i, p in TP_LIST_RE.findall(text)}
        if listed:
            return ("tpmove", listed)
        if m.group(3):
            price = D(m.group(3))
            return ("tpmove", {int(m.group(2)): price} if m.group(2) else price)
        return None
    m = SL_MOVE_RE.search(text)
    if m:
        return ("slmove", D(m.group(1)))
    return None


# ------------------------------------------------------------------ тексты постов

def format_open(direction: str, entry) -> str:
    """Пост сразу при входе, пока автор не прислал уровни (через минуту допишем их в этот же пост)."""
    side = "SHORT ⬇️" if direction == "SELL" else "LONG ⬆️"
    return "\n".join([
        f"#GOLD {side}",
        "",
        f"открываем {ORDERS} равных ордера по текущей цене, дабы иметь возможность "
        "фиксировать по одному ордеру на каждом тейк-профите",
        "",
        f"◻️Вход {fmt_price(entry)}" if entry is not None else "◻️Вход по рынку",
        "",
        "⏳ стоп-лосс и тейк-профиты — через минуту, допишем в этот пост",
    ])


def result_r(direction: str, entry: Decimal, sl0: Decimal, price: Decimal, left: int, n: int) -> Decimal:
    """R за оставшиеся left ордеров из n, закрытых по цене price (риск всей позиции — 1R)."""
    sign = 1 if direction == "BUY" else -1
    return round2(sign * (price - entry) / abs(entry - sl0) * left / n)


def format_be_closed(r: Decimal) -> str:
    if r > 0:
        return f"🤝 оставшиеся ордера закрыты в безубыток. итог позиции {fmt_r(r)}"
    return "🤝 позиция закрыта в безубыток. 0R"


def format_close(price, r) -> str:
    if price is None:
        return "закрываем оставшиеся ордера по текущей цене"
    return f"закрываем оставшиеся ордера по текущей цене {fmt_price(price)}, {fmt_r(r)}"


def format_stop(r: Decimal, moved: bool) -> str:
    if r == 0:
        return "🚨 сработал стоп-лосс в безубыток. 0R"
    if r > 0 and moved:
        return f"🚨 сработал перенесённый стоп-лосс. {fmt_r(r)}"
    return f"🚨 сработал стоп-лосс. {fmt_r(r)}"


def format_sl_move(price: Decimal) -> str:
    return f"переносим стоп-лосс на {fmt_price(price)}"
