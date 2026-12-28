"""Центральные настройки приложения."""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "binance_data.db"

# --- Binance endpoints ---
WS_BASE_URL = "wss://stream.binance.com:9443"
REST_BASE_URL = "https://api.binance.com"

# --- Что собираем ---
TOP_N = 10                 # сколько топ-пар по объему брать
QUOTE_ASSET = "USDT"       # котировальный актив для отбора пар
KLINE_INTERVAL = "1m"      # интервал свечей

# --- Новые листинги (отдельный выпадающий список в дашборде) ---
NEW_LISTINGS_LIMIT = 30    # сколько свежих листингов показывать (0 — не показывать)
FUTURES_REST_BASE_URL = "https://fapi.binance.com"  # резервный источник дат листинга

# --- История ---
SEED_KLINE_LIMIT = 300     # сколько 1m свечей подгрузить при старте/переподключении
MAX_UI_POINTS = 360         # сколько точек держать в памяти для UI (6 часов 1m свечей)
CHART_POINTS = 120          # окно графика: 2 часа 1m свечей (кэш держим 6ч — нужно для EMA/SMA 200)

# --- Триггеры (triggers.py) ---
# Сколько условий из 6 должно выполниться, чтобы триггер сработал
MIN_TRIGGER_SIGNALS = 4
# Ограничение LONG CONTINUATION: максимальное расстояние цены от EMA 20 в ATR
MAX_EMA20_DISTANCE_ATR = 3.0
# Цвет рамки зелёного срабатывания триггера и её толщина (px)
TRIGGER_BORDER_COLOR = "#00e676"
TRIGGER_BORDER_WIDTH = 3

# --- Стакан заявок (order book) ---
# Binance spot позволяет запросить у WS только 5/10/20 уровней, поэтому
# запрашиваем 20, а показываем BOOK_DISPLAY_LEVELS.
DEPTH_LEVELS = 20           # уровней на сторону запрашиваем у WS (только 5/10/20)
BOOK_DISPLAY_LEVELS = 13    # уровней стакана показывать на сторону в дашборде
DEPTH_SPEED = "100ms"       # скорость потока стакана: "100ms" или "1000ms"

# --- SQLite: очистка старых данных ---
TRADES_RETENTION_HOURS = 24
KLINES_RETENTION_DAYS = 30

# --- Запись в БД (пакетно, чтобы не долбить диск на каждый тик) ---
DB_FLUSH_INTERVAL = 60.0     # сек: раз в минуту в БД ложится слепок (сделки+свечи)
DB_CLEANUP_INTERVAL = 600    # сек, периодическая очистка

# --- WebSocket / переподключения ---
RECONNECT_MIN_WAIT = 1.0
RECONNECT_MAX_WAIT = 30.0

# --- UI ---
UI_MODE = "dash"              # "dash" — браузер (плавный), "matplotlib" — окно на рабочем столе
UI_HOST = "127.0.0.1"
UI_PORT = 8050
UI_UPDATE_MS = 1000          # период обновления графиков
UI_GRID = (2, 5)             # сетка графиков: строки x столбцы
FIG_SIZE = (22, 11)
# Высота графика цены в дашборде, px. Задаёт высоту всего ряда: график занимает
# её целиком — как блок индикаторов (он растягивается до ряда). Должна быть не
# меньше высоты стакана (заголовок + 2*BOOK_DISPLAY_LEVELS строк + spread + 2 итога).
CHART_HEIGHT = 380
MAX_UI_PAIRS = 20            # максимум одновременно отображаемых пар (слотов в дашборде)

# UI-backend (только для UI_MODE="matplotlib"): TkAgg, QtAgg, WebAgg и т.д.
UI_BACKEND = "TkAgg"

# Ручной список пар. Если НЕ пустой — используется вместо авто-отбора
# топ-N по объёму. Пустой список [] = автоматический отбор.
MANUAL_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT",
    "AVAXUSDT", "ETCUSDT", "ZECUSDT", "DOGEUSDT",
]

# Ручной список пар, если REST API недоступен (гео-ограничения и т.п.)
FALLBACK_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT",
    "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT",
]

# Leveraged-токены (UP/DOWN/BULL/BEAR) исключаем из отбора
EXCLUDED_SUBSTRINGS = ("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT")

# Исключить стейблкоин-пары из топ-10 (иначе в топе висят USDC/USD1/RLUSD
# с почти плоским графиком). True — в топ попадут самые ликвидные "настоящие"
# монеты, стоящие ниже по объёму.
EXCLUDE_STABLECOINS = True
STABLECOIN_BASES = ("USDC", "USD1", "RLUSD", "TUSD", "FDUSD", "BUSD", "DAI",
                    "PYUSD", "USDD", "EUR", "USDE", "GUSD", "LUSD", "AUSD")
