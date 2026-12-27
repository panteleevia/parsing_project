"""Коллектор: определяет топ-N пар по объёму, льёт поток данных из Binance
в SQLite и в оперативный кэш для UI.

Потоки:
  1) asyncio-поток  — WebSocket-клиент (binance_ws.BinanceWebSocketClient)
  2) writer-поток   — пакетная запись буферов в SQLite
  3) главный поток  — UI (запускается в main.py)
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque

import requests

import config
from binance_ws import BinanceWebSocketClient

log = logging.getLogger("collector")


def _parse_depth_levels(raw):
    """[[price, qty], ...] -> [(price, qty)], только qty > 0."""
    out = []
    for e in raw or []:
        try:
            q = float(e[1])
            if q > 0:
                out.append((float(e[0]), q))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def fetch_pair_catalog() -> list[str]:
    """Все торгуемые пары Binance (квота = config.QUOTE_ASSET), отсортированные
    по 24h объёму (популярные — в начале списка).

    Используется как options для чек-листа выбора пар в UI. Если REST
    недоступен — возвращает резервный список из config.
    """
    quote = config.QUOTE_ASSET
    try:
        resp = requests.get(f"{config.REST_BASE_URL}/api/v3/exchangeInfo", timeout=20)
        resp.raise_for_status()
        symbols = [
            s.get("symbol", "")
            for s in resp.json().get("symbols", [])
            if s.get("status") == "TRADING" and s.get("quoteAsset") == quote
        ]

        # 24h объём — чтобы отсортировать чек-лист по популярности
        vols: dict[str, float] = {}
        try:
            tick = requests.get(f"{config.REST_BASE_URL}/api/v3/ticker/24hr", timeout=20)
            tick.raise_for_status()
            for t in tick.json():
                try:
                    vols[t.get("symbol", "")] = float(t.get("quoteVolume") or 0)
                except (TypeError, ValueError):
                    continue
        except Exception as exc:
            log.warning("Тикеры 24h недоступны (%s) — сортировка алфавитом", exc)

        symbols.sort(key=lambda s: (-vols.get(s, 0.0), s))
        if symbols:
            log.info("Каталог пар: %d шт. (%s), топ: %s",
                     len(symbols), quote, ", ".join(symbols[:5]))
            return symbols
    except Exception as exc:
        log.warning("Не удалось получить каталог пар с Binance: %s", exc)

    # резерв: ручной список из config
    fallback = [s.strip().upper() for s in (config.MANUAL_SYMBOLS or []) if s.strip()]
    if not fallback:
        fallback = list(config.FALLBACK_SYMBOLS)
    return fallback


def fetch_new_listings(limit: int = 30) -> list[str]:
    """Новые листинги Binance: пары, отсортированные по дате выхода на биржу
    (свежие — в начале списка).

    Используется как options отдельного выпадающего списка в UI. Источники
    данных (в порядке приоритета):
      1) публичный API веб-версии Binance — тот же источник, что и страница
         «Новые листинги» на сайте (поле listingTime);
      2) дата листинга фьючерса (onboardDate из fapi/v1/exchangeInfo) —
         резерв, если первый источник недоступен.

    Если оба источника недоступны — возвращает пустой список.
    """
    quote = config.QUOTE_ASSET
    if limit <= 0:
        return []

    # 1) публичный API веб-версии Binance
    try:
        resp = requests.get(
            "https://www.binance.com/bapi/composite/v1/public/marketing/symbol/list",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=20,
        )
        resp.raise_for_status()
        rows = []
        for it in resp.json().get("data") or []:
            sym = str(it.get("symbol") or "").upper()
            if not sym.endswith(quote):
                continue
            try:
                ts = int(it.get("listingTime") or 0)
            except (TypeError, ValueError):
                ts = 0
            rows.append((sym, ts))
        rows.sort(key=lambda r: (-r[1], r[0]))
        symbols = [s for s, _ in rows[:limit]]
        if symbols:
            log.info("Новые листинги (web): %d шт., свежайшие: %s",
                     len(symbols), ", ".join(symbols[:5]))
            return symbols
        log.warning("Вебапи Binance вернуло пустой список %s-пар", quote)
    except Exception as exc:
        log.warning("Не удалось получить новые листинги из веб-апи Binance: %s", exc)

    # 2) резерв: дата листинга фьючерса -> спот-пары с тем же базовым активом
    try:
        resp = requests.get(
            f"{config.FUTURES_REST_BASE_URL}/fapi/v1/exchangeInfo", timeout=20,
        )
        resp.raise_for_status()
        rows = []
        for s in resp.json().get("symbols", []):
            sym = str(s.get("symbol") or "").upper()
            base = sym.split("_")[0]  # отбрасываем суффикс даты поставки, если есть
            if not base.endswith(quote):
                continue
            try:
                ts = int(s.get("onboardDate") or 0)
            except (TypeError, ValueError):
                ts = 0
            rows.append((base, ts))
        rows.sort(key=lambda r: (-r[1], r[0]))
        symbols = list(dict.fromkeys(b for b, _ in rows[:limit]))
        if symbols:
            log.info("Новые листинги (фьючерсы, резерв): %d шт.", len(symbols))
        return symbols
    except Exception as exc:
        log.warning("Не удалось получить новые листинги из фьючерсов: %s", exc)
        return []


# ======================================================================
# Оперативный кэш для UI
# ======================================================================
class MarketStore:
    """Хранит последние свечи по каждой паре (deque с ограничением длины)."""

    def __init__(self, maxlen: int = 360):
        self._lock = threading.Lock()
        self._maxlen = maxlen
        self._klines: dict[str, deque] = {}
        self._books: dict[str, tuple[list, list]] = {}  # pair -> (bids, asks)

    def register(self, pair: str):
        with self._lock:
            if pair not in self._klines:
                self._klines[pair] = deque(maxlen=self._maxlen)

    def add_kline(self, pair: str, row):
        """row = (open_time, open, high, low, close).

        Поддерживает порядок: если прилетела свеча с тем же open_time,
        что и последняя — заменяем её (обновляющийся бар).старые — игнорируем.
        """
        with self._lock:
            dq = self._klines.get(pair)
            if dq is None:
                dq = deque(maxlen=self._maxlen)
                self._klines[pair] = dq
            if dq:
                last_time = dq[-1][0]
                if row[0] == last_time:
                    dq.pop()
                elif row[0] < last_time:
                    return  # данные из прошлого — не нужны
            dq.append(row)

    def snapshot(self, pair: str):
        """Копия актуальных данных по паре для отрисовки."""
        with self._lock:
            dq = self._klines.get(pair)
            return list(dq) if dq else []

    def set_book(self, pair: str, bids: list, asks: list):
        """Снимок топ-уровней стакана (замена целиком)."""
        with self._lock:
            self._books[pair] = (bids, asks)

    def book(self, pair: str):
        """(bids, asks) — список (price, qty), лучший уровень первый."""
        with self._lock:
            return self._books.get(pair, ([], []))


# ======================================================================
# Коллектор
# ======================================================================
class Collector:
    def __init__(self, db, store: MarketStore):
        self._db = db
        self._store = store

        self.symbols: list[str] = []
        self._symbols_lock = threading.Lock()

        self._stop = threading.Event()
        self._ws_client: BinanceWebSocketClient | None = None
        self._ws_thread: threading.Thread | None = None
        self._writer_thread: threading.Thread | None = None

        # буферы для пакетной записи в БД
        self._pending_klines: dict[str, tuple] = {}
        self._pending_lock = threading.Lock()
        self._trade_buffer: list[tuple] = []

        self._last_cleanup = time.time()

    # ------------------------------------------------------------------
    # Запуск / остановка
    # ------------------------------------------------------------------
    def start(self):
        self.symbols = self._resolve_top_symbols()
        for sym in self.symbols:
            self._store.register(sym)

        log.info("Топ-%d пар по объёму: %s", config.TOP_N, ", ".join(self.symbols))

        self._db.delete_old_data(
            trades_cutoff_ms=int(time.time() * 1000) - config.TRADES_RETENTION_HOURS * 3600 * 1000,
            klines_cutoff_ms=int(time.time() * 1000) - config.KLINES_RETENTION_DAYS * 86400 * 1000,
        )

        # стартовая история (сразу в БД и в кэш UI)
        try:
            self._seed_history()
        except Exception:
            log.exception("Не удалось подгрузить историю при старте (продолжаем)")

        self._writer_thread = threading.Thread(target=self._writer_loop, name="db-writer", daemon=True)
        self._writer_thread.start()

        self._ws_client = BinanceWebSocketClient(
            ws_base_url=config.WS_BASE_URL,
            streams=self._build_streams(),
            on_kline=self._on_kline_event,
            on_trade=self._on_trade_event,
            on_depth=self._on_depth_event,
            on_connect=self._on_ws_connect,
            reconnect_min=config.RECONNECT_MIN_WAIT,
            reconnect_max=config.RECONNECT_MAX_WAIT,
        )
        self._ws_thread = threading.Thread(target=self._ws_client.run_forever, name="binance-ws", daemon=True)
        self._ws_thread.start()

    # ------------------------------------------------------------------
    # Динамический выбор пар (вызывается из коллбэка UI)
    # ------------------------------------------------------------------
    def symbols_snapshot(self) -> list[str]:
        """Копия текущего списка пар (потокобезопасно)."""
        with self._symbols_lock:
            return list(self.symbols)

    def set_symbols(self, new_symbols):
        """Заменить набор пар: дельта old/new -> стримы, кэш, история.

        Добавленные пары регистрируются в кэше и догружают историю REST'ом
        (в фоне); убранные — просто перестают подписываться (кэш оставляем,
        это дёшево и при повторном выборе данные мгновенны).
        """
        new = [s.strip().upper() for s in (new_symbols or []) if s and s.strip()]
        new = list(dict.fromkeys(new))  # без дублей, порядок сохраняем

        with self._symbols_lock:
            old = set(self.symbols)
            added = [s for s in new if s not in old]
            removed = [s for s in self.symbols if s not in set(new)]
            self.symbols = new

        if not added and not removed:
            return

        for sym in added:
            self._store.register(sym)
        if added:
            log.info("Пары добавлены (%d): %s", len(added), ", ".join(added))
            threading.Thread(target=self._seed_history, args=(added,),
                             name="seed-added", daemon=True).start()
        if removed:
            log.info("Пары убраны (%d): %s", len(removed), ", ".join(removed))

        if self._ws_client is not None:
            self._ws_client.set_streams(self._build_streams())

    def _build_streams(self) -> list[str]:
        with self._symbols_lock:
            syms = list(self.symbols)
        streams = []
        for sym in syms:
            streams.append(f"{sym.lower()}@kline_{config.KLINE_INTERVAL}")
            streams.append(f"{sym.lower()}@trade")
            streams.append(f"{sym.lower()}@depth{config.DEPTH_LEVELS}@{config.DEPTH_SPEED}")
        return streams

    def stop(self):
        self._stop.set()
        if self._ws_client is not None:
            self._ws_client.stop()
        if self._writer_thread is not None:
            self._writer_thread.join(timeout=5)
        self._flush()  # остаток буфера — в БД
        log.info("Коллектор остановлен")

    # ------------------------------------------------------------------
    # Определение топ-пар
    # ------------------------------------------------------------------
    def _resolve_top_symbols(self) -> list[str]:
        # Ручной список пар имеет приоритет над авто-отбором по объёму
        manual = [s.strip().upper() for s in (getattr(config, "MANUAL_SYMBOLS", None) or []) if s.strip()]
        if manual:
            log.info("Используется ручной список пар (%d): %s", len(manual), ", ".join(manual))
            return manual

        try:
            resp = requests.get(
                f"{config.REST_BASE_URL}/api/v3/ticker/24hr",
                timeout=15,
            )
            resp.raise_for_status()
            tickers = resp.json()

            candidates = []
            for t in tickers:
                sym = t.get("symbol", "")
                if not sym.endswith(config.QUOTE_ASSET):
                    continue
                if any(bad in sym for bad in config.EXCLUDED_SUBSTRINGS):
                    continue
                if config.EXCLUDE_STABLECOINS:
                    base = sym[: -len(config.QUOTE_ASSET)]
                    if base in config.STABLECOIN_BASES:
                        continue
                try:
                    quote_vol = float(t.get("quoteVolume", 0) or 0)
                except (TypeError, ValueError):
                    continue
                if quote_vol <= 0:
                    continue
                candidates.append((sym, quote_vol))

            candidates.sort(key=lambda x: x[1], reverse=True)
            symbols = [sym for sym, _ in candidates[: config.TOP_N]]
            if symbols:
                log.info("Топ-%d по 24h объёму (%s): %s",
                         len(symbols), config.QUOTE_ASSET,
                         ", ".join(f"{s} ({v:,.0f})" for s, v in candidates[: config.TOP_N]))
                return symbols

            raise RuntimeError("пустой список кандидатов")

        except Exception as exc:
            log.warning("REST API недоступен (%s), использую ручной список пар", exc)
            return list(config.FALLBACK_SYMBOLS)[: config.TOP_N]

    # ------------------------------------------------------------------
    # Стартовая история
    # ------------------------------------------------------------------
    def _seed_history(self, symbols=None):
        """История свечей: REST -> БД + кэш UI. symbols=None -> все текущие."""
        if symbols is None:
            symbols = self.symbols_snapshot()
        for sym in symbols:
            rows = self._fetch_rest_klines(sym, config.SEED_KLINE_LIMIT)
            if not rows:
                continue
            # в БД
            self._db.upsert_klines(rows)
            # в кэш UI (row БД: symbol, open_time, open, high, low, close, volume, quote_volume, trades, closed)
            for r in rows:
                self._store.add_kline(r[0], (r[1], r[2], r[3], r[4], r[5], r[6], r[7]))
            log.info("%s: подгружено %d свечей истории", sym, len(rows))

    def _fetch_rest_klines(self, symbol: str, limit: int) -> list[tuple]:
        """Возвращает список кортежей для БД:
        (pair, open_time, open, high, low, close, volume, quote_volume, trades, closed=1)
        """
        try:
            resp = requests.get(
                f"{config.REST_BASE_URL}/api/v3/klines",
                params={"symbol": symbol, "interval": config.KLINE_INTERVAL, "limit": limit},
                timeout=15,
            )
            resp.raise_for_status()
            out = []
            for k in resp.json():
                out.append((
                    symbol,
                    int(k[0]),
                    float(k[1]),  # open
                    float(k[2]),  # high
                    float(k[3]),  # low
                    float(k[4]),  # close
                    float(k[5]),  # volume (базовая валюта)
                    float(k[7]),  # quote volume
                    int(k[8]),    # число сделок
                    1,
                ))
            return out
        except Exception as exc:
            log.warning("Не удалось получить историю для %s: %s", symbol, exc)
            return []

    # ------------------------------------------------------------------
    # Коллбэки WebSocket
    # ------------------------------------------------------------------
    def _on_kline_event(self, event: dict):
        k = event["k"]
        pair = event["s"]
        open_time = int(k["t"])
        row = (
            pair,
            open_time,
            float(k["o"]), float(k["h"]), float(k["l"]), float(k["c"]),
            float(k["v"]),   # volume
            float(k["q"]),   # quote volume
            int(k["n"]),     # число сделок
            1 if k["x"] else 0,
        )
        # кэш UI — сразу (row: open_time, open, high, low, close, volume, quote_volume)
        self._store.add_kline(
            pair, (open_time, row[2], row[3], row[4], row[5], row[6], row[7])
        )
        # буфер БД — храним только последнее состояние каждого бара
        with self._pending_lock:
            self._pending_klines[pair] = row

    def _on_trade_event(self, event: dict):
        try:
            self._trade_buffer.append((
                event["s"],
                float(event["p"]),
                float(event["q"]),
                int(event.get("T") or event.get("E") or 0),
            ))
        except (KeyError, TypeError, ValueError):
            pass

    def _on_depth_event(self, event: dict):
        """Partial book depth: каждый push — снимок топ-уровней стакана.

        Формат сообщения: {"lastUpdateId": ..., "bids": [[price, qty], ...],
        "asks": [[price, qty], ...]} (поля "s" нет — его подставляет WS-клиент).
        """
        try:
            pair = event["s"]
            bids = sorted(_parse_depth_levels(event.get("bids") or event.get("b")),
                         key=lambda x: -x[0])
            asks = sorted(_parse_depth_levels(event.get("asks") or event.get("a")),
                         key=lambda x: x[0])
            self._store.set_book(pair, bids, asks)
        except (KeyError, TypeError, ValueError):
            pass

    def _on_ws_connect(self):
        """После (пере)подключения подтягиваем пропущенные свечи."""
        threading.Thread(target=self._seed_history, name="reseed", daemon=True).start()

    # ------------------------------------------------------------------
    # Пакетная запись в БД
    # ------------------------------------------------------------------
    def _writer_loop(self):
        while not self._stop.is_set():
            time.sleep(config.DB_FLUSH_INTERVAL)
            try:
                self._flush()
            except Exception:
                log.exception("Ошибка записи в БД")

            now = time.time()
            if now - self._last_cleanup > config.DB_CLEANUP_INTERVAL:
                self._last_cleanup = now
                try:
                    self._db.delete_old_data(
                        trades_cutoff_ms=int(now * 1000) - config.TRADES_RETENTION_HOURS * 3600 * 1000,
                        klines_cutoff_ms=int(now * 1000) - config.KLINES_RETENTION_DAYS * 86400 * 1000,
                    )
                except Exception:
                    log.exception("Ошибка очистки БД")

    def _flush(self):
        with self._pending_lock:
            klines = list(self._pending_klines.values())
            self._pending_klines.clear()
        if klines:
            self._db.upsert_klines(klines)

        trades = self._trade_buffer
        self._trade_buffer = []
        if trades:
            self._db.add_trades(trades)
