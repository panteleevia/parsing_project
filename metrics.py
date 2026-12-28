"""Торговые метрики для плиток дашборда.

Все функции чистые: принимают список свечей вида
(open_time, open, high, low, close, volume, quote_volume, trades)
и возвращают последние значения индикаторов. Считаются в callback'е
раз в секунду; данных мало (<= MAX_UI_POINTS свечей на пару), поэтому
чистого Python хватает.

compute_tiles(rows) -> список из ровно 28 плиток (label, value, color, caption),
caption = (текст, цвет) или None,
порядок плиток = порядок отрисовки в сетке 4 колонки x 7 рядов:
ряды 1–5 — 20 числовых метрик, ряды 6–7 — 8 текстовых статусов
(Структура EMA, Структура SMA, Сигнал MACD, Состояние BB,
Сила тренда, Volume Ratio, Зона RSI, Статус OBV — по 4 в ряд).
"""
from __future__ import annotations

# --- Цвета ---
UP = "#26a69a"
DOWN = "#ef5350"
ORANGE = "#ffa726"
GRAY = "#787b86"
NEUTRAL = None  # белый текст по умолчанию

# Зоны RSI: (верхняя граница, подпись, цвет). Подпись показывается под
# значением плитки RSI и зависит от того, в какой зоне сейчас RSI.
RSI_ZONES = (
    (20, "Экстремальная перепроданность", UP),
    (30, "Перепроданность", UP),
    (40, "Слабость рынка", ORANGE),
    (50, "Нейтрально / слабость", GRAY),
    (60, "Бычий импульс", UP),
    (70, "Сильный бычий импульс", UP),
    (80, "Перекупленность", ORANGE),
)


def rsi_zone_caption(v):
    """Подпись (текст, цвет) под значением плитки RSI (14) — по RSI_ZONES."""
    if v is None:
        return None
    for limit, text, color in RSI_ZONES:
        if v < limit:
            return text, color
    return "Экстремальная перекупленность", DOWN


# ----------------------------------------------------------------------
# Базовые индикаторы
# ----------------------------------------------------------------------
def sma(values, period):
    """SMA за последние period значений."""
    if period <= 0 or len(values) < period:
        return None
    return sum(values[-period:]) / period


def ema_series(values, period):
    """Полный ряд EMA (leading None, пока не накопилось period значений)."""
    if period <= 0 or len(values) < period:
        return None
    k = 2.0 / (period + 1)
    out = [None] * (period - 1)
    e = sum(values[:period]) / period  # затравка — SMA первых period
    out.append(e)
    for v in values[period:]:
        e = v * k + e * (1.0 - k)
        out.append(e)
    return out


def ema(values, period):
    """Последнее значение EMA."""
    s = ema_series(values, period)
    return s[-1] if s else None


def rsi_series(closes, period=14):
    """Полный ряд RSI Уайлдера (leading None, пока не накопилось period+1 значение)."""
    n = len(closes)
    if n < period + 1:
        return [None] * n
    out = [None] * n

    def _rsi(avg_gain, avg_loss):
        if avg_loss <= 0:
            return 100.0
        return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)

    gain = loss = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gain += max(d, 0.0)
        loss -= min(d, 0.0)
    avg_gain, avg_loss = gain / period, loss / period
    out[period] = _rsi(avg_gain, avg_loss)
    for i in range(period + 1, n):
        d = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(d, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-d, 0.0)) / period
        out[i] = _rsi(avg_gain, avg_loss)
    return out


def rsi(closes, period=14):
    """RSI Уайлдера по закрытиям (последнее значение)."""
    s = rsi_series(closes, period)
    return s[-1] if s and s[-1] is not None else None


def stoch_rsi_k(closes, rsi_period=14, stoch_period=14, k_period=3, d_period=3):
    """Stochastic RSI (14,14,3,3): последнее значение %K.

    %K = SMA(k_period) от сырого StochRSI, где сырой StochRSI =
    (RSI - min) / (max - min) * 100 за окно stoch_period по RSI.
    """
    vals = [v for v in rsi_series(closes, rsi_period) if v is not None]
    if len(vals) < stoch_period + k_period:
        return None
    stoch = []
    for i in range(stoch_period - 1, len(vals)):
        w = vals[i - stoch_period + 1: i + 1]
        lo, hi = min(w), max(w)
        stoch.append((vals[i] - lo) / (hi - lo) * 100.0 if hi > lo else 50.0)
    return sma(stoch, k_period)


def adx(highs, lows, closes, period=14):
    """ADX Уайлдера (направление и сила тренда, 0..100)."""
    n = len(closes)
    if n < 2 * period + 1:
        return None
    trs, pdms, ndms = [], [], []
    for i in range(1, n):
        trs.append(max(highs[i] - lows[i],
                       abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
        up = highs[i] - highs[i - 1]
        dn = lows[i - 1] - lows[i]
        pdms.append(up if (up > 0 and up > dn) else 0.0)
        ndms.append(dn if (dn > 0 and dn > up) else 0.0)

    atr_s = sum(trs[:period]) / period
    pdm_s = sum(pdms[:period]) / period
    ndm_s = sum(ndms[:period]) / period

    def _dx():
        if atr_s <= 0:
            return 0.0
        pdi = 100.0 * pdm_s / atr_s
        ndi = 100.0 * ndm_s / atr_s
        if pdi + ndi <= 0:
            return 0.0
        return 100.0 * abs(pdi - ndi) / (pdi + ndi)

    dxs = [_dx()]
    for i in range(period, len(trs)):
        atr_s = (atr_s * (period - 1) + trs[i]) / period
        pdm_s = (pdm_s * (period - 1) + pdms[i]) / period
        ndm_s = (ndm_s * (period - 1) + ndms[i]) / period
        dxs.append(_dx())

    a = sum(dxs[:period]) / period
    for x in dxs[period:]:
        a = (a * (period - 1) + x) / period
    return a


def cci(highs, lows, closes, period=20):
    """CCI (Commodity Channel Index) по типичной цене."""
    if len(closes) < period:
        return None
    tps = [(highs[i] + lows[i] + closes[i]) / 3.0 for i in range(len(closes))]
    tail = tps[-period:]
    mean = sum(tail) / period
    md = sum(abs(t - mean) for t in tail) / period
    if md == 0:
        return None
    return (tps[-1] - mean) / (0.015 * md)


def williams_r(highs, lows, closes, period=14):
    """Williams %R: диапазон от -100 (закрытие на максимуме) до 0 (на минимуме)."""
    if len(closes) < period:
        return None
    hh = max(highs[-period:])
    ll = min(lows[-period:])
    if hh == ll:
        return None
    return (ll - closes[-1]) / (hh - ll) * 100.0


def obv(rows):
    """On-Balance Volume: накопленный объём со знаком направления закрытия."""
    if not rows:
        return None
    total = 0.0
    prev_close = rows[0][4]
    for r in rows[1:]:
        c = r[4]
        if c > prev_close:
            total += r[5]
        elif c < prev_close:
            total -= r[5]
        prev_close = c
    return total


def volume_profile_poc(rows, bins=24):
    """Volume Profile (Visible Range): цена POC — центр ценового бина
    с максимальным объёмом по всему видимому окну."""
    if len(rows) < 2:
        return None
    lo = min(r[3] for r in rows)
    hi = max(r[2] for r in rows)
    if hi <= lo:
        return rows[-1][4]
    step = (hi - lo) / bins
    vols = [0.0] * bins
    for r in rows:
        idx = min(int((r[4] - lo) / step), bins - 1)
        vols[idx] += r[5]
    best = max(range(bins), key=lambda i: vols[i])
    return lo + (best + 0.5) * step


def macd_values(closes, fast=12, slow=26, signal_period=9):
    """(macd, signal, histogram) — последние значения."""
    fast_s = ema_series(closes, fast)
    slow_s = ema_series(closes, slow)
    if fast_s is None or slow_s is None:
        return None, None, None
    line = [f - s for f, s in zip(fast_s, slow_s) if f is not None and s is not None]
    if not line:
        return None, None, None
    sig_s = ema_series(line, signal_period)
    signal = sig_s[-1] if sig_s else None
    hist = line[-1] - signal if signal is not None else None
    return line[-1], signal, hist


def atr(highs, lows, closes, period=14):
    """ATR Уайлдера (в единицах цены)."""
    if len(closes) < period + 1:
        return None
    trs = []
    for i in range(1, len(closes)):
        tr = max(highs[i] - lows[i],
                  abs(highs[i] - closes[i - 1]),
                  abs(lows[i] - closes[i - 1]))
        trs.append(tr)
    a = sum(trs[:period]) / period
    for tr in trs[period:]:
        a = (a * (period - 1) + tr) / period
    return a


def bollinger(closes, period=20, mult=2.0):
    """(upper, lower, width_pct) bands по последним period закрытиям."""
    if len(closes) < period:
        return None, None, None
    w = closes[-period:]
    mid = sum(w) / period
    var = sum((v - mid) ** 2 for v in w) / period
    sd = var ** 0.5
    upper = mid + mult * sd
    lower = mid - mult * sd
    width = (upper - lower) / mid * 100.0 if mid else None
    return upper, lower, width


def vwap(rows):
    """VWAP по всему окну: sum(typical_price * volume) / sum(volume)."""
    num = den = 0.0
    for r in rows:
        if len(r) < 6:
            continue
        tp = (r[2] + r[3] + r[4]) / 3.0
        num += tp * r[5]
        den += r[5]
    return num / den if den > 0 else None


# ----------------------------------------------------------------------
# Форматирование
# ----------------------------------------------------------------------
def fmt_price(v):
    """Цена с адаптивной точностью: крупные — 1 знак, мелкие — 6."""
    if v is None:
        return "—"
    a = abs(v)
    if a >= 1000:
        return f"{v:,.1f}"
    if a >= 1:
        return f"{v:,.4f}"
    return f"{v:.6f}"


def fmt_pct(v, signed=True):
    if v is None:
        return "—"
    return f"{v:+.2f}%" if signed else f"{v:.2f}%"


def fmt_num(v, nd=4):
    return "—" if v is None else f"{v:,.{nd}f}"


def fmt_vol(v):
    """Компактный объём: 1.23M / 456.7K."""
    if v is None:
        return "—"
    a = abs(v)
    if a >= 1e9:
        return f"{v / 1e9:,.2f}B"
    if a >= 1e6:
        return f"{v / 1e6:,.2f}M"
    if a >= 1e3:
        return f"{v / 1e3:,.1f}K"
    return f"{v:,.0f}"


def _dir_color(v):
    """Зелёный/красный по знаку изменения."""
    if v is None:
        return NEUTRAL
    return UP if v > 0 else (DOWN if v < 0 else NEUTRAL)


def _ma_color(v, last):
    """Цена выше скользящей — зелёная, ниже — красная."""
    if v is None or last is None:
        return NEUTRAL
    if last > v:
        return UP
    if last < v:
        return DOWN
    return NEUTRAL


def _stoch_color(v):
    """Stoch RSI: >=80 перекупленность (красный), <=20 перепроданность (зелёный)."""
    if v is None:
        return NEUTRAL
    if v >= 80:
        return DOWN
    if v <= 20:
        return UP
    return NEUTRAL


def _rsi_color(v):
    """Перепроданность — зелёный, перекупленность — красный."""
    if v is None:
        return NEUTRAL
    if v >= 70:
        return DOWN
    if v <= 30:
        return UP
    return NEUTRAL


# ----------------------------------------------------------------------
# Текстовые статусы плиток: условия -> (текст, цвет)
# ----------------------------------------------------------------------
def ema_alignment_status(e9, e20, e50, e100, e200):
    """Выравнивание EMA: краткосрочный -> долгосрочный, полный приоритет."""
    if any(v is None for v in (e9, e20, e50, e100, e200)):
        return "—"
    if e9 > e20 > e50 > e100 > e200:
        return "Сильное бычье расположение"
    if e9 < e20 < e50 < e100 < e200:
        return "Сильное медвежье расположение"
    if e9 > e20:
        return "Бычий краткосрочный импульс"
    if e9 < e20:
        return "Медвежий краткосрочный импульс"
    if e20 > e50:
        return "Бычий среднесрочный тренд"
    if e20 < e50:
        return "Медвежий среднесрочный тренд"
    if e50 > e100:
        return "Устойчивость роста"
    if e50 < e100:
        return "Давление снижения"
    if e100 > e200:
        return "Долгосрочная сила"
    if e100 < e200:
        return "Долгосрочная слабость"
    return "Нейтральное выравнивание"


def sma_structure_status(price, s50, s200):
    """(значение, подпись): цена против SMA 200 и SMA 50 против SMA 200."""
    if price is None or s50 is None or s200 is None:
        return None
    value = ("Долгосрочная структура положительная" if price > s200
             else "Долгосрочная структура отрицательная")
    if s50 > s200:
        caption = "Бычья структура"
    elif s50 < s200:
        caption = "Медвежья структура"
    else:
        caption = "—"
    return value, caption


def macd_status(closes):
    """(статус, цвет): MACD против Signal и нуля; пересёк за последнюю свечу."""
    fast_s = ema_series(closes, 12)
    slow_s = ema_series(closes, 26)
    if fast_s is None or slow_s is None:
        return None  # слишком короткая история (< 26 значений)
    line = [f - s for f, s in zip(fast_s, slow_s)
            if f is not None and s is not None]
    if len(line) < 2:
        return None
    sig = ema_series(line, 9)
    if sig is None:
        return None  # слишком короткая история (< 35 значений)
    hist = [m - s for m, s in zip(line, sig) if s is not None]
    if len(hist) < 2:
        return None
    m, s = line[-1], sig[-1]
    # Пересечение приоритетнее «положения» (происходит на текущей свече)
    if hist[-2] < 0 < hist[-1]:
        return "Бычий разворот импульса", UP
    if hist[-2] > 0 > hist[-1]:
        return "Медвежий разворот импульса", DOWN
    if m > s and m > 0:
        return "Сильный бычий импульс", UP
    if m > s and m < 0:
        return "Восстановление", UP
    if m < s and m > 0:
        return "Ослабление роста", ORANGE
    if m < s and m < 0:
        return "Медвежий импульс", DOWN
    return "Нейтрально", GRAY


def bb_status(price, upper, lower, middle):
    """(статус, цвет): положение цены относительно полос Боллинджера."""
    if price is None or upper is None or lower is None or middle is None:
        return None
    if price < lower:
        return "Экстремальное отклонение вниз", UP
    if price > upper:
        return "Экстремальное отклонение вверх", DOWN
    if price > middle:
        return "Положительная динамика", UP
    return "Нижняя зона", ORANGE


def adx_status(v):
    """(статус, цвет): сила тренда по порогам ADX."""
    if v is None:
        return None
    if v < 15:
        return "Отсутствие выраженного тренда", GRAY
    if v < 20:
        return "Слабый тренд", ORANGE
    if v < 25:
        return "Формирование тренда", ORANGE
    if v < 40:
        return "Сильный тренд", UP
    if v <= 60:
        return "Очень сильный тренд", UP
    return "Экстремально сильный тренд", DOWN


def obv_series(rows):
    """Ряд On-Balance Volume (первый элемент — 0)."""
    if not rows:
        return []
    out = [0.0]
    total = 0.0
    prev_close = rows[0][4]
    for r in rows[1:]:
        c = r[4]
        if c > prev_close:
            total += r[5]
        elif c < prev_close:
            total -= r[5]
        prev_close = c
        out.append(total)
    return out


def obv_status(vals):
    """(статус, цвет): OBV относительно его EMA 20 и направление.

    «Около EMA 20» — отклонение в пределах 1% от |EMA 20|.
    """
    if len(vals) < 2:
        return None
    ema_v = ema(vals, 20)
    if ema_v is None:
        return None
    v = vals[-1]
    band = abs(ema_v) * 0.01
    if abs(v - ema_v) <= band:
        return "Нейтрально", GRAY
    if v > ema_v:
        if vals[-1] > vals[-2]:
            return "Сильное накопление", UP
        return "Покупательское преимущество", UP
    if vals[-1] < vals[-2]:
        return "Сильное распределение", DOWN
    return "Преобладание продаж", DOWN


def volume_ratio_status(ratio):
    """(статус, цвет): текущий объём к SMA 20 объёма."""
    if ratio is None:
        return None
    if ratio < 0.5:
        return "Очень низкий объём", GRAY
    if ratio < 0.8:
        return "Низкий объём", ORANGE
    if ratio < 1.2:
        return "Обычный объём", GRAY
    if ratio < 1.5:
        return "Повышенный объём", UP
    if ratio <= 2.0:
        return "Высокий объём", UP
    return "Экстремальный объём", ORANGE


# ----------------------------------------------------------------------
# 28 плиток для одной пары
# ----------------------------------------------------------------------
def compute_tiles(rows):
    """Возвращает список из 28 плиток (label, value, color, caption),
    caption = (текст, цвет) или None."""
    closes = [r[4] for r in rows]
    highs = [r[2] for r in rows]
    lows = [r[3] for r in rows]
    last = closes[-1] if closes else None

    rsi_val = rsi(closes) if len(closes) >= 15 else None
    macd_v, _macd_sig, _macd_hist = macd_values(closes)
    bb_up, bb_lo, _bb_w = bollinger(closes)
    atr_val = atr(highs, lows, closes)
    adx_val = adx(highs, lows, closes)
    cci_val = cci(highs, lows, closes)
    wr_val = williams_r(highs, lows, closes)
    ssi_k = stoch_rsi_k(closes)
    obv_val = obv(rows)
    vol_sma = sma([r[5] for r in rows], 20)
    poc = volume_profile_poc(rows)
    vwap_val = vwap(rows) if rows else None

    e9 = ema(closes, 9)
    e20 = ema(closes, 20)
    e50 = ema(closes, 50)
    e100 = ema(closes, 100)
    e200 = ema(closes, 200)
    s50 = sma(closes, 50)
    s100 = sma(closes, 100)
    s200 = sma(closes, 200)

    macd_st = macd_status(closes)
    bb_st = bb_status(last, bb_up, bb_lo, sma(closes, 20))
    adx_st = adx_status(adx_val)
    obv_st = obv_status(obv_series(rows))
    rsi_zone = rsi_zone_caption(rsi_val)
    vol_ratio = (rows[-1][5] / vol_sma) if (rows and vol_sma) else None
    vol_st = volume_ratio_status(vol_ratio)
    ema_align = ema_alignment_status(e9, e20, e50, e100, e200)
    sma_struct = sma_structure_status(last, s50, s200)

    return [
        # EMA (зелёная — цена выше скользящей, красная — ниже)
        ("EMA 9", fmt_price(e9), _ma_color(e9, last), None),
        ("EMA 20", fmt_price(e20), _ma_color(e20, last), None),
        ("EMA 50", fmt_price(e50), _ma_color(e50, last), None),
        ("EMA 100", fmt_price(e100), _ma_color(e100, last), None),
        ("EMA 200", fmt_price(e200), _ma_color(e200, last), None),
        # SMA + VWAP + RSI
        ("SMA 50", fmt_price(s50), _ma_color(s50, last), None),
        ("SMA 100", fmt_price(s100), _ma_color(s100, last), None),
        ("SMA 200", fmt_price(s200), _ma_color(s200, last), None),
        ("VWAP", fmt_price(vwap_val), NEUTRAL, None),
        ("RSI (14)", fmt_num(rsi_val, 1) if rsi_val is not None else "—",
         _rsi_color(rsi_val), None),
        # MACD + Stoch RSI + BB + ATR + ADX
        ("MACD (12,26,9)", fmt_price(macd_v), macd_st[1] if macd_st else NEUTRAL, None),
        ("Stoch RSI (14,14,3,3)", fmt_num(ssi_k, 1) if ssi_k is not None else "—", _stoch_color(ssi_k), None),
        ("BB (20,2)", fmt_price(bb_up), NEUTRAL, None),
        ("ATR (14)", fmt_price(atr_val), NEUTRAL, None),
        ("ADX (14)", fmt_num(adx_val, 1) if adx_val is not None else "—", NEUTRAL, None),
        # CCI + Williams %R + объёмные метрики
        ("CCI (20)", fmt_num(cci_val, 1) if cci_val is not None else "—", NEUTRAL, None),
        ("Williams %R (14)", fmt_num(wr_val, 1) if wr_val is not None else "—", NEUTRAL, None),
        ("OBV", fmt_vol(obv_val), NEUTRAL, None),
        ("Volume SMA (20)", fmt_vol(vol_sma), NEUTRAL, None),
        ("Volume Profile (VR)", fmt_price(poc), NEUTRAL, None),
        # ряды 6–7: текстовые статусы (по 4 в ряд)
        ("Структура EMA", ema_align, NEUTRAL, None),
        ("Структура SMA", sma_struct[0] if sma_struct else "—", NEUTRAL,
         (sma_struct[1], GRAY) if sma_struct else None),
        ("Сигнал MACD", macd_st[0] if macd_st else "—",
         macd_st[1] if macd_st else NEUTRAL, None),
        ("Состояние BB", bb_st[0] if bb_st else "—",
         bb_st[1] if bb_st else NEUTRAL, None),
        ("Сила тренда", adx_st[0] if adx_st else "—",
         adx_st[1] if adx_st else NEUTRAL, None),
        ("Volume Ratio", vol_st[0] if vol_st else "—",
         vol_st[1] if vol_st else NEUTRAL, None),
        ("Зона RSI", rsi_zone[0] if rsi_zone else "—",
         rsi_zone[1] if rsi_zone else NEUTRAL, None),
        ("Статус OBV", obv_st[0] if obv_st else "—",
         obv_st[1] if obv_st else NEUTRAL, None),
    ]
