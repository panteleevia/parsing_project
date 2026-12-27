"""Асинхронный WebSocket-клиент Binance (combined streams).

Подключается к комбинированному стриму вида:
    wss://stream.binance.com:9443/stream?streams=btcusdt@kline_1m/btcusdt@trade/...

Коллбэки on_kline / on_trade вызываются из asyncio-контекста этого клиента.
Клиент сам переподключается с экспоненциальной задержкой при обрыве.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import threading

import websockets

log = logging.getLogger("binance.ws")


class BinanceWebSocketClient:
    def __init__(
        self,
        ws_base_url: str,
        streams: list[str],
        on_kline,
        on_trade,
        on_depth=None,
        on_connect=None,
        reconnect_min: float = 1.0,
        reconnect_max: float = 30.0,
    ):
        self._ws_base_url = ws_base_url.rstrip("/")
        self._streams: list[str] = list(streams)
        self._url = self._build_url()
        self._on_kline = on_kline
        self._on_trade = on_trade
        self._on_depth = on_depth
        self._on_connect = on_connect
        self._reconnect_min = reconnect_min
        self._reconnect_max = reconnect_max

        self._stop_flag = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ws = None

    # ------------------------------------------------------------------
    # Публичный API
    # ------------------------------------------------------------------
    def _build_url(self) -> str:
        if not self._streams:
            return ""
        return self._ws_base_url + "/stream?streams=" + "/".join(self._streams)

    def set_streams(self, streams: list[str]):
        """Заменить список стримов и переподключиться (безопасно из любого потока).

        URL комбинированного стрима фиксируется на уровне соединения, поэтому
        смена набора пар требует переподключения: обновляем URL и закрываем
        текущее соединение — цикл _main переподключится уже с новым URL.
        """
        self._streams = list(streams)
        self._url = self._build_url()
        self.force_reconnect()

    def force_reconnect(self):
        """Закрывает текущее соединение, чтобы цикл переподключился с новым URL."""
        loop, ws = self._loop, self._ws
        if loop is not None and ws is not None:
            try:
                asyncio.run_coroutine_threadsafe(ws.close(), loop)
            except RuntimeError:
                pass  # луп уже закрыт — не страшно

    def stop(self):
        """Просит клиент остановиться (безопасно вызывать из любого потока)."""
        self._stop_flag.set()
        loop, ws = self._loop, self._ws
        if loop is not None and ws is not None:
            try:
                asyncio.run_coroutine_threadsafe(ws.close(), loop)
            except RuntimeError:
                pass  # луп уже закрыт — не страшно

    def run_forever(self):
        """Блокирующий запуск: держит соединение и переподключается.

        Designed to be called from a dedicated thread.
        """
        try:
            asyncio.run(self._main())
        except Exception as exc:  # noqa: BLE001
            if not self._stop_flag.is_set():
                log.exception("WS client crashed: %s", exc)
            else:
                log.info("WS client stopped")

    # ------------------------------------------------------------------
    # Внутреннее
    # ------------------------------------------------------------------
    async def _main(self):
        self._loop = asyncio.get_running_loop()
        wait = self._reconnect_min

        while not self._stop_flag.is_set():
            if not self._streams:
                # все пары убраны — соединение не нужно, просто ждём
                await asyncio.sleep(1.0)
                continue
            try:
                async with websockets.connect(
                    self._url,
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=10,
                    max_queue=4096,
                ) as ws:
                    self._ws = ws
                    wait = self._reconnect_min
                    log.info("WS подключён: %s", self._url)

                    if self._on_connect is not None:
                        try:
                            self._on_connect()
                        except Exception:
                            log.exception("on_connect callback failed")

                    async for raw in ws:
                        if self._stop_flag.is_set():
                            break
                        self._handle_message(raw)

                    self._ws = None
                    if self._stop_flag.is_set():
                        break
                    log.warning("Соединение закрыто сервером, переподключение...")

            except asyncio.CancelledError:
                raise
            except Exception as exc:  # ConnectionClosed, OSError, etc.
                self._ws = None
                if self._stop_flag.is_set():
                    break
                log.warning("Ошибка WS: %s — переподключение через %.1f с", exc, wait)

            # экспоненциальная задержка + джиттер
            await asyncio.sleep(wait + random.uniform(0, 0.5))
            wait = min(self._reconnect_max, wait * 2)

        log.info("WS-клиент остановлен")

    def _handle_message(self, raw):
        try:
            msg = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            log.warning("Некорректное сообщение: %r", raw)
            return

        # Формат combined stream: {"stream": "...", "data": {...}}
        data = msg.get("data", msg)
        stream = msg.get("stream", "")
        event_type = data.get("e")

        try:
            if "bids" in data or "asks" in data:
                # Partial book depth: у сообщения нет полей "e"/"s",
                # символ берём из имени стрима (btcusdt@depth10@100ms -> BTCUSDT)
                if self._on_depth is not None:
                    if "s" not in data and stream:
                        data["s"] = stream.split("@")[0].upper()
                    self._on_depth(data)
            elif event_type == "kline":
                self._on_kline(data)
            elif event_type == "trade":
                self._on_trade(data)
        except Exception:
            log.exception("Ошибка в коллбэке события %r", event_type)
