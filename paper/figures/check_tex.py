"""Static checks for generated TeX, since LaTeX is not installed on the build host.

Checks every file for balanced braces and matched \\begin/\\end pairs, and inside each picture:
  - only the picture commands the generators use (\\put, \\multiput, \\line, \\circle, \\circle*,
    \\makebox, \\framebox, \\rule, \\linethickness, \\thinlines, size switches, text macros);
  - numeric coordinates, finite and inside the declared picture size (2pt tolerance for placement);
  - \\line slopes that plain picture mode can draw (integers in [-6, 6], coprime, not both zero) and
    non-negative lengths; positive circle diameters; makebox positions made of l, r, t, b.
For tabular* environments it checks that every row has the declared number of columns.

Usage: check_tex.py FILE...   (exit 1 and a message per problem on failure)
"""
from math import gcd, isfinite
import re
import sys

NUM = r"-?\d+(?:\.\d+)?"
ALLOWED_IN_PICTURE = {
    "put", "multiput", "line", "circle", "makebox", "framebox", "rule", "linethickness", "thinlines",
    "thicklines", "scriptsize", "footnotesize", "tiny", "small", "textbf", "textit", "emph", "times",
    "pending", "setlength", "unitlength", "par", "%", "\\", " ", "ldots", "textsc", "mathrm", "colorbox", "fboxsep",
}
TOLERANCE = 2.0


def strip_comments(text):
    return "\n".join(re.sub(r"(?<!\\)%.*", "", line) for line in text.splitlines())


def braces(text, problems):
    depth = 0
    for i, ch in enumerate(text):
        if ch == "{" and (i == 0 or text[i - 1] != "\\"):
            depth += 1
        elif ch == "}" and (i == 0 or text[i - 1] != "\\"):
            depth -= 1
            if depth < 0:
                problems.append(f"unbalanced '}}' at offset {i}")
                return
    if depth:
        problems.append(f"{depth} unclosed '{{'")


def environments(text, problems):
    stack = []
    for match in re.finditer(r"\\(begin|end)\{([^}]+)\}", text):
        kind, name = match.groups()
        if kind == "begin":
            stack.append(name)
        elif not stack or stack.pop() != name:
            problems.append(f"\\end{{{name}}} does not match an open \\begin")
    if stack:
        problems.append(f"unclosed environments {stack}")


def number(text, problems, what):
    try:
        value = float(text)
    except ValueError:
        problems.append(f"{what}: {text!r} is not a number")
        return None
    if not isfinite(value):
        problems.append(f"{what}: nonfinite {text!r}")
        return None
    return value


def pictures(text, problems):
    for match in re.finditer(r"\\begin\{picture\}\(([^)]*)\)(.*?)\\end\{picture\}", text, re.S):
        size, body = match.groups()
        parts = size.split(",")
        if len(parts) != 2:
            problems.append(f"picture size {size!r}")
            continue
        width, height = (number(p, problems, "picture size") for p in parts)
        if width is None or height is None or width <= 0 or height <= 0:
            problems.append(f"picture size {size!r} must be positive")
            continue
        for name in re.findall(r"\\([A-Za-z]+\*?|.)", body):
            if name.rstrip("*") not in ALLOWED_IN_PICTURE:
                problems.append(f"picture uses unexpected command \\{name}")
        for cmd, x, y in re.findall(r"\\(put|multiput)\(([^,()]*),([^)]*)\)", body):
            xv, yv = number(x, problems, f"\\{cmd} x"), number(y, problems, f"\\{cmd} y")
            if xv is None or yv is None:
                continue
            if not (-TOLERANCE <= xv <= width + TOLERANCE and -TOLERANCE <= yv <= height + TOLERANCE):
                problems.append(f"\\{cmd}({x},{y}) outside picture ({width:g},{height:g})")
        for x, y, dx, dy, n in re.findall(r"\\multiput\(([^,]*),([^)]*)\)\(([^,]*),([^)]*)\)\{([^}]*)\}", body):
            values = [number(v, problems, "\\multiput") for v in (x, y, dx, dy, n)]
            if None in values:
                continue
            xv, yv, dxv, dyv, nv = values
            if nv != int(nv) or nv < 1:
                problems.append(f"\\multiput count {n!r}")
            end_x, end_y = xv + dxv * (nv - 1), yv + dyv * (nv - 1)
            if not (-TOLERANCE <= end_x <= width + TOLERANCE and -TOLERANCE <= end_y <= height + TOLERANCE):
                problems.append(f"\\multiput ends outside picture at ({end_x:g},{end_y:g})")
        if re.search(r"\\(put|multiput)(?!\()", body):
            problems.append("\\put or \\multiput without coordinates")
        for a, b, length in re.findall(r"\\line\(([^,()]*),([^)]*)\)\{([^}]*)\}", body):
            try:
                ai, bi = int(a), int(b)
            except ValueError:
                problems.append(f"\\line slope ({a},{b}) must be integers")
                continue
            if (ai, bi) == (0, 0) or abs(ai) > 6 or abs(bi) > 6 or gcd(ai, bi) != 1:
                problems.append(f"\\line slope ({a},{b}) not drawable in picture mode")
            value = number(length, problems, "\\line length")
            if value is not None and value < 0:
                problems.append(f"\\line length {length} negative")
        if len(re.findall(r"\\line\b", body)) != len(re.findall(r"\\line\([^)]*\)\{[^}]*\}", body)):
            problems.append("malformed \\line")
        for star, d in re.findall(r"\\circle(\*?)\{([^}]*)\}", body):
            value = number(d, problems, "\\circle diameter")
            if value is not None and value <= 0:
                problems.append(f"\\circle{star} diameter {d}")
        for box, w, h, pos in re.findall(r"\\(makebox|framebox)\(([^,()]*),([^)]*)\)(?:\[([^\]]*)\])?", body):
            for v in (w, h):
                number(v, problems, f"\\{box} size")
            if pos and set(pos) - set("lrtb"):
                problems.append(f"\\{box} position [{pos}]")
        for w, h in re.findall(r"\\rule\{([^}]*)\}\{([^}]*)\}", body):
            for v in (w, h):
                if not re.fullmatch(NUM + r"pt", v):
                    problems.append(f"\\rule size {v!r}")


def group(text, start):
    """(content, end) of the brace group opening at text[start] == '{'."""
    if start >= len(text) or text[start] != "{":
        return None, start
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{" and text[i - 1] != "\\":
            depth += 1
        elif text[i] == "}" and text[i - 1] != "\\":
            depth -= 1
            if not depth:
                return text[start + 1:i], i + 1
    return None, len(text)


def tabulars(text, problems):
    for match in re.finditer(r"\\begin\{tabular\*\}", text):
        _, cursor = group(text, match.end())          # width
        spec, cursor = group(text, cursor)            # column spec
        close = text.find(r"\end{tabular*}", cursor)
        if spec is None or close < 0:
            problems.append("malformed tabular*")
            continue
        body = text[cursor:close]
        spec = re.sub(r"@\{(?:[^{}]|\{[^{}]*\})*\}", "", spec)
        columns = len(re.findall(r"[lrcp]", spec))
        for row in re.split(r"\\\\", body):
            row = re.sub(r"\\(toprule|midrule|bottomrule)", "", row).strip()
            if not row:
                continue
            span = re.search(r"\\multicolumn\{(\d+)\}", row)
            cells = row.count("&") + 1 + (int(span.group(1)) - 1 if span else 0)
            if cells != columns:
                problems.append(f"tabular row has {cells} of {columns} columns: {row[:60]!r}")


def check(text):
    problems = []
    body = strip_comments(text)
    braces(body, problems)
    environments(body, problems)
    pictures(body, problems)
    tabulars(body, problems)
    return problems


def main(paths):
    failed = False
    for path in paths:
        with open(path) as handle:
            problems = check(handle.read())
        for problem in problems:
            print(f"{path}: {problem}", file=sys.stderr)
        failed |= bool(problems)
        if not problems:
            print(f"{path}: ok")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
