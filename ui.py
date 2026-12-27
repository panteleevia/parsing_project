"""UI: сетка графиков цен в реальном времени (matplotlib + Tk).

Каждый субплот — 1-минутные закрытия цены по паре, перерисовка раз в
UI_UPDATE_MS мс. Данные берутся из MarketStore (оперативный кэш),
который наполняет коллектор из WebSocket-потока.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import config

log = logging.getLogger("ui")

# Backend можно переопределить в config.py (UI_BACKEND).
# Вызывается ДО импорта pyplot — поэтому force=True.
UI_BACKEND = getattr(config, "UI_BACKEND", "TkAgg")

import matplotlib  # noqa: E402

try:
    matplotlib.use(UI_BACKEND, force=True)
except Exception as exc:  # noqa: BLE001
    log.warning("Backend %s недоступен (%s), пробую TkAgg", UI_BACKEND, exc)
    matplotlib.use("TkAgg", force=True)

import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.animation import FuncAnimation  # noqa: E402

log.info("matplotlib backend: %s", matplotlib.get_backend())

UP_COLOR = "#26a69a"
DOWN_COLOR = "#ef5350"
FLAT_COLOR = "#9598a1"


class LiveChartsUI:
    def __init__(self, store, symbols: list[str]):
        self._store = store
        self._symbols = list(symbols)

        rows, cols = config.UI_GRID
        self._fig, self._axes = plt.subplots(
            rows, cols, figsize=config.FIG_SIZE, sharex=False,
        )
        self._fig.patch.set_facecolor("#131722")
        self._axes = self._axes.ravel().tolist()

        self._axes_by_pair = {}
        for ax, pair in zip(self._axes, self._symbols):
            self._setup_axis(ax, pair)
            self._axes_by_pair[pair] = ax

        self._ani = FuncAnimation(
            self._fig, self._update, interval=config.UI_UPDATE_MS, cache_frame_data=False,
        )

        # Чтобы окно можно было найти в панели задач, если оно потерялось
        try:
            self._fig.canvas.manager.set_window_title("Binance Top-10 — live")
        except Exception:
            pass

    # ------------------------------------------------------------------
    def _setup_axis(self, ax, pair: str):
        ax.set_facecolor("#131722")
        ax.tick_params(colors="#b2b5be", labelsize=8)
        for spine in ax.spines.values():
            spine.set_color("#2a2e39")
        ax.grid(color="#2a2e39", linewidth=0.5, alpha=0.6)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=timezone.utc))
        ax.set_title(pair, color="#ffffff", fontsize=11, fontweight="bold")
        ax.set_ylabel("цена", color="#b2b5be", fontsize=8)

    # ------------------------------------------------------------------
    def _update(self, _frame):
        try:
            self._draw_all()
        except Exception:
            # Чтобы таймер не умер молча — пишем в лог (но не спамим)
            if not getattr(self, "_draw_errors", 0):
                log.exception("Ошибка отрисовки кадра")
            self._draw_errors = getattr(self, "_draw_errors", 0) + 1

    def _draw_all(self):
        for pair, ax in self._axes_by_pair.items():
            ax.cla()
            self._setup_axis(ax, pair)

            rows = self._store.snapshot(pair)
            if not rows:
                ax.text(
                    0.5, 0.5, "ожидание данных...",
                    transform=ax.transAxes, ha="center", va="center",
                    color="#787b86", fontsize=10,
                )
                continue

            times = [datetime.fromtimestamp(r[0] / 1000, tz=timezone.utc) for r in rows]
            closes = [r[4] for r in rows]

            change_pct = 0.0
            if len(closes) >= 2 and closes[0]:
                change_pct = (closes[-1] - closes[0]) / closes[0] * 100.0
            color = UP_COLOR if change_pct > 0 else (DOWN_COLOR if change_pct < 0 else FLAT_COLOR)

            ax.plot(times, closes, color=color, linewidth=1.3)
            ax.fill_between(times, closes, min(closes), color=color, alpha=0.08)
            ax.scatter([times[-1]], [closes[-1]], s=18, color=color, zorder=5)

            sign = "+" if change_pct >= 0 else ""
            ax.set_title(
                f"{pair}   {closes[-1]:,.6g}   ({sign}{change_pct:.2f}%)",
                color="#ffffff", fontsize=11, fontweight="bold",
            )
            ax.margins(x=0.01)

        self._fig.canvas.draw_idle()

    # ------------------------------------------------------------------
    def run(self):
        plt.show()  # блокирует до закрытия окна
