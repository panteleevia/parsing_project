"""Browser UI на Dash + Plotly.

Почему он, а не matplotlib: plotly.js рисует графики в браузере (canvas/SVG),
обновление раз в UI_UPDATE_MS мс идёт через dcc.Interval — без мерцания и
«перезапусков» нативного окна. Тёмная тема в стиле TradingView.

Источник данных — MarketStore, который наполняет collector из WebSocket.
MarketStore потокобезопасен (lock + snapshot), поэтому его можно читать
прямо из callback'а Dash.
"""
from __future__ import annotations

import logging
import threading
import webbrowser
from datetime import datetime, timezone

import plotly.graph_objects as go
from dash import Dash, Input, Output, State, ctx, dcc, html, no_update

import config
from collector import fetch_new_listings, fetch_pair_catalog
from metrics import compute_tiles
from triggers import compute_triggers, trigger_label

log = logging.getLogger("ui.dash")

# --- Палитра (TradingView-like) ---
BG = "#0b0e14"
CARD = "#131722"
GRID = "#1f2733"
TEXT = "#d1d4dc"
MUTED = "#787b86"
UP = "#26a69a"
DOWN = "#ef5350"
FLAT = "#787b86"

CHANGE_COLOR = {True: UP, False: DOWN}

# --- Стили плиток метрик ---
TILE_BG = "#1b2330"
TILE_STYLE = {
    "backgroundColor": TILE_BG,
    "borderRadius": "6px",
    "padding": "1px 4px",
    "minWidth": 0,
    "overflow": "hidden",
    "textAlign": "center",
}
TILE_LABEL_STYLE = {
    "fontSize": 8, "color": MUTED, "textTransform": "uppercase",
    "letterSpacing": "0.4px", "whiteSpace": "nowrap",
}
TILE_VALUE_STYLE = {
    "fontSize": 18, "fontWeight": 700,
    "fontFamily": "Consolas, 'Courier New', monospace",
    "whiteSpace": "nowrap",
}
TILE_GRID_STYLE = {
    "display": "grid",
    "gridTemplateColumns": "repeat(4, 1fr)",
    "gridAutoRows": "1fr",
    "gap": "2px",
    "alignSelf": "stretch",
}
ROW_STYLE = {
    "display": "grid",
    # 300px под стакан: три колонки (цена | монета | $) должны влезть без переносов
    "gridTemplateColumns": "minmax(0, 1.2fr) 300px minmax(0, 1fr)",
    "gap": "6px",
    "padding": "4px 8px",
    "borderBottom": "1px solid #1f2733",
    "backgroundColor": BG,
    "alignItems": "stretch",
}
# --- Стакан заявок ---
BOOK_STYLE = {
    "backgroundColor": CARD,
    "borderRadius": "6px",
    "padding": "2px 4px",
    "overflow": "hidden",
    "fontSize": 10,
    "fontFamily": "Consolas, 'Courier New', monospace",
    "lineHeight": "1.2",
}
BOOK_ROW_STYLE = {
    "display": "flex",
    "justifyContent": "space-between",
    "whiteSpace": "nowrap",
}
# Колонки стакана: цена | количество в монете | сумма в долларах.
# Колонки сумм имеют фиксированную ширину — строки выравниваются по столбцам.
BOOK_CELL_PRICE_STYLE = {"flex": "1 1 0", "textAlign": "left"}
BOOK_CELL_QTY_STYLE = {"flex": "0 0 88px", "textAlign": "right"}
BOOK_CELL_USD_STYLE = {"flex": "0 0 88px", "textAlign": "right"}

# --- Выпадающее меню выбора пар (кнопка + панель с чек-листом) ---
TOGGLE_BUTTON_STYLE = {
    "backgroundColor": TILE_BG,
    "color": TEXT,
    "border": f"1px solid {GRID}",
    "borderRadius": "6px",
    "padding": "4px 12px",
    "fontSize": 12,
    "fontWeight": 600,
    "cursor": "pointer",
    # Выше подложки «клик вне фильтра» (900) — кнопки остаются кликабельными,
    # пока открыта панель (клик по другой кнопке переключает панели).
    "position": "relative",
    "zIndex": 1001,
}
# Невидимая подложка «клик вне фильтра»: когда открыта любая панель фильтра,
# она покрывает весь экран (z-index 900 — выше контента, ниже панелей (1000)
# и кнопок (1001)). Клик по подложке закрывает панель.
BACKDROP_STYLE = {
    "position": "fixed",
    "top": 0, "left": 0, "right": 0, "bottom": 0,
    "zIndex": 900,
    "backgroundColor": "transparent",
    "border": "none",
    "outline": "none",
    "padding": 0,
    "cursor": "default",
    "display": "none",
}
PAIRS_PANEL_STYLE = {
    "position": "absolute",
    "top": "100%",
    "left": "8px",
    "width": "480px",
    "backgroundColor": CARD,
    "border": f"1px solid {GRID}",
    "borderRadius": "6px",
    "padding": "8px 10px",
    "zIndex": 1000,
    "boxShadow": "0 8px 24px rgba(0, 0, 0, 0.55)",
}
PAIRS_CHECKLIST_STYLE = {
    "fontSize": 12,
    "maxHeight": "380px",
    "overflowY": "auto",
    "color": "#ffffff",
}
# Текст пунктов чек-листа — белый (иначе в тёмной теме виден дефолтный цвет
# браузера и пункты плохо читаются на тёмном фоне панели)
PAIRS_CHECKLIST_LABEL_STYLE = {
    "color": "#ffffff",
}
# Строка поиска по парам внутри панели
PAIRS_SEARCH_STYLE = {
    "width": "100%",
    "boxSizing": "border-box",
    "padding": "6px 8px",
    "marginBottom": "6px",
    "backgroundColor": "#0b0e14",
    "color": "#ffffff",
    "border": f"1px solid {GRID}",
    "borderRadius": "4px",
    "fontSize": 12,
    "outline": "none",
}

# Подпись под значением плитки (например, зона RSI) — вместо всплывающей подсказки
TILE_CAPTION_STYLE = {
    "fontSize": 10, "color": MUTED, "whiteSpace": "normal",
    "textAlign": "center", "lineHeight": "1.1",
}

# Раскладка плиток в сетке 4 колонки (7 рядов, всё делится ровно):
#  - ряды 1–5: 20 числовых метрик (по 1 колонке);
#  - ряды 6–7: 8 текстовых статусов (TEXT_TILES) — по 4 в ряд, шрифт 12.
TEXT_TILES = {"Структура EMA", "Структура SMA", "Сигнал MACD", "Состояние BB",
              "Сила тренда", "Volume Ratio", "Зона RSI", "Статус OBV"}


def _tile_kwargs(lbl: str) -> dict:
    """Параметры плитки в сетке: размер шрифта значения, перенос строк."""
    if lbl in TEXT_TILES:
        return {"value_size": 12, "value_wrap": True}
    return {}


def make_tile(label: str, value: str, color, caption=None,
              span: int = 1, value_size: int | None = None,
              value_wrap: bool = False):
    """Одна плитка метрики: подпись сверху, значение снизу, опциональная
    подпись (текст, цвет) под значением. span — ширина в колонках сетки."""
    vstyle = {**TILE_VALUE_STYLE, "color": color or "#ffffff"}
    if value_size:
        vstyle["fontSize"] = value_size
    if value_wrap:
        vstyle["whiteSpace"] = "normal"
    children = [
        html.Div(label, style=TILE_LABEL_STYLE),
        html.Div(value, style=vstyle),
    ]
    if caption:
        text, cap_color = caption
        children.append(html.Div(text, style={**TILE_CAPTION_STYLE,
                                              "color": cap_color or MUTED}))
    style = {**TILE_STYLE, "gridColumn": f"span {span}"} if span > 1 else TILE_STYLE
    return html.Div(children, style=style)


def _fmt_qty(q):
    """Компактное количество в стакане: 1.23M / 456.7K / 0.1234."""
    if q is None:
        return "—"
    a = abs(q)
    if a >= 1e9:
        return f"{q / 1e9:,.2f}B"
    if a >= 1e6:
        return f"{q / 1e6:,.2f}M"
    if a >= 1e3:
        return f"{q / 1e3:,.1f}K"
    if a >= 1:
        return f"{q:,.4f}"
    return f"{q:.6f}"


def _fmt_money(v):
    """Компактная сумма в долларах (USDT): $1.23M / $456.7K / $12.3457."""
    if v is None:
        return "—"
    return "$" + _fmt_qty(v)


def make_orderbook(bids, asks, levels: int = config.BOOK_DISPLAY_LEVELS):
    """Колонка стакана: asks сверху (красные), bids снизу (зелёные), спред в центре.

    Каждый уровень разделён на две суммы: количество в базовой монете и
    стоимость этой суммы в долларах/USDT (qty × price). Итоговые строки —
    тоже в обоих форматах.
    """
    rows = []
    # Заголовок колонок: цена | монета | сумма в $
    rows.append(html.Div(
        [html.Span("цена", style={**BOOK_CELL_PRICE_STYLE, "color": MUTED}),
         html.Span("монета", style={**BOOK_CELL_QTY_STYLE, "color": MUTED}),
         html.Span("сумма, $", style={**BOOK_CELL_USD_STYLE, "color": MUTED})],
        style={**BOOK_ROW_STYLE, "borderBottom": f"1px solid {GRID}",
               "paddingBottom": "1px", "marginBottom": "1px"},
    ))
    # Asks: от максимальной цены к лучшей (лучший аск — внизу блока, у спреда)
    for price, qty in asks[:levels][::-1]:
        rows.append(html.Div(
            [html.Span(f"{price:,.6g}", style={**BOOK_CELL_PRICE_STYLE, "color": DOWN}),
             html.Span(_fmt_qty(qty), style={**BOOK_CELL_QTY_STYLE, "color": MUTED}),
             html.Span(_fmt_money(qty * price), style={**BOOK_CELL_USD_STYLE, "color": MUTED})],
            style=BOOK_ROW_STYLE,
        ))
    if bids and asks:
        best_bid, best_ask = bids[0][0], asks[0][0]
        spread = best_ask - best_bid
        mid = (best_ask + best_bid) / 2
        pct = spread / mid * 100.0 if mid else 0.0
        rows.append(html.Div(
            [html.Span(f"spread {spread:,.6g}", style={"color": FLAT}),
             html.Span(f"{pct:.3f}%", style={"color": FLAT})],
            style=BOOK_ROW_STYLE,
        ))
    elif not asks and not bids:
        rows.append(html.Div("ожидание стакана...",
                             style={**BOOK_ROW_STYLE, "color": MUTED,
                                    "justifyContent": "center"}))
    for price, qty in bids[:levels]:
        rows.append(html.Div(
            [html.Span(f"{price:,.6g}", style={**BOOK_CELL_PRICE_STYLE, "color": UP}),
             html.Span(_fmt_qty(qty), style={**BOOK_CELL_QTY_STYLE, "color": MUTED}),
             html.Span(_fmt_money(qty * price), style={**BOOK_CELL_USD_STYLE, "color": MUTED})],
            style=BOOK_ROW_STYLE,
        ))
    # Итоговые суммы по показанным уровням: на продажу (asks) и на покупку (bids).
    # Каждая — в двух форматах: в монете и в долларах.
    if asks or bids:
        sell_total = sum(q for _, q in asks[:levels])
        sell_usd = sum(q * p for p, q in asks[:levels])
        buy_total = sum(q for _, q in bids[:levels])
        buy_usd = sum(q * p for p, q in bids[:levels])
        rows.append(html.Div(
            [html.Span("Σ продажа", style={**BOOK_CELL_PRICE_STYLE, "color": MUTED}),
             html.Span(_fmt_qty(sell_total), style={**BOOK_CELL_QTY_STYLE, "color": DOWN}),
             html.Span(_fmt_money(sell_usd), style={**BOOK_CELL_USD_STYLE, "color": DOWN})],
            style={**BOOK_ROW_STYLE, "borderTop": f"1px solid {GRID}",
                   "marginTop": "2px"},
        ))
        rows.append(html.Div(
            [html.Span("Σ покупка", style={**BOOK_CELL_PRICE_STYLE, "color": MUTED}),
             html.Span(_fmt_qty(buy_total), style={**BOOK_CELL_QTY_STYLE, "color": UP}),
             html.Span(_fmt_money(buy_usd), style={**BOOK_CELL_USD_STYLE, "color": UP})],
            style=BOOK_ROW_STYLE,
        ))
    return html.Div(rows, style=BOOK_STYLE)


def make_figure(pair: str, rows) -> go.Figure:
    """Один график: свечной (Japanese candlestick) по 1m свечам за последние
    CHART_POINTS (2 часа): тело свечи — open/close, тени — high/low.

    Если сработал один из триггеров (triggers.compute_triggers):
      - область графика обрамляется зелёной рамкой в TRIGGER_BORDER_WIDTH px;
      - слева сверху пишется, какой именно триггер сработал.
    """
    if len(rows) > config.CHART_POINTS:
        rows = rows[-config.CHART_POINTS:]
    fig = go.Figure()
    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor=CARD,
        plot_bgcolor=CARD,
        margin=dict(l=8, r=8, t=34, b=8),
        showlegend=False,
        font=dict(color=TEXT, size=11),
        hovermode="x",
        # у свечного графика plotly по умолчанию рисует rangeslider под осью X —
        # скрываем его (лишние ~100 px высоты)
        xaxis_rangeslider_visible=False,
        # uirevision сохраняет зум/панорамирование пользователя между обновлениями
        uirevision=pair,
        xaxis=dict(gridcolor=GRID, showgrid=True, zeroline=False,
                   tickformat="%H:%M", nticks=6),
        yaxis=dict(gridcolor=GRID, showgrid=True, zeroline=False,
                   side="right", tickformat=".6g", nticks=6),
    )

    if not rows:
        fig.add_annotation(
            text="ожидание данных...", xref="paper", yref="paper",
            x=0.5, y=0.5, showarrow=False, font=dict(color=MUTED, size=12),
        )
        fig.update_xaxes(visible=False)
        fig.update_yaxes(visible=False)
        return fig

    times = [datetime.fromtimestamp(r[0] / 1000, tz=timezone.utc) for r in rows]
    opens = [r[1] for r in rows]
    highs = [r[2] for r in rows]
    lows = [r[3] for r in rows]
    closes = [r[4] for r in rows]

    # Явный диапазон оси Y по данным: авто-масштаб plotly иногда растягивает
    # ось до нуля, из-за чего реальные колебания цены выглядят плоскими.
    lo, hi = min(lows), max(highs)
    span = hi - lo
    pad = span * 0.1 if span > 0 else max(abs(hi) * 0.001, 1e-9)
    fig.update_yaxes(range=[lo - pad, hi + pad], autorange=False)

    change_pct = 0.0
    if len(closes) >= 2 and closes[0]:
        change_pct = (closes[-1] - closes[0]) / closes[0] * 100.0

    # Свечи раскрашиваются сами: растущая (close >= open) — зелёная,
    # падающая — красная; палитра дашборда.
    fig.add_trace(go.Candlestick(
        x=times, open=opens, high=highs, low=lows, close=closes,
        name=pair,
        increasing_line_color=UP, increasing_fillcolor=UP,
        decreasing_line_color=DOWN, decreasing_fillcolor=DOWN,
        line=dict(width=1),
    ))

    sign = "+" if change_pct >= 0 else ""
    fig.update_layout(
        title=dict(
            text=(f"<b>{pair}</b>&nbsp;&nbsp; {closes[-1]:,.6g} "
                  f"&nbsp;&nbsp;({sign}{change_pct:.2f}%)"),
            font=dict(size=13, color="#ffffff"),
            x=0.98, xanchor="right", y=0.97,
        ),
    )

    # Триггеры: зелёная рамка 3 px + подпись слева сверху
    fired = compute_triggers(rows)
    if fired:
        fig.add_shape(
            type="rect", xref="paper", yref="paper",
            x0=0, y0=0, x1=1, y1=1,
            line=dict(color=config.TRIGGER_BORDER_COLOR,
                      width=config.TRIGGER_BORDER_WIDTH),
            layer="above",
        )
        fig.add_annotation(
            text=trigger_label(fired), xref="paper", yref="paper",
            x=0.01, y=0.99, xanchor="left", yanchor="top",
            showarrow=False, align="left",
            font=dict(size=12, color=config.TRIGGER_BORDER_COLOR),
        )
    return fig


class DashChartsUI:
    def __init__(self, store, collector):
        self._store = store
        self._collector = collector
        self._initial_symbols = collector.symbols_snapshot()

        # options чек-листа: все торгуемые пары Binance (по 24h объёму);
        # гарантируем наличие стартовых пар в списке
        options = fetch_pair_catalog()
        have = set(options)
        for sym in self._initial_symbols:
            if sym not in have:
                options.append(sym)
                have.add(sym)
        self._all_options = options

        # отдельный чек-лист новых листингов (свежие — сверху);
        # показываем только пары, которые реально торгуются в споте
        new_options = fetch_new_listings(config.NEW_LISTINGS_LIMIT)
        spot_only = [s for s in new_options if s in have]
        self._new_options = spot_only or new_options

        # базовые стили панелей (для коллбэков открытия/закрытия)
        self._panel_styles = {
            "pairs-panel": PAIRS_PANEL_STYLE,
            "new-panel": {**PAIRS_PANEL_STYLE, "left": "500px"},
        }

        self.app = Dash(__name__, title="Binance — рыночные данные (live)")
        self._build_layout(options, self._new_options)
        self._register_callbacks()

    # ------------------------------------------------------------------
    def _build_layout(self, options: list[str], new_options: list[str]):
        # Слотов под пары MAX_UI_PAIRS; неактивные ряды скрыты (update их просто не трогает)
        pair_rows = []
        for i in range(config.MAX_UI_PAIRS):
            tiles = html.Div(id=f"tiles-{i}", style=TILE_GRID_STYLE)
            book = html.Div(id=f"book-{i}", style=BOOK_STYLE)
            chart = dcc.Graph(
                id=f"chart-{i}",
                config={"displayModeBar": False},
                style={"height": f"{config.CHART_HEIGHT}px", "backgroundColor": CARD},
            )
            pair_rows.append(html.Div(
                [chart, book, tiles],
                id=f"row-{i}",
                style={**ROW_STYLE, "display": "none"},
            ))

        # Выпадающее меню выбора пар: кнопка -> панель с поиском и чек-листом
        checklist = dcc.Checklist(
            id="pairs-checklist",
            options=list(options),
            value=[s for s in self._initial_symbols if s in set(options)],
            style=PAIRS_CHECKLIST_STYLE,
            labelStyle=PAIRS_CHECKLIST_LABEL_STYLE,
        )
        search = dcc.Input(
            id="pairs-search",
            type="text",
            placeholder="Поиск пары (например, BTC)…",
            debounce=True,
            style=PAIRS_SEARCH_STYLE,
        )
        panel = html.Div(
            [
                html.Div(
                    "Пары Binance (24h объём, сверху — популярные):",
                    style={"color": MUTED, "fontSize": 11, "marginBottom": "6px"},
                ),
                search,
                checklist,
            ],
            id="pairs-panel",
            style={**PAIRS_PANEL_STYLE, "display": "none"},
        )
        toggle = html.Button(
            f"Пары ({len(self._initial_symbols)}) ▾",
            id="pairs-toggle",
            style=TOGGLE_BUTTON_STYLE,
        )

        # Отдельное меню новых листингов (кнопка -> панель с поиском и чек-листом)
        new_checklist = dcc.Checklist(
            id="new-checklist",
            options=list(new_options),
            value=[],
            style=PAIRS_CHECKLIST_STYLE,
            labelStyle=PAIRS_CHECKLIST_LABEL_STYLE,
        )
        new_search = dcc.Input(
            id="new-search",
            type="text",
            placeholder="Поиск пары (например, BTC)…",
            debounce=True,
            style=PAIRS_SEARCH_STYLE,
        )
        new_panel = html.Div(
            [
                html.Div(
                    "Новые листинги Binance (свежие — сверху):",
                    style={"color": MUTED, "fontSize": 11, "marginBottom": "6px"},
                ),
                new_search,
                new_checklist,
            ],
            id="new-panel",
            style={**PAIRS_PANEL_STYLE, "left": "500px", "display": "none"},
        )
        new_toggle = html.Button(
            f"Новые листинги ({len(new_options)}) ▾",
            id="new-toggle",
            style=TOGGLE_BUTTON_STYLE,
        )

        header = html.Div(
            [
                html.Div(
                    [toggle, new_toggle, html.H1(
                        "Binance — рыночные данные (live)",
                        style={"color": "#ffffff", "fontSize": 17, "margin": 0},
                    )],
                    style={"display": "flex", "alignItems": "center", "gap": "10px"},
                ),
                html.Div(id="status", style={"color": MUTED, "fontSize": 12}),
                panel,
                new_panel,
            ],
            style={"backgroundColor": BG, "display": "flex",
                   "justifyContent": "space-between", "alignItems": "baseline",
                   "padding": "10px 14px", "flexWrap": "wrap", "gap": "8px",
                   "position": "relative"},
        )

        self.app.layout = html.Div(
            [
                dcc.Interval(id="tick", interval=config.UI_UPDATE_MS, max_intervals=-1),
                header,
                # Невидимая подложка: клик по ней = «клик вне фильтра» -> закрыть
                html.Button(id="filter-backdrop", style=BACKDROP_STYLE, n_clicks=0),
                html.Div(pair_rows, style={"backgroundColor": BG}),
            ],
            style={"backgroundColor": BG, "minHeight": "100vh"},
        )

    # ------------------------------------------------------------------
    def _register_callbacks(self):
        n = config.MAX_UI_PAIRS
        outputs = [Output(f"chart-{i}", "figure") for i in range(n)]
        outputs += [Output(f"book-{i}", "children") for i in range(n)]
        outputs += [Output(f"tiles-{i}", "children") for i in range(n)]
        outputs += [Output(f"row-{i}", "style") for i in range(n)]
        outputs.append(Output("status", "children"))

        @self.app.callback(outputs, [Input("tick", "n_intervals")])
        def update(_n):
            symbols = self._collector.symbols_snapshot()
            figs, books, tiles, styles = [], [], [], []
            total_points = 0
            for i in range(n):
                if i < len(symbols):
                    pair = symbols[i]
                    rows = self._store.snapshot(pair)
                    total_points += len(rows)
                    figs.append(make_figure(pair, rows))
                    books.append(make_orderbook(*self._store.book(pair)))
                    tiles.append([make_tile(lbl, val, col, caption=cap,
                                            **_tile_kwargs(lbl))
                                 for lbl, val, col, cap in compute_tiles(rows)])
                    styles.append(ROW_STYLE)
                else:
                    figs.append(no_update)
                    books.append(no_update)
                    tiles.append(no_update)
                    styles.append({**ROW_STYLE, "display": "none"})

            now = datetime.now(timezone.utc).strftime("%H:%M:%S UTC")
            status = (f"обновлено {now} · точек в кэше: {total_points:,} · "
                      f"пар: {len(symbols)}/{config.MAX_UI_PAIRS}")
            return figs + books + tiles + styles + [status]

        # Кнопки «Пары» / «Новые листинги» + подложка «клик вне фильтра»
        self._register_panel_callbacks()

        # Поиск по паре: фильтрует options чек-листа. Скрытые поиском
        # отмеченные пары не теряются — dcc.Checklist пересылает value
        # как «прежнее значение ± переключённый пункт».
        @self.app.callback(
            Output("pairs-checklist", "options"),
            [Input("pairs-search", "value")],
            prevent_initial_call=True,
        )
        def filter_pairs(query):
            return self._filter_options(self._all_options, query)

        @self.app.callback(
            Output("new-checklist", "options"),
            [Input("new-search", "value")],
            prevent_initial_call=True,
        )
        def filter_new(query):
            return self._filter_options(self._new_options, query)

        # Выбор пар в любом из двух чек-листов -> collector (стримы + кэш + история)
        @self.app.callback(
            Output("pairs-toggle", "children"),
            [Input("pairs-checklist", "value"), Input("new-checklist", "value")],
            prevent_initial_call=True,
        )
        def on_pairs_change(main_value, new_value):
            combined = list(dict.fromkeys((main_value or []) + (new_value or [])))
            self._collector.set_symbols(combined)
            return f"Пары ({len(combined)}) ▾"

    # ------------------------------------------------------------------
    def _register_panel_callbacks(self):
        """Коллбэки выпадающих фильтров пар.

        Правила:
          - клик по кнопке открывает её панель и скрывает другую (одновременно
            открыта максимум одна — как у обычных выпадающих меню);
          - повторный клик по той же кнопке закрывает панель;
          - клик в любом месте вне открытой панели (по невидимой подложке
            filter-backdrop, растянутой на весь экран) закрывает её.
            Видимость определяется по реальному состоянию панели (State),
            а не по чётности числа кликов — рассинхрон невозможен.
        """
        bases = self._panel_styles  # {"pairs-panel": ..., "new-panel": ...}

        def styles_for(open_panel):
            """open_panel: None | "pairs-panel" | "new-panel" -> три style."""
            return [
                {**bases["pairs-panel"],
                 "display": "block" if open_panel == "pairs-panel" else "none"},
                {**bases["new-panel"],
                 "display": "block" if open_panel == "new-panel" else "none"},
                {**BACKDROP_STYLE, "display": "block" if open_panel else "none"},
            ]

        # ОДИН коллбэк на все три триггера: в Dash 4.x callback_map ключуется
        # сигнатурой выходов — несколько коллбэков с одинаковыми outputs
        # затёрли бы друг друга в реестре. Триггер — по ctx.triggered_id.
        @self.app.callback(
            [Output("pairs-panel", "style"), Output("new-panel", "style"),
             Output("filter-backdrop", "style")],
            [Input("pairs-toggle", "n_clicks"),
             Input("new-toggle", "n_clicks"),
             Input("filter-backdrop", "n_clicks"),
             State("pairs-panel", "style"),
             State("new-panel", "style")],
            prevent_initial_call=True,
        )
        def toggle_panel(_pairs_n, _new_n, _backdrop_n, pairs_style, new_style):
            triggered = ctx.triggered_id
            if triggered == "filter-backdrop":
                open_panel = None            # клик вне фильтра — закрыть всё
            elif triggered == "pairs-toggle":
                # открыта — закрываем; закрыта — открываем (другую скрываем)
                open_panel = (None if (pairs_style or {}).get("display") == "block"
                             else "pairs-panel")
            elif triggered == "new-toggle":
                open_panel = (None if (new_style or {}).get("display") == "block"
                             else "new-panel")
            else:
                open_panel = None
            return styles_for(open_panel)

    @staticmethod
    def _filter_options(options: list[str], query) -> list[str]:
        """Фильтр списка пар по подстроке (регистронезависимый).

        Несколько слов через пробел — каждый должен входить в название пары
        (логическое И). Пустой запрос возвращает полный список.
        """
        text = str(query or "").strip().lower()
        if not text:
            return list(options)
        tokens = text.split()
        return [o for o in options if all(t in str(o).lower() for t in tokens)]

    # ------------------------------------------------------------------
    def run(self):
        host, port = config.UI_HOST, config.UI_PORT
        url = f"http://{host}:{port}/"
        log.info("Dash UI: %s (Ctrl+C — остановка)", url)
        # открыть браузер, когда сервер уже поднялся
        threading.Timer(2.0, lambda: webbrowser.open(url)).start()
        self.app.run(host=host, port=port, debug=False)
