"""The four-cell accuracy chart, as an SVG file without a plotting library."""

from collections.abc import Mapping, Sequence
from fractions import Fraction
from html import escape

_SERIES = ("#257de0", "#f47230", "#00b894")  # Distinguishable with a colour vision deficiency.
_INK, _MUTED, _GRID, _AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
_LEFT, _TOP, _PLOT, _BAND, _BAR, _GAP = 48, 96, 220, 140, 24, 6


def accuracy_chart(
    title: str,
    subtitle: str,
    groups: Sequence[str],
    rates: Mapping[str, Sequence[Fraction | None]],
) -> str:
    """`rates` holds a series for each model, with one pass rate for each group."""
    if len(rates) > len(_SERIES):
        raise ValueError(f"the chart has colours for {len(_SERIES)} models only")
    width, height = _LEFT + _BAND * len(groups) + 16, _TOP + _PLOT + 36
    baseline = _TOP + _PLOT
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
        f'height="{height}" role="img" aria-label="{escape(title)}" '
        'font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        _text(16, 24, title, size=15, weight=600),
        _text(16, 42, subtitle, fill=_MUTED),
    ]
    at = 16
    for color, name in zip(_SERIES, rates, strict=False):
        parts.append(f'<rect x="{at}" y="53" width="10" height="10" rx="2" fill="{color}"/>')
        parts.append(_text(at + 15, 62, name, fill=_MUTED))
        at += 36 + 7 * len(name)
    for percent in range(0, 101, 25):
        y = baseline - _PLOT * percent / 100
        color = _GRID if percent else _AXIS
        parts.append(
            f'<line x1="{_LEFT}" x2="{width - 16}" y1="{y:g}" y2="{y:g}" stroke="{color}"/>'
        )
        parts.append(_text(_LEFT - 8, y + 4, f"{percent}%", fill=_MUTED, anchor="end"))
    for i, group in enumerate(groups):
        middle = _LEFT + _BAND * (i + 0.5)
        parts.append(_text(middle, baseline + 20, group, anchor="middle"))
        start = middle - (len(rates) * (_BAR + _GAP + 10) - _GAP - 10) / 2
        for j, (name, values) in enumerate(rates.items()):
            if (rate := values[i]) is None:
                continue
            x, tall = start + j * (_BAR + _GAP + 10), float(rate) * _PLOT
            label = f"{float(rate):.0%}"
            parts.append(
                f'<path d="{_column(x, baseline, tall)}" fill="{_SERIES[j]}">'
                f"<title>{escape(f'{name}, {group}: {float(rate):.1%}')}</title></path>"
            )
            parts.append(_text(x + _BAR / 2, baseline - tall - 6, label, anchor="middle"))
    return "\n".join([*parts, "</svg>"]) + "\n"


def _column(x: float, baseline: float, tall: float) -> str:
    """Rounded at the top only."""
    r = min(4.0, tall)
    return (
        f"M{x:g},{baseline:g} v{-(tall - r):g} q0,{-r:g} {r:g},{-r:g} h{_BAR - 2 * r:g} "
        f"q{r:g},0 {r:g},{r:g} v{tall - r:g} z"
    )


def _text(
    x: float,
    y: float,
    text: str,
    *,
    size: int = 12,
    weight: int = 400,
    fill: str = _INK,
    anchor: str = "start",
) -> str:
    return (
        f'<text x="{x:g}" y="{y:g}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
        f'text-anchor="{anchor}">{escape(text)}</text>'
    )
