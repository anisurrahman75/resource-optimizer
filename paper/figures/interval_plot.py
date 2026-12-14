"""Horizontal dot plots in LaTeX picture mode (input values are fractions; the axis is in percent).

A figure is a list of rows on one common axis. Each row has a label and any of:
  marks     [(kind, value)] with kind "dot" (filled circle), "square" (filled square, for a pooled
            estimate) or "tick" (open vertical tick, for an upper bound);
  interval  (low, high), drawn as a capped line segment;
  undefined a short reason, drawn as an explicit marker instead of a point;
  header    True for a group heading with no marks.
References are vertical lines with a label above the plot, drawn solid or dashed.

The picture is sized for one ACM sigconf column (about 241pt). Only horizontal and vertical lines,
\\circle*, \\rule, \\framebox and \\makebox are used, so plain LaTeX picture mode suffices (no pict2e);
the undefined-marker text uses \\colorbox from xcolor, which acmart loads.
"""
import math

WIDTH = 240          # single sigconf column is 241.14pt
LABEL_WIDTH = 82     # left label column
RIGHT_PAD = 10
ROW = 11             # row pitch
TOP = 16             # room for reference labels
BOTTOM = 26          # axis, tick labels and axis title
SCALE_STEPS = (1, 2, 2.5, 5)


def latex_percent(value):
    """Tick label for a value already in percent units."""
    text = f"{value:.10g}" if value != 0 else "0"
    if text.startswith("-"):
        text = "$-$" + text[1:]
    return text


def nice_ticks(lo, hi, minimum=4, maximum=8):
    """Ticks (percent units) covering [lo, hi] with a 1/2/2.5/5 x 10^k step.

    Among the steps giving between `minimum` and `maximum` ticks, take the one whose axis wastes the
    least room beyond [lo, hi]; ties go to the coarser step.
    """
    if hi <= lo:
        hi, lo = lo + 1, lo - 1
    exponent = math.floor(math.log10(hi - lo))
    best = None
    for k in (exponent - 2, exponent - 1, exponent):
        for s in SCALE_STEPS:
            step = s * 10**k
            first = math.floor(lo / step + 1e-9) * step
            last = math.ceil(hi / step - 1e-9) * step
            count = int(round((last - first) / step)) + 1
            if minimum <= count <= maximum:
                key = (round(last - first, 9), -step)
                if best is None or key < best[0]:
                    best = (key, first, step, count)
    if best is None:
        raise ValueError(f"no tick step for [{lo}, {hi}]")
    _, first, step, count = best
    return [round(first + k * step, 10) for k in range(count)]


def _values(rows, references):
    values = [value for value, _, _ in references]
    for row in rows:
        values.extend(value for _, value in row.get("marks", ()) if value is not None)
        interval = row.get("interval")
        if interval is not None:
            low, high = interval
            if low > high:
                raise ValueError(f"{row['label']}: reversed interval")
            values.extend(interval)
    if not all(math.isfinite(v) for v in values):
        raise ValueError("nonfinite value")
    return values


def plot(rows, references, axis_title, *, width=WIDTH, label_width=LABEL_WIDTH, legend=None):
    """Return picture-mode TeX lines. references: [(fraction, label, "solid" | "dashed")]."""
    values = _values(rows, references)
    ticks = nice_ticks(100 * min(values), 100 * max(values))
    lo, hi = ticks[0], ticks[-1]
    left, right = label_width, width - RIGHT_PAD
    legend_height = ROW if legend else 0
    height = TOP + ROW * len(rows) + BOTTOM + legend_height
    axis_y = BOTTOM + legend_height
    plot_top = axis_y + ROW * len(rows) + 2

    def x(fraction):
        return left + (right - left) * (100 * fraction - lo) / (hi - lo)

    out = [r"\setlength{\unitlength}{1pt}%", r"\begin{picture}(%d,%d)\scriptsize" % (width, height)]
    # Axis line, labelled ticks and title.
    out.append(r"\put(%.2f,%d){\line(1,0){%.2f}}" % (left, axis_y, right - left))
    for tick in ticks:
        tx = x(tick / 100)
        out.append(r"\put(%.2f,%d){\line(0,-1){3}}" % (tx, axis_y))
        out.append(r"\put(%.2f,%d){\makebox(0,0)[t]{%s}}" % (tx, axis_y - 5, latex_percent(tick)))
    out.append(r"\put(%.2f,%d){\makebox(0,0)[t]{%s}}" % ((left + right) / 2, axis_y - 15, axis_title))
    # Reference lines: solid, or dashed by 2pt marks every 4pt; labels sit above the plot area.
    length = plot_top - axis_y
    for value, label, style in references:
        rx = x(value)
        if style == "solid":
            out.append(r"\put(%.2f,%d){\line(0,1){%d}}" % (rx, axis_y, length))
        elif style == "dashed":
            out.append(r"\multiput(%.2f,%d)(0,4){%d}{\line(0,1){2}}" % (rx, axis_y, length // 4))
        else:
            raise ValueError(f"unknown reference style {style}")
        anchor = "br" if rx > right - 40 else "bl" if rx < left + 20 else "b"
        out.append(r"\put(%.2f,%d){\makebox(0,0)[%s]{%s}}" % (rx, plot_top + 3, anchor, label))
    for i, row in enumerate(rows):
        y = plot_top - 2 - ROW * i - ROW // 2
        label = row["label"]
        if row.get("header"):
            out.append(r"\put(0,%d){\makebox(0,0)[l]{\textbf{%s}}}" % (y, label))
            continue
        out.append(r"\put(%d,%d){\makebox(0,0)[l]{%s}}" % (4 if row.get("indent") else 0, y, label))
        if row.get("undefined"):
            # Explicit undefined marker: an open box at the left edge of the plot with the reason.
            out.append(r"\put(%.2f,%.1f){\framebox(5,5){}}" % (left + 1, y - 2.5))
            # White background so reference lines drawn earlier do not run through the text (xcolor,
            # which acmart loads).
            out.append(r"\put(%.2f,%d){\makebox(0,0)[l]{\fboxsep=0.5pt\colorbox{white}{\textit{undefined: %s}}}}"
                       % (left + 9, y, row["undefined"]))
            continue
        interval = row.get("interval")
        if interval is not None:
            a, b = map(x, interval)
            thick = row.get("pooled")
            if thick:
                out.append(r"\linethickness{1.2pt}")
            if b - a > 0:
                out.append(r"\put(%.2f,%d){\line(1,0){%.2f}}" % (a, y, b - a))
            out.append(r"\put(%.2f,%.1f){\line(0,1){4}}" % (a, y - 2))
            out.append(r"\put(%.2f,%.1f){\line(0,1){4}}" % (b, y - 2))
            if thick:
                out.append(r"\thinlines")
        for kind, value in row.get("marks", ()):
            if value is None:
                raise ValueError(f"{label}: missing {kind} value; mark the row undefined instead")
            mx = x(value)
            if kind == "dot":
                out.append(r"\put(%.2f,%d){\circle*{3.5}}" % (mx, y))
            elif kind == "square":
                out.append(r"\put(%.2f,%.1f){\rule{4.5pt}{4.5pt}}" % (mx - 2.25, y - 2.25))
            elif kind == "tick":
                out.append(r"\put(%.2f,%.1f){\line(0,1){7}}" % (mx, y - 3.5))
            else:
                raise ValueError(f"unknown mark {kind}")
    if legend:
        out.extend(_legend(legend, width))
    out.append(r"\end{picture}")
    return out


def _legend(entries, width):
    """One row of [(kind, text)] below the axis title."""
    out, cursor, y = [], 2.0, 5
    step = (width - 4) / len(entries)
    for kind, text in entries:
        if kind == "dot":
            out.append(r"\put(%.2f,%d){\circle*{3.5}}" % (cursor + 3, y))
        elif kind == "tick":
            out.append(r"\put(%.2f,%.1f){\line(0,1){7}}" % (cursor + 3, y - 3.5))
        elif kind == "interval":
            out.append(r"\put(%.2f,%d){\line(1,0){8}}" % (cursor, y))
            out.append(r"\put(%.2f,%d){\circle*{3.5}}" % (cursor + 4, y))
        elif kind == "square":
            out.append(r"\put(%.2f,%.1f){\rule{4.5pt}{4.5pt}}" % (cursor + 0.75, y - 2.25))
        else:
            raise ValueError(f"unknown legend mark {kind}")
        out.append(r"\put(%.2f,%d){\makebox(0,0)[l]{%s}}" % (cursor + 11, y, text))
        cursor += step
    return out


def placeholder(title):
    """Draft-build stand-in for a figure whose inputs do not exist yet."""
    return [r"% DRAFT PLACEHOLDER: input missing; a release build fails here.",
            r"\fbox{\parbox{0.95\linewidth}{\centering\scriptsize " + title +
            r": \pending{} \\ \textit{(draft placeholder; release build requires the input)}}}"]
