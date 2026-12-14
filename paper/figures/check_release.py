"""Release gate for the manuscript source: no unresolved placeholders may reach a release PDF.

Starting at manuscript/main.tex it follows every \\input and \\include (relative to the manuscript
directory, .tex appended when missing) and fails if, outside comments:
  - \\pending or \\todo is used anywhere (their \\newcommand definitions excepted);
  - an \\IfFileExists{.build/FILE} guard names a generated file that does not exist, so its fallback
    branch would be typeset (guards on packages such as libertine.sty are ignored);
  - an \\input target is missing;
  - a generated file still carries a DRAFT PLACEHOLDER or DEVELOPMENT FIGURE marker where the
    release build expects the confirmation version (cells.tex).

Only the branch of an \\IfFileExists{.build/FILE} guard that would be typeset is scanned: the generated file
when it exists, otherwise the fallback (which is also reported). A generated draft figure carries its own
\\pending placeholder, so an inactive fallback never hides or fakes a problem.

Usage: check_release.py MANUSCRIPT_DIR   (exit 1 with one line per problem)
"""
from pathlib import Path
import re
import sys

PLACEHOLDER = re.compile(r"\\(pending|todo)\b")
DEFINITION = re.compile(r"\\(?:re)?newcommand\{?\\(pending|todo)\}?")
INPUT = re.compile(r"\\(?:input|include)\{([^}]+)\}")
GUARD = re.compile(r"\\IfFileExists\s*\{([^}]+)\}")
RELEASE_ONLY = {".build/cells.tex": ("DRAFT PLACEHOLDER", "DEVELOPMENT FIGURE")}


def strip_comments(text):
    return "\n".join(re.sub(r"(?<!\\)%.*", "", line) for line in text.splitlines())


def group(text, start):
    """(content, end) of the balanced {...} group at or after start (whitespace skipped), or None."""
    while start < len(text) and text[start].isspace():
        start += 1
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        if char == "{" and text[index - 1] != "\\":
            depth += 1
        elif char == "}" and text[index - 1] != "\\":
            depth -= 1
            if depth == 0:
                return text[start + 1:index], index + 1
    return None


def active_branches(root, text):
    """Replace each \\IfFileExists{.build/FILE}{yes}{no} by the branch that would be typeset; blank the other
    (newlines kept, so line numbers stay right). Returns (text, problems)."""
    out, problems, position = [], [], 0
    for match in GUARD.finditer(text):
        if match.start() < position or not match.group(1).startswith(".build/"):
            continue
        yes = group(text, match.end())
        no = yes and group(text, yes[1])
        if not no:
            problems.append(f"\\IfFileExists{{{match.group(1)}}} lacks two balanced branches")
            continue
        exists = (root / match.group(1)).exists()
        if not exists:
            problems.append(f"\\IfFileExists{{{match.group(1)}}} would typeset its fallback")
        kept = yes[0] if exists else no[0]
        span = text[match.start():no[1]]
        blank = "\n" * (span.count("\n") - kept.count("\n"))
        out += [text[position:match.start()], kept, blank]
        position = no[1]
    out.append(text[position:])
    return "".join(out), problems


def resolve(root, name):
    path = root / name
    return path if path.suffix == ".tex" else path.with_name(path.name + ".tex")


def check(root):
    root = Path(root)
    problems, seen, queue = [], set(), [root / "main.tex"]
    while queue:
        path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        if not path.exists():
            problems.append(f"missing input {path.relative_to(root)}")
            continue
        raw = path.read_text()
        for name, markers in RELEASE_ONLY.items():
            if path == resolve(root, name):
                problems.extend(f"{name} is a {m.lower()} (run the release figures)" for m in markers if m in raw)
        text, guards = active_branches(root, DEFINITION.sub("", strip_comments(raw)))
        problems.extend(f"{path.relative_to(root)}: {problem}" for problem in guards)
        for number, line in enumerate(text.splitlines(), 1):
            found = [m.group(1) for m in PLACEHOLDER.finditer(line)]
            if found:
                kinds = ", ".join(f"\\{k} x{found.count(k)}" for k in sorted(set(found)))
                problems.append(f"{path.relative_to(root)}:{number}: unresolved {kinds}: {line.strip()[:70]}")
        queue.extend(resolve(root, name) for name in INPUT.findall(text))
    return problems


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    problems = check(argv[0])
    for problem in problems:
        print(f"release check: {problem}", file=sys.stderr)
    if not problems:
        print("release check: no unresolved placeholders")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
