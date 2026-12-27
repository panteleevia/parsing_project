"""Слой хранения данных в SQLite.

Две таблицы:
  klines_1m — 1-минутные свечи (upsert по паре+времени открытия)
  trades    — сырые сделки (пакетная вставка)

SQLite в режиме WAL + общий connection с блокировкой: писательский поток
пишет, UI-поток читает — это безопасно.
"""
from __future__ import annotations

import sqlite3
import threading

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS klines_1m (
    pair         TEXT    NOT NULL,
    open_time    INTEGER NOT NULL,   -- ms, время открытия свечи (UTC)
    open         REAL    NOT NULL,
    high         REAL    NOT NULL,
    low          REAL    NOT NULL,
    close        REAL    NOT NULL,
    volume       REAL    NOT NULL,   -- объём в базовой валюте
    quote_volume REAL    NOT NULL,   -- объём в USDT
    trades       INTEGER NOT NULL,   -- число сделок в свече
    closed       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (pair, open_time)
);

CREATE TABLE IF NOT EXISTS trades (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    pair   TEXT    NOT NULL,
    price  REAL    NOT NULL,
    qty    REAL    NOT NULL,
    ts_ms  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_trades_pair_ts ON trades (pair, ts_ms);
"""


class Database:
    def __init__(self, path):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self):
        with self._lock:
            try:
                self._conn.commit()
            finally:
                self._conn.close()

    # ------------------------------------------------------------------
    # Запись
    # ------------------------------------------------------------------
    def upsert_klines(self, rows):
        """rows: итерируемый набор кортежей
        (pair, open_time, open, high, low, close, volume, quote_volume, trades, closed)
        """
        rows = list(rows)
        if not rows:
            return
        with self._lock:
            self._conn.executemany(
                """
                INSERT INTO klines_1m
                    (pair, open_time, open, high, low, close,
                     volume, quote_volume, trades, closed)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(pair, open_time) DO UPDATE SET
                    open=excluded.open, high=excluded.high, low=excluded.low,
                    close=excluded.close, volume=excluded.volume,
                    quote_volume=excluded.quote_volume, trades=excluded.trades,
                    closed=excluded.closed
                """,
                rows,
            )
            self._conn.commit()

    def add_trades(self, rows):
        rows = list(rows)
        if not rows:
            return
        with self._lock:
            self._conn.executemany(
                "INSERT INTO trades (pair, price, qty, ts_ms) VALUES (?, ?, ?, ?)",
                rows,
            )
            self._conn.commit()

    # ------------------------------------------------------------------
    # Чтение
    # ------------------------------------------------------------------
    def get_recent_klines(self, pair: str, limit: int):
        """Возвращает список (open_time, open, high, low, close) по возрастанию времени."""
        with self._lock:
            cur = self._conn.execute(
                """
                SELECT open_time, open, high, low, close
                FROM klines_1m
                WHERE pair = ?
                ORDER BY open_time DESC
                LIMIT ?
                """,
                (pair, limit),
            )
            rows = cur.fetchall()
        return list(reversed(rows))

    def delete_old_data(self, trades_cutoff_ms: int, klines_cutoff_ms: int):
        with self._lock:
            self._conn.execute("DELETE FROM trades WHERE ts_ms < ?", (trades_cutoff_ms,))
            self._conn.execute("DELETE FROM klines_1m WHERE open_time < ?", (klines_cutoff_ms,))
            self._conn.commit()
