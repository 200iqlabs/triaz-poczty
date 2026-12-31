"""The pieces of files on the screen: the right lines, with the numbers they have in the file."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fragment  # noqa: E402
import pokaz  # noqa: E402
import segreguj as sg  # noqa: E402

HERE = Path(sg.__file__).resolve().parent


@pytest.mark.parametrize("target", ["segreguj.py:decide", "segreguj.py:SNIPPET_LIMIT", "prompt.toml:do_zrobienia",
                                    "prompt.toml:promo", "prompt.toml:czlowiek_do_mnie"])
def test_every_line_stands_in_the_file_under_its_number(target):
    file, name = target.split(":")
    source = (HERE / file).read_text(encoding="utf-8").splitlines()
    title, *shown = fragment.piece(target).splitlines()
    assert title.startswith(f"{file}, wiersz") and shown
    for line in shown:
        assert source[int(line[:5]) - 1] == line[7:] or line.endswith('"""…"""')
    assert name in "\n".join(shown)


def test_a_function_comes_whole_and_its_description_is_three_dots():
    shown = fragment.piece("segreguj.py:to_local").splitlines()
    assert "def to_local" in shown[1] and shown[2].endswith('"""…"""') and shown[-1].endswith("}")
    assert "category = " in shown[3]


@pytest.mark.parametrize("target", [t for s in pokaz.STEPS if "fragment.py" in s.command for t in s.command.split()[2:]])
def test_no_line_of_the_tour_wraps(target, monkeypatch):
    monkeypatch.setenv("COLUMNS", str(pokaz.WINDOW[0]))
    assert max(len(line) for line in fragment.piece(target).splitlines()) < pokaz.WINDOW[0]


def test_a_block_ends_before_the_next_one():
    shown = fragment.piece("prompt.toml:do_zrobienia")
    assert shown.count("[[kategoria]]") == 1 and shown.rstrip().endswith('"""')


def test_a_row_shows_every_field(monkeypatch):
    monkeypatch.setenv("COLUMNS", "110")
    shown = fragment.piece("wzorzec.jsonl:demo-07")
    assert shown.startswith("wzorzec.jsonl, wiersz 7 z 60:")
    assert '"kategoria": "do_zrobienia"' in shown and '"przejrzane": true' in shown


@pytest.mark.parametrize("target", ["segreguj.py:nie_ma", "prompt.toml:nie_ma", "probka.jsonl:demo-99", "nie_ma.py:x",
                                    "segreguj.py", ":x"])
def test_what_is_not_there_is_refused(target, capsys):
    assert fragment.main([target]) == sg.EXIT_REFUSED
    assert "odmowa" in capsys.readouterr().err
