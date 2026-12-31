#!/usr/bin/env python3
"""One piece of a file from this package, with its line numbers.

    python fragment.py segreguj.py:decide                          # a function
    python fragment.py prompt.toml:do_zrobienia                    # a category or a question
    python fragment.py probka.jsonl:demo-07 wzorzec.jsonl:demo-07  # one email and its answer

The numbers are read from the file, so the piece on the screen is the one you will find in
your editor. The description at the top of a function is shortened to three dots.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

import segreguj as sg

DIM, RESET = "\033[2m", "\033[0m"
Piece = tuple[str, list[tuple[int, str]]]      # (what it is, [(line number, text)])


def python_piece(text: str, name: str) -> list[tuple[int, str]]:
    lines = text.splitlines()
    for node in ast.parse(text).body:
        names = [node.name] if hasattr(node, "name") else [
            t.id for t in getattr(node, "targets", []) if isinstance(t, ast.Name)]
        if name not in names:
            continue
        shown = [(n, lines[n - 1]) for n in range(node.lineno, node.end_lineno + 1)]
        if isinstance(node, ast.FunctionDef) and ast.get_docstring(node):
            first, last = node.body[0].lineno, node.body[0].end_lineno
            shown = [(n, '    """…"""' if n == first else line) for n, line in shown if not first < n <= last]
        return shown
    return []


def toml_piece(text: str, name: str) -> list[tuple[int, str]]:
    """The [[...]] block with this `klucz`."""
    lines = text.splitlines()
    at = next((i for i, line in enumerate(lines) if re.fullmatch(rf'klucz = "{re.escape(name)}"', line)), None)
    if at is None:
        return []
    start = next(i for i in range(at, -1, -1) if lines[i].startswith("[["))
    end = next((i for i in range(at, len(lines)) if lines[i].startswith(("[[", "#"))), len(lines))
    while not lines[end - 1].strip():
        end -= 1
    return [(i + 1, lines[i]) for i in range(start, end)]


def piece(target: str) -> str:
    file, _colon, name = target.rpartition(":")
    if not file or not name:
        raise sg.Refused(f"`{target}`: podaj plik i nazwę, na przykład segreguj.py:decide")
    path = sg.default_file(Path(file).name)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise sg.Refused(f"nie mogę odczytać {file}: {exc}") from None
    if path.suffix == ".jsonl":
        rows = text.splitlines()
        for number, line in enumerate(rows, start=1):
            row = json.loads(line) if line.strip() else {}
            if row.get("id") == name:
                fields = [f'  "{key}": {json.dumps(value, ensure_ascii=False)}' for key, value in row.items()]
                return "\n".join([f"{path.name}, wiersz {number} z {len(rows)}:", *(sg.wrapped(f, "      ") for f in fields)])
        raise sg.Refused(f"w {file} nie ma wiersza {name}")
    found = (toml_piece if path.suffix == ".toml" else python_piece)(text, name)
    if not found:
        raise sg.Refused(f"w {file} nie ma `{name}`")
    dim, reset = (DIM, RESET) if sys.stdout.isatty() else ("", "")
    where = f"wiersz {found[0][0]}" if len(found) == 1 else f"wiersze {found[0][0]}–{found[-1][0]}"
    return "\n".join([f"{path.name}, {where}:", *(f"{dim}{n:>5}{reset}  {line}".rstrip() for n, line in found)])


def main(argv=None) -> int:
    sg.utf8_console()
    targets = sys.argv[1:] if argv is None else argv
    if not targets or targets[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if targets else sg.EXIT_REFUSED
    try:
        print("\n\n".join(piece(t) for t in targets))
    except sg.Refused as exc:
        print(f"odmowa: {exc}", file=sys.stderr)
        return sg.EXIT_REFUSED
    return 0


if __name__ == "__main__":
    sys.exit(main())
