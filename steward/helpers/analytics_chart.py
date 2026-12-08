from dataclasses import dataclass
from datetime import datetime
from math import ceil
from io import BytesIO
from math import isfinite
from threading import Lock
from textwrap import fill, shorten

from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

from steward.helpers.analytics_tables import QueryResult

_COLORS = (
    "#F2B85A",
    "#938BFF",
    "#61C3CD",
    "#EE92AA",
    "#A9BD83",
    "#70A8E3",
    "#D59ACC",
    "#D0A089",
    "#A0D7A7",
    "#CAD3FF",
    "#D9A16C",
    "#76A4A0",
)
_INK = "#0C0D11"
_CARD = "#14161D"
_MUTED = "#B1B6C2"
_LOCK = Lock()


@dataclass(frozen=True)
class ChartReport:
    text: str
    png: bytes


def render_chart(result: QueryResult, spec: dict) -> bytes:
    if not isinstance(spec, dict) or spec.keys() - {"type", "x", "y", "series", "unit"}:
        raise ValueError("Некорректные параметры chart")
    kind, x, y = (spec.get(k) for k in ("type", "x", "y"))
    group, unit = spec.get("series"), spec.get("unit", "")
    if kind not in ("line", "bar", "barh", "pie", "donut", "area", "scatter"):
        raise ValueError("Неизвестный тип графика")
    if (
        x not in result.columns
        or y not in result.columns
        or (group is not None and group not in result.columns)
    ):
        raise ValueError("Выбери x, y и series из столбцов результата SQL")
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
        raise ValueError("Повторяются x в одной серии. Сгруппируй строки в SQL.")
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

    with (
        _LOCK,
        rc_context(
            {
                "text.parse_math": False,
                "font.family": "DejaVu Sans",
                "font.size": 12,
                "text.color": "#F1F2F5",
                "axes.labelcolor": _MUTED,
                "xtick.color": _MUTED,
                "ytick.color": _MUTED,
            }
        ),
    ):
        height = max(6.6, len(keys) * 0.34 + 3) if kind == "barh" else 6.6
        fig = Figure(figsize=(10.5, height), dpi=140, facecolor=_INK)
        canvas = FigureCanvasAgg(fig)
        fig.text(
            0.055,
            0.932,
            "Д В О Р Е Ц К И Й   /   С Т А Т И С Т И К А",
            color=_COLORS[0],
            fontsize=10,
            weight="bold",
        )
        fig.text(0.055, 0.892, fill(result.title, 52), va="top", fontsize=18, weight="bold")
        fig.text(
            0.055, 0.038, shorten(result.context, width=100, placeholder="…"), color=_MUTED, fontsize=10
        )
        ax = fig.add_axes((0.20 if kind == "barh" else 0.105, 0.21, 0.73 if kind == "barh" else 0.83, 0.51))
        ax.set_facecolor(_CARD)
        if circular:
            values = [v for _, v in next(iter(groups.values()))]
            if min(values) < 0 or sum(values) <= 0:
                raise ValueError("Для долей нужны неотрицательные значения с положительной суммой")
            wedges, _ = ax.pie(
                values,
                startangle=90,
                counterclock=False,
                colors=_COLORS,
                wedgeprops={"edgecolor": _INK, "width": 0.48 if kind == "donut" else 1},
            )
            labels = [f"{str(k)[:24]}   {v:g}  ({v / sum(values):.1%})" for k, v in zip(keys, values)]
            ax.legend(
                wedges,
                labels,
                frameon=False,
                loc="center left",
                bbox_to_anchor=(1, 0.5),
                fontsize=10,
                labelcolor="#F1F2F5",
            )
            ax.set_position((0.07, 0.16, 0.45, 0.60))
        else:
            for i, (name, points) in enumerate(groups.items()):
                by_key = dict(points)
                values = [by_key.get(key, float("nan")) for key in keys]
                style = {"color": _COLORS[i], "label": name[:36]}
                if kind in ("bar", "barh"):
                    width = 0.77 / len(groups)
                    shifted = [p + (i - (len(groups) - 1) / 2) * width for p in positions]
                    if kind == "barh":
                        ax.barh(shifted, values, height=width, **style)
                    else:
                        ax.bar(shifted, values, width=width, **style)
                elif kind == "scatter":
                    scale = dict(zip(keys, positions))
                    ax.scatter([scale[k] for k, _ in points], [v for _, v in points], s=35, **style)
                else:
                    ax.plot(
                        positions, values, linewidth=2.4, marker="o" if len(keys) <= 24 else None, **style
                    )
                    if kind == "area":
                        ax.fill_between(positions, values, color=_COLORS[i], alpha=0.22)
            if not native_axis:
                stride = 1 if kind == "barh" else max(1, ceil(len(keys) / 8))
                ticks = positions[::stride]
                labels = [str(k)[:22] for k in keys[::stride]]
                if kind == "barh":
                    ax.set_yticks(ticks, labels, fontsize=10)
                    ax.invert_yaxis()
                else:
                    ax.set_xticks(ticks, labels, rotation=20, ha="right", fontsize=10)
            elif isinstance(positions[0], datetime):
                from matplotlib.dates import DateFormatter

                ticks = positions[:: max(1, ceil(len(positions) / 7))]
                ax.set_xticks(ticks)
                fmt = "%d.%m %H:%M" if any(len(k) > 10 for k in keys) else "%d.%m.%y"
                ax.xaxis.set_major_formatter(DateFormatter(fmt))
            if kind == "scatter":
                ax.set_xlabel(x)
            numeric_axis = ax.xaxis if kind == "barh" else ax.yaxis
            integral = all(
                float(v).is_integer() for points in groups.values() for _, v in points if isfinite(v)
            )
            numeric_axis.set_major_locator(MaxNLocator(nbins=5, integer=integral))
            numeric_axis.grid(color="#343844", linewidth=0.7)
            ax.set_axisbelow(True)
            for spine in ax.spines.values():
                spine.set_visible(False)
            axis_label = unit or str(y)
            if kind == "barh":
                ax.set_xlabel(axis_label)
            else:
                ax.set_ylabel(axis_label)
            if group:
                ax.legend(
                    loc="lower center",
                    bbox_to_anchor=(0.5, 1.01),
                    ncol=min(4, len(groups)),
                    fontsize=9,
                    frameon=False,
                    labelcolor="#F1F2F5",
                )
        output = BytesIO()
        canvas.print_png(output)
        return output.getvalue()
