"""Быстрая проверка триггеров на синтетических данных."""
import math
import random

import triggers
from dash_ui import make_figure

random.seed(1)


def make_rows(n=200, start=100.0, trend=0.0, noise=0.5):
    rows = []
    price = start
    for i in range(n):
        price += trend + random.uniform(-noise, noise)
        price = max(price, 0.01)
        o = price
        c = price + random.uniform(-noise, noise)
        h = max(o, c) + random.uniform(0, noise)
        l = min(o, c) - random.uniform(0, noise)
        v = random.uniform(10, 100)
        rows.append((1700000000000 + i * 60000, o, h, l, c, v, v * c, 100))
    return rows


# 1) резкое падение -> разворот
rows = make_rows(150, trend=-0.3, noise=0.8) + make_rows(50, trend=0.4, noise=0.6)
fired = triggers.compute_triggers(rows)
print("после падения:", {k: v[0] for k, v in fired.items()})

# 2) спокойный рост
rows2 = make_rows(200, trend=0.2, noise=0.3)
print("рост:", {k: v[0] for k, v in triggers.compute_triggers(rows2).items()})

# 3) плоский рынок
rows3 = make_rows(200, trend=0.0, noise=0.1)
print("флэт:", {k: v[0] for k, v in triggers.compute_triggers(rows3).items()})

# 4) короткие данные -> пусто
print("мало данных:", triggers.compute_triggers(make_rows(10)))

# 5) график с триггером рендерится
fig = make_figure("TESTUSDT", rows)
print("shapes:", len(fig.layout.shapes), "annotations:", len(fig.layout.annotations))
print("trigger_label:", triggers.trigger_label(fired))

# все 4 набора печатаем детально
for name in triggers.TRIGGER_ORDER:
    fn = getattr(triggers, "_" + {
        "LONG REVERSAL": "long_reversal",
        "LONG BOTTOM": "long_bottom",
        "LONG MOMENTUM": "long_momentum",
        "LONG CONTINUATION": "long_continuation",
    }[name])
    res = fn([r[4] for r in rows], [r[2] for r in rows], [r[3] for r in rows],
             [r[5] for r in rows])
    if name == "LONG CONTINUATION":
        conds, blocked = res
        print(name, "blocked:", blocked, [(c, bool(ok)) for c, ok in conds])
    else:
        print(name, [(c, bool(ok)) for c, ok in res])