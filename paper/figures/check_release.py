"""Release gate for the manuscript source: no unresolved placeholders may reach a release PDF.

Starting at manuscript/main.tex it follows every \\input and \\include (relative to the manuscript
directory, .tex appended when missing) and fails if, outside comments:
  - \\pending or \\todo is used anywhere (their \\newcommand definitions excepted);
  - an \\IfFileExists{.build/FILE} guard names a generated file that does not exist, so its draft
    fallback branch would be typeset (guards on packages such as libertine.sty are ignored);
  - an \\input target is missing;
  - a generated file still carries a DRAFT PLACEHOLDER or DEVELOPMENT FIGURE marker where the
    release build expects the confirmation version (cells.tex).

Usage: check_release.py MANUSCRIPT_DIR   (exit 1 with one line per problem)
"""
from pathlib import Path
import re
import sys

PLACEHOLDER = re.compile(r"\\(pending|todo)\b")
DEFINITION = re.compile(r"\\(?:re)?newcommand\{?\\(pending|todo)\}?")
INPUT = re.compile(r"\\(?:input|include)\{([^}]+)\}")
GUARD = re.compile(r"\\IfFileExists\{([^}]+)\}")
RELEASE_ONLY = {".build/cells.tex": ("DRAFT PLACEHOLDER", "DEVELOPMENT FIGURE")}


def strip_comments(text):
    return "\n".join(re.sub(r"(?<!\\)%.*", "", line) for line in text.splitlines())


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
        text = DEFINITION.sub("", strip_comments(raw))
        for number, line in enumerate(text.splitlines(), 1):
            found = [m.group(1) for m in PLACEHOLDER.finditer(line)]
            if found:
                kinds = ", ".join(f"\\{k} x{found.count(k)}" for k in sorted(set(found)))
                problems.append(f"{path.relative_to(root)}:{number}: unresolved {kinds}: {line.strip()[:70]}")
        for name in GUARD.findall(text):
            if name.startswith(".build/") and not (root / name).exists():
                problems.append(f"{path.relative_to(root)}: \\IfFileExists{{{name}}} would typeset its fallback")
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
