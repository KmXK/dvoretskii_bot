from dataclasses import dataclass
from datetime import datetime
from math import ceil, isfinite
from threading import Lock

from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from PIL import Image

from steward.helpers.analytics_tables import QueryResult
from steward.helpers.chart_paper import COLORS, INK, MUTED, PAPER, RULE, Paper, number

_LOCK = Lock()


@dataclass(frozen=True)
class ChartReport:
    text: str
    png: bytes
    fallback: str = ""


def _ticks(count, limit):
    """Evenly spaced indices including both ends."""
    n = min(count, limit)
    return [round(i * (count - 1) / max(1, n - 1)) for i in range(n)]


def render_chart(result: QueryResult, spec: dict, *, period="", total=None, partial=()) -> bytes:
    if not isinstance(spec, dict) or spec.keys() - {"type", "x", "y", "series", "unit"}:
        raise ValueError("Некорректные параметры chart")
    kind, x, y = (spec.get(k) for k in ("type", "x", "y"))
    group, unit = spec.get("series"), spec.get("unit", "")
    if kind not in ("line", "bar", "barh", "pie", "donut", "area", "scatter", "table", "card", "summary"):
        raise ValueError("Неизвестный тип графика")
    if (
        x not in result.columns
        or y not in result.columns
        or (group is not None and group not in result.columns)
    ):
        raise ValueError("Выбери x, y и series из столбцов результата")
    if not isinstance(unit, str) or len(unit) > 40 or not result.rows:
        raise ValueError("Графику нужны данные и короткая подпись единиц")
    groups = {}
    categories = {}
    for row in result.rows:
        key, value = row[x], row[y]
        if key is None:
            continue
        if value is not None and (not isinstance(value, (int, float)) or not isfinite(value)):
            raise ValueError("Столбец y должен содержать конечные числа")
        if value is None and kind in ("pie", "donut"):
            raise ValueError("В составе долей есть пропуски")
        points = groups.setdefault(str(row[group]) if group else str(y), [])
        points.append((key, value if value is not None else float("nan")))
        categories.setdefault(key, len(categories))
    if not categories or len(groups) > 8:
        raise ValueError("Нужны числовые точки и не более 8 серий")
    if not any(isfinite(v) for points in groups.values() for _, v in points):
        raise ValueError("Нет числовых значений для графика")
    if kind != "scatter" and any(len(dict(points)) != len(points) for points in groups.values()):
        raise ValueError("Повторяются x в одной серии. Сгруппируй строки.")
    circular = kind in ("pie", "donut")
    if circular and (len(groups) != 1 or len(categories) > 12):
        raise ValueError("Для круговой диаграммы выбери одну серию и до 12 категорий")
    if kind in ("bar", "barh") and len(categories) > 32:
        raise ValueError("Для столбцов сгруппируй данные до 32 категорий")
    keys = list(categories)
    positions = list(range(len(keys)))
    native_axis = False
    if kind in ("line", "area", "scatter"):
        if all(isinstance(k, (int, float)) for k in keys):
            keys.sort()
            positions = keys
            native_axis = True
        elif all(isinstance(k, str) for k in keys):
            try:
                dates = {k: datetime.fromisoformat(k) for k in keys}
            except ValueError:
                pass
            else:
                keys.sort(key=dates.get)
                positions = [dates[k] for k in keys]
                native_axis = True

    # Mobile layouts use the actual values as labels. Complex plots retain numeric axes.
    single = len(groups) == 1
    items = [(k, v if isfinite(v) else None) for k, v in next(iter(groups.values()))]
    values = [v for _, v in items if v is not None]
    if circular and (min(values) < 0 or sum(values) <= 0):
        raise ValueError("Для долей нужны неотрицательные значения с положительной суммой")
    if kind == "table" and (not single or len(items) > 24):
        raise ValueError("Для таблицы выбери одну серию до 24 строк")
    if kind == "card":
        if not single or len(items) != 1:
            raise ValueError("Для карточки выбери одно значение")
        total = values[0]

    def page(height):
        paper = Paper(height)
        subtitle = "  ·  ".join(filter(None, (result.context, unit)))
        paper.header(result.title, subtitle, period, number(total) if total is not None else "")
        return paper

    if kind == "summary":
        if not single or len(items) > 6:
            raise ValueError("Для сводки выбери до шести показателей")
        paper = page(364 + 207 * ceil(len(items) / 2))
        paper.summary(items)
        return paper.png()
    if kind == "card":
        return page(364).png()
    if circular or kind == "table" or (single and kind == "barh" and min(values) >= 0):
        paper = page(max(860 if circular else 0, 372 + 86 * len(items)))
        paper.rows(items, kind)
        return paper.png()
    if single and kind == "bar" and min(values) >= 0 and len(items) <= 10:
        paper = page(970 if period else 852)
        paper.columns(items, partial)
        return paper.png()

    # Plot into the same paper below the masthead. No markup or external fonts.
    with _LOCK, rc_context({"text.parse_math": False, "font.size": 18, "text.color": INK,
                            "xtick.color": MUTED, "ytick.color": MUTED}):
        height = max(610, len(keys) * 55 + 140) if kind == "barh" else 610
        fig = Figure(figsize=(12, height / 100), dpi=100, facecolor=PAPER, layout="constrained")
        canvas = FigureCanvasAgg(fig)
        ax = fig.subplots()
        ax.set_facecolor(PAPER)
        for i, (name, points) in enumerate(groups.items()):
            by_key = dict(points)
            values = [by_key.get(key, float("nan")) for key in keys]
            style = {"color": COLORS[i], "label": name[:22]}
            if kind in ("bar", "barh"):
                width = .77 / len(groups)
                shifted = [p + (i - (len(groups) - 1) / 2) * width for p in positions]
                if kind == "barh":
                    ax.barh(shifted, values, height=width, **style)
                else:
                    bars = ax.bar(shifted, values, width=width, **style)
                    if period:
                        for k, bar in zip(keys, bars):
                            if k in partial:
                                bar.set(facecolor=PAPER, edgecolor=COLORS[i], hatch="////", linewidth=.5)
                        for pos, v in zip(shifted, values):
                            if not isfinite(v):
                                ax.scatter(pos, 0, marker="_", s=88, color=MUTED, clip_on=False)
            elif kind == "scatter":
                scale = dict(zip(keys, positions))
                ax.scatter([scale[k] for k, _ in points], [v for _, v in points], s=85, **style)
            else:
                marker = "o" if len(keys) <= 32 or any(not isfinite(v) for v in values) else None
                ax.plot(positions, values, linewidth=4, marker=marker, markersize=10 if len(keys) <= 14 else 6, **style)
                if period and partial:
                    for key, pos, value in zip(keys, positions, values):
                        if key in partial and isfinite(value):
                            ax.scatter(pos, value, s=145, facecolor=PAPER, edgecolor=COLORS[i], linewidth=3, zorder=4)
                if kind == "area":
                    ax.fill_between(positions, values, color=COLORS[i], alpha=.12)
                if single and len(keys) <= 10:
                    ax.margins(y=.22, x=.065)
                    for xval, value in zip(positions, values):
                        if isfinite(value):
                            ax.annotate(number(value), (xval, value), xytext=(0, 14),
                                        textcoords="offset points", ha="center", weight="bold", color=INK)
        if not native_axis:
            ticks = _ticks(len(keys), len(keys) if kind == "barh" else 7)
            labels = [str(keys[i])[:20 if kind == "barh" else 9] for i in ticks]
            if period and kind == "bar":
                try:
                    labels = [datetime.fromisoformat(keys[i]).strftime("%d.%m") for i in ticks]
                except ValueError:
                    pass
            if kind == "barh":
                ax.set_yticks(ticks, labels)
                ax.invert_yaxis()
            else:
                ax.set_xticks(ticks, labels)
        elif isinstance(positions[0], datetime):
            from matplotlib.dates import DateFormatter

            ax.set_xticks([positions[i] for i in _ticks(len(positions), 8)])
            fmt = "%d.%m\n%H:%M" if any(len(k) > 10 for k in keys) else "%d.%m"
            ax.xaxis.set_major_formatter(DateFormatter(fmt, tz=positions[0].tzinfo))
        if kind == "scatter":
            ax.set_xlabel(x)
        numeric_axis = ax.xaxis if kind == "barh" else ax.yaxis
        integral = all(float(v).is_integer() for points in groups.values() for _, v in points if isfinite(v))
        if period and kind in ("line", "area") and len(keys) > 10:
            ax.margins(y=.1)
        numeric_axis.set_major_locator(MaxNLocator(nbins=4, integer=integral))
        numeric_axis.grid(color=RULE, linewidth=1)
        ax.set_axisbelow(True)
        ax.tick_params(length=0, pad=10)
        for spine in ax.spines.values():
            spine.set_visible(False)
        if not unit and not period:
            (ax.set_xlabel if kind == "barh" else ax.set_ylabel)(str(y)[:36])
        if group:
            ax.legend(loc="lower center", bbox_to_anchor=(.5, 1.01),
                      ncol=min(3, len(groups)), fontsize=15, frameon=False)
        canvas.draw()
        paper = page(height + 372)
        plot = Image.frombuffer("RGBA", canvas.get_width_height(), canvas.buffer_rgba(), "raw", "RGBA", 0, 1)
        paper.image.paste(plot.resize((1120, height), Image.Resampling.LANCZOS), (40, 318))
        return paper.png()
