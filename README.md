<!-- README.md: HTML-разметка, поддерживаемая GitHub -->
<!-- Содержимое подготовлено из исходной документации проекта. -->

<h1>Binance Live: потоковый сбор данных + SQLite + живые графики в браузере</h1>
<p>Приложение на Python, которое в реальном времени собирает рыночные данные с
Binance (используются только <strong>публичные</strong> эндпоинты — API-ключи не нужны) и
показывает живой дашборд в браузере:</p>
<ol>
<li><strong>Определяет торговые пары</strong>: стартовый набор берётся из <code>MANUAL_SYMBOLS</code>
в <code>config.py</code> либо автоматически — топ-N по 24h объёму (стейблкоины
исключаются, настраивается в <code>config.py</code>). Набор пар меняется на лету.</li>
<li><strong>Поточно забирает данные через WebSocket</strong> (combined streams):<ul>
<li><code>&lt;symbol&gt;@kline_1m</code> — 1-минутные свечи;</li>
<li><code>&lt;symbol&gt;@trade</code> — сырые сделки;</li>
<li><code>&lt;symbol&gt;@depth20@100ms</code> — стакан заявок.</li>
</ul>
</li>
<li><strong>Хранит всё в SQLite</strong> (<code>binance_data.db</code>, режим WAL):<ul>
<li>таблица <code>klines_1m</code> — свечи (upsert по паре+времени);</li>
<li>таблица <code>trades</code> — сделки (пакетная запись, автоочистка по retention).</li>
</ul>
</li>
<li><strong>Показывает UI в браузере</strong> (Plotly Dash, тёмная тема): каждая пара —
отдельная строка: график цены слева (окно 2 часа) + <strong>стакан заявок</strong> по
центру + <strong>28 плиток торговых метрик</strong> справа (EMA, SMA, VWAP, RSI,
Stoch RSI, MACD, Bollinger, ATR, ADX, CCI, Williams %R, OBV, Volume,
Volume Profile; текстовые статусы — в нижних рядах).
Обновление раз в секунду, без мерцания и «перезапусков» окон matplotlib.</li>
</ol>
<h2>Системные требования</h2>
<ul>
<li><strong>Python 3.10+</strong> (проект проверен на Python 3.14; весь современный синтаксис
спрятан за <code>from __future__ import annotations</code>, поэтому должно работать и
на 3.9–3.11).</li>
<li>Свободный доступ в интернет к <code>api.binance.com</code> и
<code>stream.binance.com:9443</code> (если REST API недоступен из вашей сети —
приложение возьмёт резервный список пар <code>FALLBACK_SYMBOLS</code>).</li>
<li>~1 ГБ свободного места на диске (SQLite с retention: сделки — 24 ч,
свечи — 30 дней).</li>
</ul>
<h2>Пошаговая инструкция по запуску</h2>
<h3>Шаг 1. Установите Python</h3>
<p><strong>Windows</strong></p>
<ol>
<li><p>Скачайте установщик с <a href="https://www.python.org/downloads/">официального сайта</a>
(любая версия 3.10+, подойдёт и самая свежая).</p>
</li>
<li><p>Запустите установщик и <strong>обязательно поставьте галочку
«Add python.exe to PATH»</strong> в первом же окне — без неё команда <code>python</code>
не найдётся.</p>
</li>
<li><p>Нажмите «Install Now» и дождитесь окончания.</p>
</li>
<li><p>Проверка: откройте PowerShell и выполните:</p>
<pre><code class="language-powershell">python --version
</code></pre>
<p>Должно напечатать что-то вроде <code>Python 3.14.6</code>.</p>
</li>
</ol>
<p><strong>macOS</strong></p>
<pre><code class="language-bash">brew install python        # или скачайте установщик с python.org
python3 --version          # проверка
</code></pre>
<p><strong>Linux (Debian/Ubuntu)</strong></p>
<pre><code class="language-bash">sudo apt update &amp;&amp; sudo apt install -y python3 python3-pip
python3 --version          # проверка
</code></pre>
<blockquote>
<p>На macOS/Linux команда может называться <code>python3</code> — тогда во всех командах
ниже заменяйте <code>python</code> на <code>python3</code>.</p>
</blockquote>
<h3>Шаг 2. Перейдите в папку проекта</h3>
<pre><code class="language-powershell">cd &quot;C:\Users\Igor\Documents\jupyter\Parsing project&quot;
</code></pre>
<h3>Шаг 3. (рекомендуется) Создайте виртуальное окружение</h3>
<p>Чтобы зависимости проекта не смешивались с остальными Python-пакетами:</p>
<pre><code class="language-powershell">python -m venv .venv
.\.venv\Scripts\Activate.ps1      # PowerShell
# .\.venv\Scripts\activate        # cmd (командная строка)
# source .venv/bin/activate       # macOS / Linux
</code></pre>
<p>Активность окружения видно по префиксу в приглашении командной строки;
выйти из него — команда <code>deactivate</code>.</p>
<p>Если PowerShell запрещает запуск скрипта активации, разрешите выполнение
скриптов для текущего пользователя:</p>
<pre><code class="language-powershell">Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
</code></pre>
<p>Виртуальное окружение — не обязательный шаг: можно сразу установить пакеты
в системный Python (шаг 4), но окружение — правильный тон.</p>
<h3>Шаг 4. Установите зависимости</h3>
<pre><code class="language-powershell">python -m pip install --upgrade pip
pip install -r requirements.txt
</code></pre>
<p>Что входит в <code>requirements.txt</code>:</p>
<table>
<thead>
<tr>
  <th>Пакет</th>
  <th>Зачем нужен</th>
</tr>
</thead>
<tbody>
<tr>
  <td><code>websockets</code></td>
  <td>WebSocket-клиент Binance (свечи, сделки, стакан)</td>
</tr>
<tr>
  <td><code>requests</code></td>
  <td>REST API Binance (топ-пары по объёму, история свечей, каталог пар)</td>
</tr>
<tr>
  <td><code>dash</code></td>
  <td>браузерный дашборд (Plotly) — основной UI</td>
</tr>
<tr>
  <td><code>matplotlib</code></td>
  <td>запасной UI в виде настольного окна (<code>UI_MODE</code> в <code>config.py</code>)</td>
</tr>
</tbody>
</table>
<h3>Шаг 5. Запустите приложение</h3>
<pre><code class="language-powershell">python main.py
</code></pre>
<p>Что произойдёт:</p>
<ol>
<li>Создастся/откроется база <code>binance_data.db</code> рядом с кодом (файлы
<code>binance_data.db-shm</code> и <code>binance_data.db-wal</code> — это режим WAL SQLite,
так и должно быть).</li>
<li>Определится список пар: ручной из <code>config.py</code> или топ-N по 24h объёму.</li>
<li>Подтянется история 1m-свечей (REST) и запустятся WS-стримы
(свечи, сделки, стакан).</li>
<li>Через пару секунд <strong>браузер откроется сам</strong> — дашборд на
<a href="http://127.0.0.1:8050/">http://127.0.0.1:8050/</a>. Если не открылся, перейдите по адресу вручную.</li>
</ol>
<p>Каждая пара — строка дашборда: график цены слева, <strong>стакан заявок по
центру</strong>, 28 плиток метрик справа. Набор пар можно менять на лету кнопками
«Пары ▾» и «Новые листинги ▾» вверху страницы (см. ниже).</p>
<h3>Остановка приложения</h3>
<p><code>Ctrl+C</code> в консоли — буферы корректно сбрасываются в SQLite, соединения
закрываются. Повторный запуск ничего не ломает: данные докачиваются из
истории и стримов.</p>
<h3>Проверка соединения (опционально)</h3>
<pre><code class="language-powershell">python smoke_test.py
</code></pre>
<p>Быстро проверяет REST (топ-пары по 24h объёму) и WebSocket (первые 3
события). Если в конце напечатано «ВСЁ РАБОТАЕТ» — сеть до Binance в порядке.</p>
<h2>Стакан заявок</h2>
<p>Стакан (Binance partial book depth) показан по центру каждой строки пары:</p>
<ul>
<li><strong>Asks сверху</strong> (красные), <strong>bids снизу</strong> (зелёные), спред — в центре;</li>
<li><strong>каждый уровень разделён на две суммы</strong>: количество в базовой монете
(колонка «монета») и стоимость этой суммы в долларах/USDT (колонка
«сумма, $», считается как qty × price — котировальная нота USDT ≈ доллар);</li>
<li>итоговые строки внизу — <strong>Σ продажа</strong> и <strong>Σ покупка</strong> по показанным
уровням, тоже в обоих форматах (монета и $);</li>
<li>сколько уровней запрашивать у WS — <code>DEPTH_LEVELS</code> в <code>config.py</code>
(Binance разрешает только 5/10/20), сколько показывать на сторону —
<code>BOOK_DISPLAY_LEVELS</code>.</li>
</ul>
<h2>Плитки метрик (28 на пару, сетка 4 колонки)</h2>
<p>Раскладка: 4 колонки × 7 рядов — всё делится ровно, без пустых ячеек.
Ряды 1–5 — 20 числовых метрик; ряды 6–7 — 8 текстовых статусов
(по 4 в ряд): Структура EMA, Структура SMA, Сигнал MACD, Состояние BB,
Сила тренда, Volume Ratio, Зона RSI, Статус OBV.</p>
<table>
<thead>
<tr>
  <th>Плитка</th>
  <th>Что показывает</th>
</tr>
</thead>
<tbody>
<tr>
  <td>EMA 9 / 20 / 50 / 100 / 200</td>
  <td>экспоненциальные скользящие; зелёная — цена выше скользящей, красная — ниже</td>
</tr>
<tr>
  <td>Структура EMA</td>
  <td>текстовый статус выравнивания EMA (от «Бычий краткосрочный импульс» до «Сильное бычье расположение»)</td>
</tr>
<tr>
  <td>SMA 50 / 100 / 200</td>
  <td>простые скользящие; те же цвета относительно цены</td>
</tr>
<tr>
  <td>Структура SMA</td>
  <td>цена против SMA 200 (значение) + SMA 50 против SMA 200 (подпись)</td>
</tr>
<tr>
  <td>VWAP</td>
  <td>средняя взвешенная по объёму цена за окно</td>
</tr>
<tr>
  <td>RSI (14)</td>
  <td>перекупленность / перепроданность; подпись под значением — зона по 8 порогам (зелёный / оранжевый / серый / красный)</td>
</tr>
<tr>
  <td>MACD (12,26,9)</td>
  <td>линия MACD (EMA12 − EMA26); цвет по соотношению с Signal и нулём</td>
</tr>
<tr>
  <td>Сигнал MACD</td>
  <td>текстовый статус MACD: пересечение Signal вверх/вниз или положение относительно Signal и 0</td>
</tr>
<tr>
  <td>Stoch RSI (14,14,3,3)</td>
  <td>%K стохастического RSI (&gt;=80 / &lt;=20 — цвет)</td>
</tr>
<tr>
  <td>BB (20,2)</td>
  <td>верхняя полоса Боллинджера</td>
</tr>
<tr>
  <td>Состояние BB</td>
  <td>текстовый статус положения цены относительно полос Боллинджера</td>
</tr>
<tr>
  <td>ATR (14)</td>
  <td>средний истинный диапазон (волатильность)</td>
</tr>
<tr>
  <td>ADX (14)</td>
  <td>сила тренда</td>
</tr>
<tr>
  <td>Сила тренда</td>
  <td>текстовый статус по порогам ADX (от «Отсутствие выраженного тренда» до «Экстремально сильный тренд»)</td>
</tr>
<tr>
  <td>CCI (20)</td>
  <td>индекс товарных каналов</td>
</tr>
<tr>
  <td>Williams %R (14)</td>
  <td>от -100 (максимум диапазона) до 0 (минимум)</td>
</tr>
<tr>
  <td>OBV</td>
  <td>накопленный объём по знаку закрытий; подпись — статус относительно EMA 20 от OBV</td>
</tr>
<tr>
  <td>Volume Ratio</td>
  <td>текстовый статус: текущий объём к SMA 20 объёма</td>
</tr>
<tr>
  <td>Volume SMA (20)</td>
  <td>простая скользящая объёма за 20 свечей</td>
</tr>
<tr>
  <td>Volume Profile (VR)</td>
  <td>цена POC — ценовой бин с максимальным объёмом за видимое окно</td>
</tr>
</tbody>
</table>
<p>Список плиток задаётся в <code>metrics.py</code> → <code>compute_tiles()</code>.</p>
<h2>Выбор пар (в браузере)</h2>
<p>Набор пар выбираемый: вверху дашборда — две кнопки-выпадающих списка:</p>
<ul>
<li><strong>«Пары (N) ▾»</strong> — чек-лист <strong>всех торгуемых USDT-пар Binance</strong> (список
подтягивается с REST API и отсортирован по 24h объёму — популярные сверху).</li>
<li><strong>«Новые листинги (N) ▾»</strong> — отдельный чек-лист <strong>свежих листингов Binance</strong>
(новые — сверху). Основной источник — публичный API веб-версии Binance
(тот же, что использует страница «Новые листинги» на сайте); если он
недоступен, в резерве — дата листинга фьючерса (onboardDate из
<code>fapi/v1/exchangeInfo</code>). Показываются только пары, реально торгуемые в споте.</li>
</ul>
<p>В каждой панели есть <strong>строка поиска</strong>: ввод текста фильтрует чек-лист
(несколько слов через пробел — все должны входить в название пары).
Скрытые поиском уже отмеченные пары не теряются — выбор сохраняется.</p>
<ul>
<li>Отметили галочкой пару — она сразу добавляется отдельным рядом
(WS-стримы переподключаются, история подгружается REST'ом в фоне).</li>
<li>Сняли галочку — ряд исчезает, стримы пары больше не подписываются
(кэш в памяти остаётся, при повторном выборе данные мгновенны).</li>
<li>Стартовый набор — <code>MANUAL_SYMBOLS</code> из <code>config.py</code> (если не пуст).</li>
<li>Одновременно отображается не более <code>MAX_UI_PAIRS</code> пар (по умолчанию 20).</li>
</ul>
<h2>Структура проекта</h2>
<table>
<thead>
<tr>
  <th>Файл</th>
  <th>Назначение</th>
</tr>
</thead>
<tbody>
<tr>
  <td><code>config.py</code></td>
  <td>Все настройки (URL, топ-N, UI_MODE, retention и т.д.)</td>
</tr>
<tr>
  <td><code>db.py</code></td>
  <td>Слой SQLite (схема, upsert свечей, вставка сделок)</td>
</tr>
<tr>
  <td><code>binance_ws.py</code></td>
  <td>Асинхронный WS-клиент с автопереподключением</td>
</tr>
<tr>
  <td><code>collector.py</code></td>
  <td>Оркестратор: пары, история, буферы, потоки</td>
</tr>
<tr>
  <td><code>metrics.py</code></td>
  <td>Расчёт 20 торговых метрик (EMA, SMA, RSI, MACD и т.д.)</td>
</tr>
<tr>
  <td><code>dash_ui.py</code></td>
  <td>UI: браузерный дашборд (Dash + Plotly) — основной</td>
</tr>
<tr>
  <td><code>ui.py</code></td>
  <td>UI: окно matplotlib (запасной вариант, UI_MODE)</td>
</tr>
<tr>
  <td><code>assets/style.css</code></td>
  <td>Стили страницы дашборда</td>
</tr>
<tr>
  <td><code>main.py</code></td>
  <td>Точка входа</td>
</tr>
<tr>
  <td><code>smoke_test.py</code></td>
  <td>Быстрая проверка REST/WS-соединения</td>
</tr>
<tr>
  <td><code>requirements.txt</code></td>
  <td>Зависимости Python</td>
</tr>
</tbody>
</table>
<h2>Настройки (<code>config.py</code>)</h2>
<ul>
<li><code>UI_MODE</code> — <code>&quot;dash&quot;</code> (браузер, по умолчанию) или <code>&quot;matplotlib&quot;</code> (окно).</li>
<li><code>UI_PORT</code> — порт дашборда (8050).</li>
<li><code>MAX_UI_PAIRS</code> — максимум одновременно отображаемых пар (слотов в дашборде).</li>
<li><code>CHART_POINTS</code> — окно графика (по умолчанию 120 = 2 часа 1m свечей).
Кэш при этом держит <code>MAX_UI_POINTS</code> (360) — нужно для EMA/SMA 200.</li>
<li><code>DEPTH_LEVELS</code> — сколько уровней стакана запрашивать у WS Binance (доступны
только 5/10/20); <code>BOOK_DISPLAY_LEVELS</code> — сколько уровней показывать на сторону
в дашборде (по умолчанию 13); <code>DEPTH_SPEED</code> — скорость потока стакана.</li>
<li><code>CHART_HEIGHT</code> — высота графика цены в пикселях (= высота ряда дашборда;
блок индикаторов растягивается до него).</li>
<li><code>EXCLUDE_STABLECOINS</code> — исключать ли стейблкоины из топ-10 (по умолчанию True).</li>
<li><code>STABLECOIN_BASES</code> — список базовых активов стейблкоинов.</li>
<li><code>TOP_N</code>, <code>QUOTE_ASSET</code>, <code>KLINE_INTERVAL</code> — что и сколько собираем.</li>
<li><code>NEW_LISTINGS_LIMIT</code> — сколько свежих листингов показывать в отдельном
выпадающем списке (0 — не показывать).</li>
<li><code>UI_UPDATE_MS</code>, <code>UI_GRID</code> — период обновления и сетка графиков.</li>
</ul>
<p>Если REST API Binance недоступен из вашей сети, приложение автоматически
возьмёт ручной список пар из <code>FALLBACK_SYMBOLS</code>.</p>
<h2>Как это работает</h2>
<pre><code>Binance WS ──&gt; binance_ws.py ──&gt; collector.py ──┬──&gt; MarketStore (deque) ──&gt; dash_ui.py (браузер)
                                                  └──&gt; буферы ──&gt; db.py (SQLite, WAL)
</code></pre>
<ul>
<li>При старте и после каждого переподключения подтягивается история
(<code>SEED_KLINE_LIMIT</code> последних 1m свечей) — чтобы не было дыр после обрыва.</li>
<li>Запись в БД пакетная: раз в <code>DB_FLUSH_INTERVAL</code> секунд (по умолчанию 60 —
раз в минуту в SQLite ложится слепок свечей и сделок). При остановке
(<code>Ctrl+C</code>) остаток буфера сбрасывается в БД принудительно.</li>
<li>Retention: сделки — <code>TRADES_RETENTION_HOURS</code> часов, свечи —
<code>KLINES_RETENTION_DAYS</code> дней.</li>
<li>В браузере работает зум/панорамирование (uirevision) — ваш вид не
сбрасывается при обновлениях.</li>
</ul>
<h2>Решение типичных проблем</h2>
<table>
<thead>
<tr>
  <th>Проблема</th>
  <th>Решение</th>
</tr>
</thead>
<tbody>
<tr>
  <td><code>python не является командой</code> (Windows)</td>
  <td>Переустановите Python с галочкой «Add python.exe to PATH» или используйте <code>py</code> вместо <code>python</code></td>
</tr>
<tr>
  <td>Порт 8050 уже занят</td>
  <td>Измените <code>UI_PORT</code> в <code>config.py</code></td>
</tr>
<tr>
  <td>REST API Binance недоступен (гео-ограничения)</td>
  <td>Приложение само возьмёт <code>FALLBACK_SYMBOLS</code>; для полного каталога пар нужен VPN</td>
</tr>
<tr>
  <td>Ошибка установки пакетов (SSL, старый pip)</td>
  <td><code>python -m pip install --upgrade pip setuptools wheel</code></td>
</tr>
<tr>
  <td>Дашборд пустой / нет данных</td>
  <td>Смотрите логи в консоли; проверьте связь: <code>python smoke_test.py</code></td>
</tr>
<tr>
  <td>Стакан показывает «ожидание стакана...»</td>
  <td>Стрим стакана ещё не пришёл — подождите несколько секунд после запуска</td>
</tr>
</tbody>
</table>
<h2>Посмотреть, что лежит в БД</h2>
<p>Поле дата-время есть в обеих таблицах: <code>klines_1m.open_time</code> (время
открытия свечи) и <code>trades.ts_ms</code> (время сделки) — Unix-время в миллисекундах,
UTC. Счётчик строк по парам:</p>
<pre><code class="language-powershell">python -c &quot;import sqlite3; c=sqlite3.connect('binance_data.db'); print(c.execute('SELECT pair, COUNT(*) FROM klines_1m GROUP BY pair').fetchall()); print(c.execute('SELECT pair, COUNT(*) FROM trades GROUP BY pair').fetchall())&quot;
</code></pre>
<p>Последняя сделка по каждой паре в человекочитаемом времени (UTC):</p>
<pre><code class="language-powershell">python -c &quot;import sqlite3, datetime; c=sqlite3.connect('binance_data.db'); [print(p, datetime.datetime.fromtimestamp(t/1000, datetime.timezone.utc)) for p, t in c.execute('SELECT pair, MAX(ts_ms) FROM trades GROUP BY pair')]&quot;
</code></pre>
