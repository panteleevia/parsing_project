"""Точка входа: собирает всё воедино и запускает приложение.

Запуск:  python main.py
"""
from __future__ import annotations

import logging
import sys

import config
from collector import Collector, MarketStore
from db import Database
from ui import LiveChartsUI


def setup_logging():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )
    # werkzeug логирует каждый HTTP-запрос дашборда — это шум
    logging.getLogger("werkzeug").setLevel(logging.WARNING)


def main():
    setup_logging()
    log = logging.getLogger("main")

    log.info("База данных: %s", config.DB_PATH)

    db = Database(config.DB_PATH)
    store = MarketStore(maxlen=config.MAX_UI_POINTS)
    collector = Collector(db, store)

    try:
        collector.start()
    except Exception:
        log.exception("Не удалось запустить коллектор")
        db.close()
        sys.exit(1)

    if not collector.symbols:
        log.error("Список пар пуст — выход")
        collector.stop()
        db.close()
        sys.exit(1)

    log.info("Открываю UI (%s) с %d парами...", config.UI_MODE, len(collector.symbols))
    try:
        if config.UI_MODE == "dash":
            from dash_ui import DashChartsUI
            ui = DashChartsUI(store, collector)
        else:
            from ui import LiveChartsUI
            ui = LiveChartsUI(store, collector.symbols)
        ui.run()
    except KeyboardInterrupt:
        pass
    finally:
        log.info("Останавливаюсь...")
        collector.stop()
        db.close()
        log.info("Готово.")


if __name__ == "__main__":
    main()
