"""Торговые триггеры: 4 набора из 6 условий каждый.

Наборы:
  1. LONG REVERSAL    — разворот после сильного падения (поиск дна)
  2. LONG BOTTOM       — формирование локального дна
  3. LONG MOMENTUM     — начало восходящего импульса
  4. LONG CONTINUATION — продолжение восходящего движения после коррекции

Каждый набор — 6 индикаторных условий. Триггер считается сработавшим,
когда выполнено минимум config.MIN_TRIGGER_SIGNALS условий из 6.

compute_triggers(rows) -> dict {имя триггера: (счётчик, [(условие, bool), ...])}
для сработавших триггеров; пустой dict, если ничего не сработало.
"""
from __future__ import annotations

import config
from metrics import ema_series, rsi_series, obv_series, vwap

TRIGGER_ORDER = ("LONG REVERSAL", "LONG BOTTOM", "LONG MOMENTUM", "LONG CONTINUATION")

TRIGGER_TITLES = {
    "LONG REVERSAL": "Разворот после падения",
    "LONG BOTTOM": "Формирование локального дна",
    "LONG MOMENTUM": "Начало восходящего импульса",
    "LONG CONTINUATION": "Продолжение после коррекции",
}


# ----------------------------------------------------------------------
# Ряды индикаторов (полные, для поиска событий в последних свечах)
# ----------------------------------------------------------------------
def _bb_series(closes, period=20, mult=2.0):
    """Полный ряд полос Боллинджера: [(upper, lower) или None] по закрытиям."""
    n = len(closes)
    out = [None] * n
    for i in range(period - 1, n):
        w = closes[i - period + 1: i + 1]
        mid = sum(w) / period
        var = sum((v - mid) ** 2 for v in w) / period
        sd = var ** 0.5
        out[i] = (mid + mult * sd, mid - mult * sd)
    return out


def _cci_series(highs, lows, closes, period=20):
    """Полный ряд CCI по типичной цене (leading None)."""
    n = len(closes)
    out = [None] * n
    if n < period:
        return out
    tps = [(highs[i] + lows[i] + closes[i]) / 3.0 for i in range(n)]
    for i in range(period - 1, n):
        tail = tps[i - period + 1: i + 1]
        mean = sum(tail) / period
        md = sum(abs(t - mean) for t in tail) / period
        if md > 0:
            out[i] = (tps[i] - mean) / (0.015 * md)
    return out


def _atr_series(highs, lows, closes, period=14):
    """Полный ряд ATR (leading None)."""
    n = len(closes)
    if n < period + 1:
        return [None] * n
    trs = []
    for i in range(1, n):
        trs.append(max(highs[i] - lows[i],
                       abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
    out = [None] * n
    a = sum(trs[:period]) / period
    out[period] = a
    for j, tr in enumerate(trs[period:], start=period + 1):
        a = (a * (period - 1) + tr) / period
        out[j] = a
    return out


def _macd_series(closes, fast=12, slow=26, signal_period=9):
    """(macd_line, signal_line, histogram) — полные ряды (None в начале)."""
    n = len(closes)
    fast_s = ema_series(closes, fast)
    slow_s = ema_series(closes, slow)
    line = [None] * n
    sig = [None] * n
    hist = [None] * n
    if fast_s is None or slow_s is None:
        return line, sig, hist
    idx = [i for i, (f, s) in enumerate(zip(fast_s, slow_s))
           if f is not None and s is not None]
    compact = [fast_s[i] - slow_s[i] for i in idx]
    for k, i in enumerate(idx):
        line[i] = compact[k]
    sig_s = ema_series(compact, signal_period)
    if sig_s is not None:
        for k, i in enumerate(idx):
            sig[i] = sig_s[k]
            if sig_s[k] is not None:
                hist[i] = compact[k] - sig_s[k]
    return line, sig, hist


def _stoch_rsi_series(closes, rsi_period=14, stoch_period=14, k_period=3, d_period=3):
    """Полный ряд StochRSI %K и %D (leading None), выровненный с closes."""
    n = len(closes)
    rsi_full = rsi_series(closes, rsi_period)
    vals = [(i, v) for i, v in enumerate(rsi_full) if v is not None]
    k = [None] * n
    d = [None] * n
    if len(vals) < stoch_period + k_period:
        return k, d
    stoch = []
    stoch_idx = []
    for j in range(stoch_period - 1, len(vals)):
        w = [v for _, v in vals[j - stoch_period + 1: j + 1]]
        lo, hi = min(w), max(w)
        stoch.append((vals[j][1] - lo) / (hi - lo) * 100.0 if hi > lo else 50.0)
        stoch_idx.append(vals[j][0])
    k_s = ema_series(stoch, k_period)
    d_s = ema_series(stoch, d_period)
    if k_s is None:
        return k, d
    for j, v in enumerate(k_s):
        k[stoch_idx[j]] = v
    for j, v in enumerate(d_s):
        d[stoch_idx[j]] = v
    return k, d


# ----------------------------------------------------------------------
# Вспомогательные проверки
# ----------------------------------------------------------------------
def _bull_divergence(prices, indicator, lookback=40):
    """Бычья дивергенция: цена обновила минимум ниже, индикатор — нет.

    Окно lookback делится на две половины; минимум цены во второй половине
    ниже, чем в первой, но значение индикатора в этой точке выше.
    """
    n = len(prices)
    w = min(lookback, n)
    if w < 6:
        return False
    seg = prices[-w:]
    ind = indicator[-w:]
    if any(v is None for v in ind):
        return False
    half = w // 2
    early = seg[:half]
    late = seg[half:]
    price_low_early = min(early)
    price_low_late = min(late)
    if price_low_late >= price_low_early:
        return False
    ind_at_early = ind[early.index(price_low_early)]
    ind_at_late = ind[late.index(price_low_late)]
    return ind_at_late is not None and ind_at_late > ind_at_early


def _crossed_up(series, level, lookback=3):
    """Значение пересекло уровень снизу вверх за последние lookback свечей."""
    tail = [v for v in series[-(lookback + 1):] if v is not None]
    for prev, cur in zip(tail, tail[1:]):
        if prev <= level < cur:
            return True
    return False


def _turning_up(series, lookback=3):
    """Ряд разворачивается вверх: последние значения не убывают, конец выше начала."""
    tail = [v for v in series[-lookback:] if v is not None]
    return len(tail) >= 2 and all(b >= a for a, b in zip(tail, tail[1:])) \
        and tail[-1] > tail[0]


def _min_of(series, count):
    tail = [v for v in series[-count:] if v is not None]
    return min(tail) if tail else None


# ----------------------------------------------------------------------
# Наборы триггеров
# ----------------------------------------------------------------------
def _long_reversal(closes, highs, lows, volumes):
    """Набор 1: разворот после сильного падения. 6 условий."""
    rsi_full = rsi_series(closes)
    stoch_k, _ = _stoch_rsi_series(closes)
    _macd, _sig, hist = _macd_series(closes)
    cci_full = _cci_series(highs, lows, closes)
    bb = _bb_series(closes)

    conds = []

    # 1. RSI ниже 25–30
    conds.append(("RSI < 30", rsi_full[-1] is not None and rsi_full[-1] <= 30))

    # 2. Stoch RSI ниже 10, затем пересечение вверх
    k_tail = [v for v in stoch_k[-4:] if v is not None]
    stoch_cross = len(k_tail) >= 2 and k_tail[-1] > k_tail[-2] and min(k_tail[:-1]) <= 10
    conds.append(("Stoch RSI из <10 вверх", stoch_cross))

    # 3. MACD: бычье пересечение или сокращение отрицательной гистограммы
    h = [v for v in hist[-2:] if v is not None]
    macd_bull = len(h) == 2 and ((h[0] < 0 < h[1]) or (h[1] < 0 and h[1] > h[0]))
    conds.append(("MACD бычье пересечение", macd_bull))

    # 4. CCI ниже -100 и возвращается выше -100
    c_tail = [v for v in cci_full[-4:] if v is not None]
    cci_ret = len(c_tail) >= 2 and min(c_tail[:-1]) < -100 <= c_tail[-1]
    conds.append(("CCI возврат выше -100", cci_ret))

    # 5. Цена вышла за нижнюю полосу BB и вернулась внутрь
    bb_ret = False
    if len(bb) >= 2 and bb[-1] is not None and bb[-2] is not None:
        bb_ret = closes[-2] < bb[-2][1] and closes[-1] > bb[-1][1]
    conds.append(("BB выход и возврат", bb_ret))

    # 6. Объём покупок растёт относительно предыдущих свечей
    vol_rising = (len(volumes) >= 6
                  and volumes[-1] > sum(volumes[-6:-1]) / 5.0 * 1.2)
    conds.append(("Рост объёма", vol_rising))

    return conds


def _long_bottom(closes, highs, lows, volumes):
    """Набор 2: формирование локального дна. 6 условий."""
    rsi_full = rsi_series(closes)
    _macd, _sig, hist = _macd_series(closes)
    conds = []

    # 1. RSI: бычья дивергенция
    rsi_vals = [v for v in rsi_full if v is not None]
    conds.append(("RSI бычья дивергенция",
                  len(rsi_vals) >= 10 and _bull_divergence(closes, rsi_vals)))

    # 2. MACD: бычья дивергенция
    macd_vals = [v for v in _macd if v is not None]
    conds.append(("MACD бычья дивергенция",
                  len(macd_vals) >= 10 and _bull_divergence(closes, macd_vals)))

    # 3. OBV растёт при обновлении цены локального минимума
    rows_like = [(0, 0, highs[i], lows[i], closes[i], volumes[i], 0, 0)
                 for i in range(len(closes))]
    obv_full = obv_series(rows_like)
    obv_ok = (len(obv_full) >= 2 and obv_full[-1] > obv_full[-2]
              and len(closes) >= 20 and closes[-1] <= min(closes[-20:]))
    conds.append(("OBV растёт на минимуме", obv_ok))

    # 4. Stoch RSI: пересечение вверх из зоны ниже 20
    stoch_k, _ = _stoch_rsi_series(closes)
    k_tail = [v for v in stoch_k[-4:] if v is not None]
    stoch_cross = len(k_tail) >= 2 and k_tail[-1] > k_tail[-2] and min(k_tail[:-1]) < 20
    conds.append(("Stoch RSI из <20 вверх", stoch_cross))

    # 5. Повышенный объём на зелёной свече после падения
    green = len(closes) >= 2 and closes[-1] > closes[-2]
    vol_high = (len(volumes) >= 21
                and volumes[-1] > sum(volumes[-21:-1]) / 20.0 * 1.5)
    conds.append(("Объём на зелёной свече", green and vol_high))

    # 6. ATR снижается после резкого импульса вниз
    atr_full = _atr_series(highs, lows, closes)
    a_tail = [v for v in atr_full[-4:] if v is not None]
    atr_falling = len(a_tail) >= 2 and a_tail[-1] < a_tail[0]
    sharp_down = len(closes) >= 6 and closes[-1] < min(closes[-6:-1])
    conds.append(("ATR снижается", atr_falling and sharp_down))

    return conds


def _long_momentum(closes, highs, lows, volumes):
    """Набор 3: начало восходящего импульса. 6 условий."""
    e9 = ema_series(closes, 9)
    e20 = ema_series(closes, 20)
    rsi_full = rsi_series(closes)
    _macd, _sig, hist = _macd_series(closes)

    conds = []

    # 1. EMA 9 пересекает EMA 20 вверх
    cross = False
    if e9 and e20:
        tail = [(a, b) for a, b in zip(e9[-4:], e20[-4:]) if a is not None and b is not None]
        cross = len(tail) >= 2 and tail[0][0] <= tail[0][1] and tail[-1][0] > tail[-1][1]
    conds.append(("EMA9 > EMA20 (пересечение)", cross))

    # 2. Цена закрепляется выше EMA 20
    conds.append(("Цена выше EMA 20",
                  e20[-1] is not None and closes[-1] > e20[-1]))

    # 3. MACD: бычье пересечение MACD и Signal
    h = [v for v in hist[-2:] if v is not None]
    macd_cross = len(h) == 2 and h[0] <= 0 < h[1]
    conds.append(("MACD бычье пересечение", macd_cross))

    # 4. RSI пересёк 50 вверх
    conds.append(("RSI > 50 (пересечение)", _crossed_up(rsi_full, 50)))

    # 5. Цена выше VWAP
    rows_like = [(0, 0, highs[i], lows[i], closes[i], volumes[i], 0, 0)
                 for i in range(len(closes))]
    vwap_val = vwap(rows_like)
    conds.append(("Цена выше VWAP", vwap_val is not None and closes[-1] > vwap_val))

    # 6. Объём растёт на восходящих свечах
    vol_ok = (len(volumes) >= 6
              and volumes[-1] > sum(volumes[-6:-1]) / 5.0
              and closes[-1] > closes[-2])
    conds.append(("Объём на росте", vol_ok))

    return conds


def _long_continuation(closes, highs, lows, volumes):
    """Набор 4: продолжение восходящего после коррекции.

    Возвращает (conds, blocked): blocked=True, если цена слишком далеко
    ушла от EMA 20 (в ATR) — триггер не должен сработать.
    """
    e20 = ema_series(closes, 20)
    e50 = ema_series(closes, 50)
    rsi_full = rsi_series(closes)
    stoch_k, _ = _stoch_rsi_series(closes)
    _macd, _sig, hist = _macd_series(closes)
    atr_full = _atr_series(highs, lows, closes)

    conds = []

    # 1. EMA 20 выше EMA 50
    conds.append(("EMA20 > EMA50",
                  e20[-1] is not None and e50[-1] is not None and e20[-1] > e50[-1]))

    # 2. RSI снижался к 40–50 и разворачивается вверх
    r_min = _min_of(rsi_full, 5)
    rsi_turn = r_min is not None and r_min <= 55 and _turning_up(rsi_full)
    conds.append(("RSI откат и разворот", rsi_turn))

    # 3. Stoch RSI: пересечение вверх из зоны ниже 20
    k_tail = [v for v in stoch_k[-4:] if v is not None]
    stoch_cross = len(k_tail) >= 2 and k_tail[-1] > k_tail[-2] and min(k_tail[:-1]) < 20
    conds.append(("Stoch RSI из <20 вверх", stoch_cross))

    # 4. Цена удерживается выше VWAP
    rows_like = [(0, 0, highs[i], lows[i], closes[i], volumes[i], 0, 0)
                 for i in range(len(closes))]
    vwap_val = vwap(rows_like)
    conds.append(("Цена выше VWAP", vwap_val is not None and closes[-1] > vwap_val))

    # 5. MACD: положительная гистограмма или разворот вверх
    h = [v for v in hist[-2:] if v is not None]
    macd_ok = len(h) == 2 and (h[1] > 0 or h[1] > h[0])
    conds.append(("MACD вверх", macd_ok))

    # 6. Объём растёт на импульсе восстановления
    vol_ok = (len(volumes) >= 6
              and volumes[-1] > sum(volumes[-6:-1]) / 5.0 * 1.2)
    conds.append(("Объём на импульсе", vol_ok))

    # Ограничение: не покупать, если цена слишком далеко ушла от EMA 20 (в ATR)
    blocked = False
    atr_val = atr_full[-1] if atr_full and atr_full[-1] else None
    if atr_val and atr_val > 0 and e20[-1] is not None:
        dist = abs(closes[-1] - e20[-1]) / atr_val
        blocked = dist > config.MAX_EMA20_DISTANCE_ATR

    return conds, blocked


# ----------------------------------------------------------------------
# Публичный API
# ----------------------------------------------------------------------
def compute_triggers(rows):
    """Возвращает dict {имя триггера: (счётчик, [(условие, bool), ...])}
    для сработавших триггеров (>= config.MIN_TRIGGER_SIGNALS условий)."""
    if not rows or len(rows) < 35:
        return {}
    closes = [r[4] for r in rows]
    highs = [r[2] for r in rows]
    lows = [r[3] for r in rows]
    volumes = [r[5] for r in rows]

    sets = {
        "LONG REVERSAL": _long_reversal(closes, highs, lows, volumes),
        "LONG BOTTOM": _long_bottom(closes, highs, lows, volumes),
        "LONG MOMENTUM": _long_momentum(closes, highs, lows, volumes),
    }
    cont, cont_blocked = _long_continuation(closes, highs, lows, volumes)
    sets["LONG CONTINUATION"] = cont

    fired = {}
    min_signals = getattr(config, "MIN_TRIGGER_SIGNALS", 4)
    for name in TRIGGER_ORDER:
        if name == "LONG CONTINUATION" and cont_blocked:
            continue
        conds = sets[name]
        count = sum(1 for _, ok in conds if ok)
        if count >= min_signals:
            fired[name] = (count, conds)
    return fired


def trigger_label(fired) -> str | None:
    """Текст для подписи на графике: имена сработавших триггеров + счётчик."""
    if not fired:
        return None
    parts = []
    for name in TRIGGER_ORDER:
        if name in fired:
            count = fired[name][0]
            parts.append(f"{name} {count}/6")
    return "  ·  ".join(parts)